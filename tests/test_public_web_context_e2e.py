"""Authenticated browser integration on a synthetic, in-process public page."""

from __future__ import annotations

import json
import re
import sqlite3

import httpx
import pytest
from app.container import AppContainer
from app.engines.base import EngineEvent
from app.hub.gateway import MCPHubGateway
from app.hub.public_web_context import active_public_web_context
from app.main import create_app
from app.security.auth import SESSION_COOKIE_NAME
from fastapi.testclient import TestClient

URL = "https://93.184.216.34/reports/public"
FACT = "Смета объекта Север: 300 BYN."
FORBIDDEN_UNRELATED = "UNRELATED_RAW_ONLY_NEVER_IN_COMPACT_OUTPUT"
ROWS = [
    f"Report paragraph {ix:03d}. " + ("Printed documentation for an unrelated inventory entry. " * 9)
    for ix in range(176)
]
ROWS[58] += FORBIDDEN_UNRELATED
ROWS[137] = FACT
PAGE = "\n".join(ROWS)
SEARCH = "jarvis_search_tool_output"
PAGE_NOTE = (
    "Exceptions have a method add_note(note) that accepts a string and adds it to the exception’s notes list. "
    "The standard traceback rendering includes all notes, in the order they were added, after the exception."
)
RU_NOTE = "Как добавить заметку к исключению Python и где она появится в traceback?"
RU_REMOVE = "Как удалить заметку к исключению Python и где она появится в traceback?"
EN_NOTE = "Which method adds notes to exceptions and where does the traceback show them?"


class ScriptedModel:
    """Records the same tool-return messages a model adapter receives, with no network model."""

    def __init__(self, decline: bool = False, *, question="Смета объекта Север?", fact=FACT) -> None:
        self.decline = decline
        self.question, self.fact = question, fact
        self.results = []
        self.indexes = []
        self.search_ids = []

    async def stream(self, request):
        index = active_public_web_context.get()
        self.indexes.append(index)
        if index is not None:
            assert request.tools == [] and request.tool_executor is None
            assert "PRIVATE_QA_HISTORY_SENTINEL" not in request.system_prompt
            data = json.loads(request.messages[0]["content"])
            assert data["question"] == self.question
            assert self.fact in data["passages"].values()
            self.results.append((request.messages[0]["content"], ""))
            assert index._sources
            self.search_ids.extend(index._sources)
            yield EngineEvent(type="text", content="UNVERIFIED_STREAM_TEXT")
            selection = "NONE" if self.decline else next(k for k, v in data["passages"].items() if v == self.fact)
            yield EngineEvent(type="final", content=selection)
            return
        assert request.tool_executor is not None
        fetch = await request.tool_executor("web_fetch", {"url": URL})
        match = re.search(r"ref_id=(res_[a-f0-9]{12})", fetch)
        assert match is not None
        answer = await request.tool_executor(
            "jarvis_query", {"ref_id": match[1], "offset": 130, "limit": 20}
        )
        assert URL in fetch and FACT in answer
        self.results.append((fetch, answer))
        yield EngineEvent(type="tool_result", tool_name="web_fetch", content=fetch)
        yield EngineEvent(type="tool_result", tool_name="jarvis_query", content=answer)
        yield EngineEvent(type="final", content=f"{FACT} Источник: {URL}")


