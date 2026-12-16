"""Synthetic end-to-end API tests. No user vault, account, microphone, or network."""
import base64
import io
import json
import runpy
import sqlite3
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from xml.etree import ElementTree as ET

import httpx
import pytest
from fastapi.testclient import TestClient

from app.brain import calc_rows
from app.brain.voice_rows import CALC_NAME, LABELS
from app.container import AppContainer
from app.integrations.models import AccountStatus, ConnectedAccount
from app.main import create_app
from app.voice import stt

ROOT = "/api/brain/rows"
SCOPE = "https://www.googleapis.com/auth/spreadsheets"


def draft(*, google=False):
    target = {"kind": "calc"}
    if google:
        target = {"kind": "sheets", "account_id": "qa", "spreadsheet_id": "example_ab-12", "sheet": "Тест # O'Brien"}
    return {
        "draft_id": str(uuid.uuid4()), "target": target, "columns": list(LABELS),
        "fields": {"client": "Север & Юг", "date": "15.12.2026", "amount": "1 200,50", "currency": "eur"},
    }


def preview(client, body):
    response = client.post(ROOT + "/preview", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def ready(client, body):
    view = preview(client, body)
    assert not view["errors"] and view["token"], view
    return {**body, "token": view["token"], "confirmed": True}


def confirm(client, data):
    response = client.post(ROOT + "/confirm", json=data)
    assert response.status_code == 200, response.text
    return response.json()["status"]


def sheets(container, handler, scopes=None):
    service = container.integrations
    account = ConnectedAccount("qa", "google_sheets", "test@example.invalid", status=AccountStatus.CONNECTED,
                               scopes=[SCOPE] if scopes is None else scopes)
    service.storage.save_account(account)
    service.storage.save_credentials("qa", access_token="synthetic-only")
    provider = service.registry.get_provider("google_sheets")
    provider._http_transport = httpx.MockTransport(handler)
    return account


@pytest.mark.parametrize("field,bad", [
    ("date", "31.02.2026"), ("date", "15.12.26"), ("date", "2026-02-29"),
    ("client", " "), ("client", "А\nБ"), ("amount", "5 руб."), ("amount", "-1"),
    ("amount", "1.234"), ("amount", "0"), ("amount", "1e5"), ("amount", "NaN"),
    ("amount", "12 34"), ("amount", "1,500.10"), ("currency", "BAD"),
])
def test_no_ticket_for_invalid_fields(client, field, bad):
    data = draft()
    data["fields"][field] = bad
    view = preview(client, data)
    assert field in view["errors"] and not view["token"] and not view["values"]
    assert client.get(ROOT + "/calc.ods").status_code == 404


@pytest.mark.parametrize("code", ["BYN", "RUB", "USD", "EUR", "PLN"])
def test_calc_preview_preserves_confirmable_iso_currency(client, code):
    data = draft()
    data["fields"]["currency"] = code.lower()
    view = preview(client, data)
    assert view["values"][-1] == code and not view["errors"] and view["token"]
    assert client.get(ROOT + "/calc.ods").status_code == 404


@pytest.mark.parametrize("ambiguous", ["рубль", "рубли", "российский рубль", "BYR", "GBP", ""])
def test_calc_preview_rejects_unselected_or_unsupported_currency(client, ambiguous):
    data = draft()
    data["fields"]["currency"] = ambiguous
    view = preview(client, data)
    assert "currency" in view["errors"] and not view["token"]
    assert client.get(ROOT + "/calc.ods").status_code == 404


@pytest.mark.parametrize("decimal", ["158000", "158 000", "158000,00"])
def test_calc_preview_accepts_validated_large_number_without_guessing(client, decimal):
    data = draft()
    data["fields"].update(client="Север", date="12.10.2027", amount=decimal, currency="BYN")
    view = preview(client, data)
    assert view["values"] == ["Север", "2027-10-12", 158000, "BYN"] and view["token"]
    assert client.get(ROOT + "/calc.ods").status_code == 404
    data["fields"]["amount"] = "158 тысяч, колонка"
    invalid = preview(client, data)
    assert "amount" in invalid["errors"] and not invalid["token"]


@pytest.mark.parametrize("range_amount", ["150-285", "150 – 285", "150—285", "150−285", "от 150 до 285"])
def test_amount_ranges_never_get_a_ticket_or_write(client, range_amount):
    data = draft()
    data["fields"].update(client="Тест Моторс", date="14.12.2027", amount=range_amount, currency="BYN")
    result = preview(client, data)
    assert "amount" in result["errors"] and not result["token"] and not result["values"]
    assert client.get(ROOT + "/calc.ods").status_code == 404
    data["fields"]["amount"] = "150285"
    confirmed = ready(client, data)
    altered = {**confirmed, "fields": {**confirmed["fields"], "amount": range_amount}}
    assert confirm(client, altered) == "failed"
    assert client.get(ROOT + "/calc.ods").status_code == 404
    assert confirm(client, confirmed) == "saved"
    assert confirm(client, confirmed) == "duplicate"



    data = draft()
    del data["fields"]["client"]
    data["columns"] = ["date"] * 4
    assert {"client", "columns"} == preview(client, data)["errors"].keys()
    data["fields"]["amount"] = True
    assert client.post(ROOT + "/preview", json=data).status_code == 422
    assert client.post(ROOT + "/preview", json={**draft(), "note": "not allowed"}).status_code == 422
    assert client.post(ROOT + "/preview", json={**draft(), "target": {"kind": "calc", "path": "x"}}).status_code == 422


def test_cancel_changed_or_expired_preview_never_writes(client, container):
    body = ready(client, draft())
    assert confirm(client, {**body, "confirmed": False}) == "failed"
    assert confirm(client, {**body, "fields": {**body["fields"], "client": "Другой"}}) == "failed"
    assert confirm(client, {**body, "columns": list(reversed(body["columns"]))}) == "failed"
    assert confirm(client, {**body, "draft_id": str(uuid.uuid4())}) == "failed"
    assert confirm(client, {**body, "token": "invalid"}) == "failed"
    assert client.post(ROOT + "/confirm", json={**body, "confirmed": "true"}).status_code == 422
    db_path = container.paths.state_dir / "voice_rows.sqlite3"
    assert "Север".encode() not in db_path.read_bytes()
    assert body["token"].encode() not in db_path.read_bytes()
    with sqlite3.connect(db_path) as db:
        db.execute("UPDATE drafts SET expires=0")
    assert confirm(client, body) == "failed"
    assert not (container.paths.state_dir / CALC_NAME).exists()


def test_calc_two_clicks_then_new_row_restart_and_read_back(client, container, project_root):
    data = draft()
    data["columns"] = ["currency", "date", "client", "amount"]
    view = preview(client, data)
    assert view["values"] == ["EUR", "2026-12-15", "Север & Юг", 1200.5]
    assert CALC_NAME in view["destination"] and client.get(ROOT + "/calc-schema").json() == {"columns": []}
    body = {**data, "token": view["token"], "confirmed": True}
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: confirm(client, body), range(2)))
    assert results.count("saved") == 1 and set(results) <= {"saved", "duplicate", "uncertain"}
    assert confirm(client, body) == "duplicate"
    assert not preview(client, data)["token"]
    assert client.get(ROOT + "/calc-schema").json()["columns"] == data["columns"]
    assert "columns" in preview(client, draft())["errors"]
    other = {**data, "draft_id": str(uuid.uuid4()), "fields": {**data["fields"], "client": "=1+1"}}
    assert confirm(client, ready(client, other)) == "saved"
    restarted = AppContainer.build(code_dir=project_root, state_dir=container.paths.state_dir,
                                   brains_dir=container.paths.brains_dir, force_login=False)
    with TestClient(create_app(restarted, enable_scheduler=False)) as tc:
        assert confirm(tc, body) == "duplicate"
        response = tc.get(ROOT + "/calc.ods")
    assert response.status_code == 200 and response.headers["content-type"] == calc_rows.MIME
    assert response.content == (container.paths.state_dir / CALC_NAME).read_bytes()
    with zipfile.ZipFile(io.BytesIO(response.content)) as book:
        assert book.testzip() is None and book.infolist()[0].filename == "mimetype"
        assert book.infolist()[0].compress_type == zipfile.ZIP_STORED
        assert book.read("mimetype").decode() == calc_rows.MIME
        ET.fromstring(book.read("META-INF/manifest.xml"))
        root = ET.fromstring(book.read("content.xml"))
    # Read via the existing LibreOffice connector's independent FODS reader.
    reader = runpy.run_path(str(project_root / "deploy/connectors/libreoffice/extract_upload.py"))
    assert list(reader["lines"](root, "fods")) == [
        "[Строки]", "Валюта\tДата\tКлиент\tСумма",
        "EUR\t2026-12-15\tСевер & Юг\t1200.50", "EUR\t2026-12-15\t=1+1\t1200.50",
    ]
    cells = list(root.iter(calc_rows.TABLE + "table-cell"))
    assert all(calc_rows.TABLE + "formula" not in c.attrib for c in cells)
    assert cells[5].get(calc_rows.OFFICE + "date-value") == "2026-12-15"
    assert cells[7].get(calc_rows.OFFICE + "value") == "1200.50"


