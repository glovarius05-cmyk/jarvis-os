"""Acceptance tests of the disabled-by-default Full MCP QA HTTP entry point."""
from __future__ import annotations

import json

import httpx
import pytest
from app.container import AppContainer
from app.integrations import full_mcp_sheets_qa as qa
from app.integrations.models import AccountStatus, ConnectedAccount
from app.main import create_app
from fastapi.testclient import TestClient

_URL = "/api/chat/full-mcp/sheets-qa"
_BODY = {"confirm": True, "allow_paid_fallback": False}
_ACCOUNT = "subject_test_account"
_SHEET = "separate_synthetic_spreadsheet"
_CAPABILITY = "once_synthetic_test"
_MODEL_TOKEN = "synthetic-model-secret"
_SHEET_TOKEN = "synthetic-connector-secret"


def complete(content="READ_QA_CELLS", **message):
    return httpx.Response(200, json={
        "choices": [{"message": {"content": content, **message}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 20, "completion_tokens": 4},
    })


@pytest.fixture()
def setup_qa(tmp_path, project_root, monkeypatch):
    for key, value in {
        "JARVIS_FULL_MCP_QA_ENABLED": "1", "JARVIS_FULL_MCP_QA_PAID_FALLBACK": "1",
        "JARVIS_FULL_MCP_QA_ACCOUNT_ID": _ACCOUNT, "JARVIS_FULL_MCP_QA_SPREADSHEET_ID": _SHEET,
        "JARVIS_FULL_MCP_QA_RUN_ID": _CAPABILITY, "OPENROUTER_API_KEY": _MODEL_TOKEN, "DEEPSEEK_API_KEY": "synthetic-paid-key",
    }.items():
        monkeypatch.setenv(key, value)
    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains")
    token = ctr.auth.setup_admin("owner", "test-only-password")
    storage = ctr.integrations.storage
    acct = ConnectedAccount(
        id=_ACCOUNT, provider_id="google_sheets", account_identifier="qa-fixture@example.invalid",
        status=AccountStatus.CONNECTED, scopes=[qa.READ_SCOPE],
    )
    storage.save_account(acct)
    storage.save_credentials(_ACCOUNT, access_token=_SHEET_TOKEN)
    events = []
    original_run = qa.run_qa

    def wire(model_callback=None, sheet_callback=None):
        def provider(request):
            model = json.loads(request.content)["model"]
            events.append(model)
            assert request.method == "POST"
            payload = json.loads(request.content)
            expected = qa.PRIMARY if model == qa.PRIMARY[1] else qa.FALLBACK
            assert str(request.url) == expected[2]
            assert payload["max_tokens"] == 256
            assert set(payload["messages"][0]) == {"role", "content"}
            assert len(payload["messages"]) == 1 and "tools" not in payload
            for value in (_ACCOUNT, _SHEET, _SHEET_TOKEN, "QA A", "prior-message"):
                assert value not in request.content.decode()
            return model_callback(request) if model_callback else complete()

        def sheets(request):
            events.append("sheets")
            assert str(request.url) == f"https://sheets.googleapis.com/v4/spreadsheets/{_SHEET}/values/A1:B1"
            assert request.method == "GET"
            assert request.headers["Authorization"] == f"Bearer {_SHEET_TOKEN}"
            assert not request.content
            if sheet_callback:
                return sheet_callback(request)
            return httpx.Response(200, json={"range": "Sheet1!A1:B1", "values": [["QA A", "QA B"]]})

        async def run(**kwargs):
            return await original_run(**kwargs, transport=httpx.MockTransport(provider))

        monkeypatch.setattr(qa, "run_qa", run)
        monkeypatch.setattr(ctr.integrations.registry.get_provider("google_sheets"), "_http_transport",
                            httpx.MockTransport(sheets))

    wire()
    with TestClient(create_app(ctr)) as client:
        yield client, ctr, {"Authorization": f"Bearer {token}"}, acct, events, wire


def test_disabled_unconfirmed_unauthenticated_or_unknown_body_never_dispatch(setup_qa, monkeypatch):
    c, _, auth, _, events, _ = setup_qa
    monkeypatch.delenv("JARVIS_FULL_MCP_QA_ENABLED")
    assert c.post(_URL, headers=auth, json=_BODY).status_code == 404
    monkeypatch.setenv("JARVIS_FULL_MCP_QA_ENABLED", "1")
    assert c.post(_URL, json=_BODY).status_code == 401
    for body in [{"confirm": False, "allow_paid_fallback": False}, {**_BODY, "content": "private-text"}]:
        r = c.post(_URL, headers=auth, json=body)
        assert r.status_code == 400 and "private-text" not in r.text
    assert c.post(_URL, headers=auth, content="x" * 2049).status_code == 413
    assert events == []


@pytest.mark.parametrize("scope", [[], ["https://www.googleapis.com/auth/spreadsheets"],
                                   [qa.READ_SCOPE, "https://www.googleapis.com/auth/drive.file"]])
def test_broad_or_unverified_scope_is_refused_before_models(setup_qa, scope):
    c, ctr, auth, acct, events, _ = setup_qa
    acct.scopes = scope
    ctr.integrations.storage.save_account(acct)
    assert c.post(_URL, headers=auth, json=_BODY).json() == {"detail": "qa_account_not_read_only"}
    assert events == []


def test_one_read_and_no_chat_state_or_cell_data_returned(setup_qa):
    c, ctr, auth, _, events, _ = setup_qa
    sid = ctr.sessions.create_session(brain="Brain Default", title="normal").id
    ctr.sessions.add_message(sid, "user", "prior-message")
    r = c.post(_URL, headers=auth, json=_BODY)
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "model": qa.PRIMARY[1], "matched": True}
    assert r.headers["Cache-Control"] == "no-store"
    assert c.post(_URL, headers=auth, json=_BODY).json() == {"detail": "qa_run_already_used"}
    assert events == [qa.PRIMARY[1], "sheets"]
    assert [m.content for m in ctr.sessions.list_messages(sid)] == ["prior-message"]