def run_browser_case(
    tmp_path, project_root, monkeypatch, *, enabled, cookie=True, use_command=True,
    missing=False, decline=False, question=None, fact=FACT, page=PAGE, disabled_command=False,
):
    question = question or ("`NonexistentZXQ` spectral measurement?" if missing else "Смета объекта Север?")
    monkeypatch.setenv("JARVIS_PUBLIC_WEB_CONTEXT", "1" if enabled else "0")
    monkeypatch.setenv("JARVIS_ALLOWED_HOSTS", "testserver,localhost")
    model = ScriptedModel(decline, question=question, fact=fact)
    ctr = AppContainer.build(
        code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains",
        engine_override=model, force_login=True,
    )
    requests = []

    async def transport(req: httpx.Request) -> httpx.Response:
        requests.append((req.method, str(req.url)))
        assert (req.method, str(req.url)) == ("GET", URL)
        assert "cookie" not in req.headers and "authorization" not in req.headers
        return httpx.Response(200, text=page, headers={"Content-Type": "text/plain; charset=utf-8"})

    gateway = MCPHubGateway(
        code_dir=project_root, state_dir=ctr.paths.state_dir, port=ctr.port,
        vaults=ctr.vaults, secrets_store=ctr.secrets, http_transport=httpx.MockTransport(transport),
    )
    ctr.chat_runtime._hub = gateway
    token = ctr.auth.setup_admin("qa-owner", "synthetic-password-for-local-test")
    session = ctr.sessions.create_session(brain="Brain Default", title="QA", channel="web")
    ctr.sessions.add_message(session.id, "user", "PRIVATE_QA_HISTORY_SENTINEL")
    headers = {"origin": "http://testserver"} if cookie else {}
    target = "/ws/chat"
    if cookie:
        headers["cookie"] = f"{SESSION_COOKIE_NAME}={token}"
    else:
        target += "?token=" + token
    events = []
    with (
        TestClient(create_app(ctr, enable_scheduler=False)) as client,
        client.websocket_connect(target, headers=headers) as ws,
    ):
        assert ws.receive_json()["type"] == "hello"
        ws.send_json({
            "type": "send", "session_id": session.id,
            "content": (f"/веб-контекст {URL} " if (enabled and use_command and cookie) or disabled_command else "") + question,
            "mode": "suggest", "provider": "local-llama",
            # A forged identity in the public message is ignored.
            "public_web_owner": "untrusted",
        })
        for _ in range(20):
            frame = ws.receive_json()
            if disabled_command:
                assert frame["type"] == "error"
                assert frame["content"] == "Режим веб-контекста выключен. Команда не отправлена модели."
                break
            assert frame["type"] != "error", frame
            events.append(frame)
            if frame["type"] == "final":
                if missing:
                    assert frame["content"] == "Не нашёл подтверждения на странице."
                else:
                    assert fact.replace("_", r"\_").replace("(", r"\(").replace(")", r"\)") in frame["content"]
                    assert URL in frame["content"]
                break
        else:
            pytest.fail("No final event")
    if disabled_command:
        assert requests == [] and not model.indexes
        assert [m.content for m in ctr.sessions.list_messages(session.id)] == ["PRIVATE_QA_HISTORY_SENTINEL"]
        return model, 0
    assert requests == [("GET", URL)], "Search must not perform another HTTP read"
    messages = ctr.sessions.list_messages(session.id)
    if enabled and use_command and cookie:
        if missing:
            assert "public_web_quote" not in messages[-1].meta
        else:
            assert messages[-1].meta["public_web_quote"] == {"text": fact, "source": URL}
    persisted = json.dumps([m.content for m in messages] + [m.meta for m in messages], ensure_ascii=False)
    assert page not in persisted and FORBIDDEN_UNRELATED not in persisted
    serialized = json.dumps(events, ensure_ascii=False)
    assert FORBIDDEN_UNRELATED not in serialized and "UNVERIFIED_STREAM_TEXT" not in serialized
    if model.search_ids:
        assert all(rid not in serialized and rid not in persisted for rid in model.search_ids)
    with sqlite3.connect(ctr.paths.state_dir / "tool_results.sqlite3") as db:
        raw_count = db.execute("SELECT COUNT(*) FROM stored_results WHERE tool_name = 'web_fetch'").fetchone()[0]
    return model, raw_count


def test_browser_pilot_uses_less_model_context_and_does_not_save_raw(tmp_path, project_root, monkeypatch):
    assert 80_000 < len(PAGE.encode()) < 100_000
    base, base_cache = run_browser_case(tmp_path / "base", project_root, monkeypatch, enabled=False)
    pilot, pilot_cache = run_browser_case(tmp_path / "pilot", project_root, monkeypatch, enabled=True)
    assert base_cache == 1 and pilot_cache == 0
    assert len(pilot.indexes) == 1 and len(pilot.search_ids) == 1
    old_bytes = sum(len(s.encode()) for s in base.results[0])
    new_bytes = sum(len(s.encode()) for s in pilot.results[0])
    print(f"web_fetch A/B: {old_bytes} -> {new_bytes} bytes across preview + one lookup")
    assert new_bytes <= old_bytes * 0.20
    # Context is destroyed even if the caller kept the earlier Python object.
    stale = pilot.indexes[0]
    assert FACT not in stale.search(stale.scope, pilot.search_ids[0], "смета объекта Север")


def test_model_declines_but_server_can_quote_ranked_evidence(tmp_path, project_root, monkeypatch):
    model, raw_count = run_browser_case(tmp_path, project_root, monkeypatch, enabled=True, decline=True)
    assert len(model.indexes) == 1 and raw_count == 0


def test_missing_evidence_returns_without_model(tmp_path, project_root, monkeypatch):
    model, raw_count = run_browser_case(tmp_path, project_root, monkeypatch, enabled=True, missing=True)
    assert not model.indexes and raw_count == 0