def test_calc_external_edits_and_failed_writes_never_overwrite(client, container, monkeypatch):
    assert confirm(client, ready(client, draft())) == "saved"
    path = container.paths.state_dir / CALC_NAME
    original = path.read_bytes()
    calls = []

    def fail(*args):
        calls.append(True)
        raise OSError("disk error")

    monkeypatch.setattr(calc_rows, "_append", fail)
    body = ready(client, draft())
    assert confirm(client, body) == confirm(client, body) == "uncertain"
    assert len(calls) == 1 and path.read_bytes() == original
    path.write_bytes(b"externally modified")
    assert confirm(client, ready(client, draft())) == "failed"
    assert path.read_bytes() == b"externally modified"
    assert client.get(ROOT + "/calc.ods").status_code == 409


def test_google_readonly_wrong_account_and_target(client, container):
    body = draft(google=True)
    assert "target" in preview(client, body)["errors"]
    sheets(container, lambda _: pytest.fail("no request"), [SCOPE + ".readonly"])
    assert "target" in preview(client, body)["errors"]
    sheets(container, lambda _: pytest.fail("no request"))
    for key, value in (("account_id", ""), ("spreadsheet_id", "../bad"), ("sheet", "Other!A:B")):
        changed = {**body, "target": {**body["target"], key: value}}
        assert "target" in preview(client, changed)["errors"]