def test_explicit_paid_fallback_after_429_only(setup_qa):
    c, _, auth, _, events, wire = setup_qa
    wire(lambda r: httpx.Response(429) if r.url.host == "openrouter.ai" else complete())
    r = c.post(_URL, headers=auth, json={**_BODY, "allow_paid_fallback": True})
    assert r.status_code == 200 and r.json()["model"] == qa.FALLBACK[1], r.text
    assert events == [qa.PRIMARY[1], qa.FALLBACK[1], "sheets"]


def test_paid_fallback_requires_both_switches(setup_qa, monkeypatch):
    c, _, auth, _, events, wire = setup_qa
    wire(lambda _: httpx.Response(429))
    monkeypatch.delenv("JARVIS_FULL_MCP_QA_PAID_FALLBACK")
    assert c.post(_URL, headers=auth, json={**_BODY, "allow_paid_fallback": True}).status_code == 403
    monkeypatch.setenv("JARVIS_FULL_MCP_QA_PAID_FALLBACK", "1")
    assert c.post(_URL, headers=auth, json=_BODY).json() == {"detail": "qa_primary_unavailable"}
    assert events == [qa.PRIMARY[1]]


@pytest.mark.parametrize("bad", [401, 403, 404, "tools", "deny"])
def test_non_transient_failures_do_not_fall_back(setup_qa, bad):
    c, _, auth, _, events, wire = setup_qa
    wire(lambda _: (
        httpx.Response(bad, text="sensitive provider body") if isinstance(bad, int) else
        complete("DENY") if bad == "deny" else complete(tool_calls=[{"function": {"name": "sheets_update_values"}}])
    ))
    r = c.post(_URL, headers=auth, json={**_BODY, "allow_paid_fallback": True})
    assert r.status_code >= 400 and "sensitive provider body" not in r.text
    assert events == [qa.PRIMARY[1]]


@pytest.mark.parametrize("with_partial_body", [False, True])
def test_interrupted_success_response_does_not_trigger_paid_fallback(setup_qa, with_partial_body):
    c, _, auth, _, events, wire = setup_qa

    class InterruptedResponse(httpx.AsyncByteStream):
        async def __aiter__(self):
            if with_partial_body:
                yield b'{"choices":['
            raise httpx.ReadTimeout("sensitive transport detail")

    wire(lambda _: httpx.Response(200, stream=InterruptedResponse()))
    r = c.post(_URL, headers=auth, json={**_BODY, "allow_paid_fallback": True})
    assert r.json() == {"detail": "qa_model_incomplete"}
    assert events == [qa.PRIMARY[1]]


def test_budget_denial_stops_before_network(setup_qa, monkeypatch):
    c, ctr, auth, _, events, _ = setup_qa
    monkeypatch.setattr(ctr.usage, "reserve_budget", lambda **_: (False, "internal", ""))
    assert c.post(_URL, headers=auth, json=_BODY).json() == {"detail": "qa_budget_denied"}
    assert events == []


def test_sheet_timeout_does_not_retry_or_reopen_model_route(setup_qa):
    c, _, auth, _, events, wire = setup_qa
    def fail(_):
        raise httpx.ReadTimeout("sensitive provider detail")
    wire(sheet_callback=fail)
    r = c.post(_URL, headers=auth, json={**_BODY, "allow_paid_fallback": True})
    assert r.json() == {"detail": "qa_sheets_unavailable"}
    assert events == [qa.PRIMARY[1], "sheets"]