@pytest.mark.parametrize(("question", "missing"), [(RU_NOTE, False), (RU_REMOVE, True), (EN_NOTE, False)])
def test_cross_language_pilot_preserves_evidence_and_refusal(tmp_path, project_root, monkeypatch, question, missing):
    page = PAGE.replace(FACT, PAGE_NOTE)
    model, raw_count = run_browser_case(
        tmp_path, project_root, monkeypatch, enabled=True, question=question, fact=PAGE_NOTE,
        page=page, missing=missing, decline=True,
    )
    assert raw_count == 0
    assert len(model.indexes) == (0 if missing else 1)


def test_disabled_command_never_reaches_any_provider(tmp_path, project_root, monkeypatch):
    run_browser_case(tmp_path, project_root, monkeypatch, enabled=False, disabled_command=True)


def test_token_only_socket_keeps_existing_path(tmp_path, project_root, monkeypatch):
    model, raw_count = run_browser_case(tmp_path, project_root, monkeypatch, enabled=True, cookie=False)
    assert raw_count == 1 and model.indexes == [None] and model.search_ids == []


def test_regular_browser_turn_unchanged_with_flag(tmp_path, project_root, monkeypatch):
    model, raw_count = run_browser_case(tmp_path, project_root, monkeypatch, enabled=True, use_command=False)
    assert raw_count == 1 and model.indexes == [None] and model.search_ids == []


def test_pilot_rejects_mixed_native_auth_before_running_model(tmp_path, project_root, monkeypatch):
    monkeypatch.setenv("JARVIS_PUBLIC_WEB_CONTEXT", "1")
    monkeypatch.setenv("JARVIS_ALLOWED_HOSTS", "testserver,localhost")
    model = ScriptedModel()
    ctr = AppContainer.build(
        code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains",
        engine_override=model, force_login=True,
    )
    token = ctr.auth.setup_admin("qa-owner", "synthetic-password-for-local-test")
    session = ctr.sessions.create_session(brain="Brain Default", title="QA", channel="web")
    for headers in [
        {"authorization": f"Bearer {token}"},
        {"authorization": f"Bearer {token}", "cookie": f"{SESSION_COOKIE_NAME}={token}", "origin": "http://testserver"},
        {"cookie": f"{SESSION_COOKIE_NAME}={token}"},
        {"cookie": f"{SESSION_COOKIE_NAME}={token}", "origin": "http://testserver"},
    ]:
        valid_cookie_origin = "cookie" in headers and "origin" in headers and "authorization" not in headers
        with (
            TestClient(create_app(ctr, enable_scheduler=False)) as client,
            client.websocket_connect("/ws/chat", headers=headers) as ws,
        ):
            assert ws.receive_json()["type"] == "hello"
            ws.send_json({
                "type": "send", "session_id": session.id, "content": f"/веб-контекст {URL} Факт?",
                "mode": "full" if valid_cookie_origin else "suggest", "provider": "local-llama",
            })
            assert ws.receive_json()["type"] == "error"
    assert not model.indexes and not ctr.sessions.list_messages(session.id)


@pytest.mark.asyncio
async def test_stop_immediately_closes_active_context(tmp_path, project_root, monkeypatch):
    import asyncio

    monkeypatch.setenv("JARVIS_PUBLIC_WEB_CONTEXT", "1")
    started = asyncio.Event()
    release = asyncio.Event()
    indexes = []

    class BlockedModel:
        async def stream(self, request):
            current = active_public_web_context.get()
            assert current is not None
            indexes.append(current)
            started.set()
            await release.wait()
            yield EngineEvent(type="final", content="ok")

    ctr = AppContainer.build(
        code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains",
        engine_override=BlockedModel(),
    )
    async def transport(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == URL
        return httpx.Response(200, text=PAGE, headers={"Content-Type": "text/plain"})

    ctr.chat_runtime._hub = MCPHubGateway(
        code_dir=project_root, state_dir=ctr.paths.state_dir, port=ctr.port,
        vaults=ctr.vaults, secrets_store=ctr.secrets, http_transport=httpx.MockTransport(transport),
    )
    session = ctr.sessions.create_session(brain="Brain Default", title="QA", channel="web")
    ctr.chat_runtime.start_turn(
        session_id=session.id, user_text=f"/веб-контекст {URL} Смета объекта Север?",
        provider="local-llama", public_web_owner="test-authorized-owner",
    )
    try:
        await asyncio.wait_for(started.wait(), 3)
        assert indexes[0].is_active()
        assert ctr.chat_runtime.stop_turn(session.id)
        assert not indexes[0].is_active()
    finally:
        release.set()
        await ctr.chat_runtime.shutdown()