def header_reply(columns=tuple(LABELS)):
    return httpx.Response(200, json={
        "range": "'Тест # O''Brien'!A1:D1", "majorDimension": "ROWS",
        "values": [[LABELS[field] for field in columns]],
    })


@pytest.mark.parametrize("strict", ["", "require_for_full_tools", "require_for_write_tools"])
def test_google_raw_mapping_one_write_no_note(client, container, strict):
    if strict:
        container.settings.update({"approval": {strict: True}})
    calls = []

    def respond(request):
        calls.append(request)
        if request.method == "GET":
            return header_reply(data["columns"])
        return httpx.Response(200, json={"updates": {
            "updatedRows": 1, "updatedCells": 4, "updatedRange": "'Тест # O''Brien'!A9:D9",
        }})

    sheets(container, respond)
    data = draft(google=True)
    data["columns"] = ["date", "client", "currency", "amount"]
    data["fields"]["client"] = "=1+1"
    body = ready(client, data)
    changed = {**body, "target": {**body["target"], "sheet": "Другой"}}
    assert confirm(client, changed) == "failed" and not calls
    response = client.post(ROOT + "/confirm", json=body).json()
    assert response["status"] == "saved" and "A9:D9" in response["message"], response
    assert confirm(client, body) == "duplicate" and len(calls) == 2
    assert calls[0].method == "GET" and calls[0].url.path.endswith("/values/'Тест # O''Brien'!A1:D1")
    assert not calls[0].content
    history = container.approvals.list_history(session_id="voice-row:" + body["draft_id"])
    assert len(history) == 1 and history[0]["status"] == "consumed"
    assert "=1+1" not in str(history) and "example_ab-12" not in str(history)
    request = calls[1]
    assert request.method == "POST" and request.url.host == "sheets.googleapis.com"
    audit = str(container.integrations.list_executions())
    assert "voice-row" in audit and "=1+1" not in audit and "example_ab-12" not in audit
    assert request.url.path.endswith("/example_ab-12/values/'Тест # O''Brien'!A:D:append")
    assert request.url.params["valueInputOption"] == "RAW"
    assert json.loads(request.content) == {"values": [["2026-12-15", "=1+1", "EUR", 1200.5]]}


@pytest.mark.parametrize("fail", ["timeout", "503", "empty", "two", "bool", "partial", "missing", "wrong-book", "wrong-tab", "shifted", "spread", "header"])
def test_google_ambiguous_write_no_blind_replay(client, container, fail):
    calls = []

    def respond(request):
        calls.append(request)
        if request.method == "GET":
            return header_reply()
        if fail == "timeout":
            raise httpx.ReadTimeout("synthetic", request=request)
        if fail == "503":
            return httpx.Response(503, text="private server reason")
        updates = {
            "empty": {}, "two": {"updatedRows": 2, "updatedCells": 4},
            "bool": {"updatedRows": True, "updatedCells": 4}, "partial": {"updatedRows": 1, "updatedCells": 2},
        }
        ranges = {
            "wrong-tab": "Other!A2:D2", "shifted": "'Тест # O''Brien'!B2:E2",
            "spread": "'Тест # O''Brien'!A2:D3", "header": "'Тест # O''Brien'!A1:D1",
        }
        receipt = updates.get(fail, {"updatedRows": 1, "updatedCells": 4})
        if fail != "missing":
            receipt["updatedRange"] = ranges.get(fail, "'Тест # O''Brien'!A2:D2")
        if fail == "wrong-book":
            receipt["spreadsheetId"] = "other"
        return httpx.Response(200, json={"updates": receipt})

    sheets(container, respond)
    data = draft(google=True)
    body = ready(client, data)
    assert confirm(client, body) == "uncertain"
    assert confirm(client, body) == "uncertain"
    assert not preview(client, data)["token"] and [call.method for call in calls] == ["GET", "POST"]
    assert "private server reason" not in str(container.integrations.list_executions())


async def test_legacy_sheets_still_user_entered(container):
    calls = []
    account = sheets(container, lambda r: calls.append(r) or httpx.Response(200, json={}))
    provider = container.integrations.registry.get_provider("google_sheets")
    args = {"spreadsheet_id": "dummy", "values": [["=1+1"]]}
    await provider.execute_action("sheets_append_values", args, account, {"access_token": "synthetic-only"})
    assert calls[0].url.params["valueInputOption"] == "USER_ENTERED"
    with pytest.raises(ValueError):
        await provider.execute_action("sheets_append_values", {**args, "value_input_option": "unsafe"}, account, {})
    assert len(calls) == 1


def test_stt_local_only_no_keys_no_cloud(client, monkeypatch):
    calls = []

    async def local(*args, **kwargs):
        calls.append(kwargs)
        return ""

    async def cloud(*args, **kwargs):
        pytest.fail("unexpected cloud fallback")

    monkeypatch.setattr(stt, "_is_ffmpeg_available", lambda: True)
    monkeypatch.setattr(stt, "transcribe_audio_file", local)
    monkeypatch.setattr(stt, "_transcribe_cloud", cloud)
    response = client.post("/api/voice/stt-base64", json={
        "audio_base64": base64.b64encode(b"synthetic").decode(), "language": "ru", "local_only": True,
    })
    assert response.json() == {"text": ""} and calls == [{"language": "ru", "local_only": True}]


@pytest.mark.parametrize("problem", ["wrong-order", "missing", "wrong-tab", "timeout", "columns"])
def test_google_header_mismatch_stops_before_write(client, container, problem):
    calls = []

    def respond(request):
        calls.append(request.method)
        if problem == "timeout":
            raise httpx.ReadTimeout("synthetic", request=request)
        result = header_reply().json()
        if problem == "wrong-order":
            result["values"][0].reverse()
        if problem == "wrong-tab":
            result["range"] = "Other!A1:D1"
        if problem == "missing":
            result["values"] = []
        if problem == "columns":
            result["majorDimension"] = "COLUMNS"
        return httpx.Response(200, json=result)

    sheets(container, respond)
    body = ready(client, draft(google=True))
    assert not calls
    response = client.post(ROOT + "/confirm", json=body).json()
    assert response["status"] == "failed" and "A1:D1" in response["message"]
    assert confirm(client, body) == "failed" and calls == ["GET"]


@pytest.mark.parametrize("change", ["sheet", "cells", "account", "identifier", "session", "timeout", "reuse"])
async def test_strict_row_approval_bound_to_one_exact_append(container, change):
    from app.hub.permissions import ExecutionContext
    calls = []
    account = sheets(container, lambda req: calls.append(req.method) or httpx.Response(200, json={}))
    args = {"spreadsheet_id": "demo", "range": "'Demo'!A:D", "value_input_option": "RAW",
            "values": [["Test", "2026-12-15", 12, "EUR"]]}
    session_id = "voice-row:" + str(uuid.uuid4())
    brain = "Brain Default"
    aid = container.approvals.record_confirmed_sheet_row(
        session_id=session_id, brain=brain, account_id=account.id, account_identifier=account.account_identifier,
        args=args, timeout_s=0.0000001 if change == "timeout" else 120,
    )
    if change == "sheet":
        args["range"] = "'Other'!A:D"
    if change == "cells":
        args["values"][0][2] = 20
    if change == "session":
        session_id += "-other"
    if change == "account":
        account.id = "other"
        container.integrations.storage.save_account(account)
        container.integrations.storage.save_credentials("other", access_token="synthetic-only")
    if change == "identifier":
        account.account_identifier = "other@example.invalid"
        container.integrations.storage.save_account(account)
    context = ExecutionContext.from_params(
        session_id=session_id, brain=brain, source="voice-row", run_mode="auto", operation_id=aid,
    )

    async def execute():
        return await container.integrations.executor.execute_structured(
            "sheets_append_values", args, account_id=account.id, run_mode="auto",
            session_id=session_id, brain=brain, approval_config={"require_for_write_tools": True},
            context=context, retry_reads=False,
        )

    if change == "reuse":
        assert (await execute()).status == "success"
    assert (await execute()).status == "denied"
    assert calls == (["POST"] if change == "reuse" else [])


def test_missing_owner_session_and_foreign_origin_are_blocked(container):
    container.auth.setup_admin("sample-owner", "synthetic-local-test-2026")
    with TestClient(create_app(container, enable_scheduler=False)) as tc:
        assert tc.get(ROOT + "/calc.ods").status_code == 401
        assert tc.post(ROOT + "/preview", json=draft()).status_code == 401
        assert tc.post(ROOT + "/confirm", json={}, headers={"Origin": "https://example.invalid"}).status_code == 403


async def test_local_stt_even_with_credentials_never_calls_provider(monkeypatch):
    monkeypatch.setattr(stt, "_is_ffmpeg_available", lambda: False)
    monkeypatch.setattr(stt, "_transcribe_cloud", lambda *_a, **_kw: pytest.fail("unexpected provider"))
    assert await stt.transcribe_audio_bytes(b"sample", language="ru", openai_key="fake", local_only=True) == ""
