"""Test the shared desktop/mobile chat path without opening an external service."""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest

from app.container import AppContainer
from app.engines.base import EngineEvent
from app.integrations.models import AccountStatus, ConnectedAccount

TOOL = "sheets_create_spreadsheet"
HEADERS = ["Номер телефона", "ФИО", "Email", "Тема звонка"]
TITLE = "Звонки клиентов — синтетический тест"
TABLE_URL = "https://docs.google.com/spreadsheets/d/qa_spreadsheet/edit"


@pytest.mark.asyncio
@pytest.mark.parametrize("run_mode", ["full", "suggest"])
async def test_create_google_sheet_through_chat_with_headers(tmp_path: Path, project_root: Path, run_mode):
    requests = []
    holder = {}

    def google(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "sheets.googleapis.com"
        assert request.headers["Authorization"] == "Bearer synthetic-google-token"
        requests.append((request.method, request.url, json.loads(request.content)))
        if request.method == "POST":
            return httpx.Response(200, json={
                "spreadsheetId": "qa_spreadsheet",
                "spreadsheetUrl": TABLE_URL,
                "properties": {"title": TITLE},
                "sheets": [{"properties": {"sheetId": 0, "title": "Лист1"}}],
            })
        assert request.method == "PUT"
        return httpx.Response(200, json={"updatedCells": 4})

    class Model:
        async def stream(self, request):
            names = {t["name"] for t in request.tools}
            holder["names"] = names
            if TOOL not in names:
                yield EngineEvent(type="final", content="Создание недоступно в этом режиме.")
                return
            assert request.tool_executor is not None
            raw = await request.tool_executor(TOOL, {"title": TITLE, "headers": HEADERS})
            result = json.loads(raw)
            assert result["spreadsheet_id"] == "qa_spreadsheet"
            assert result["headers_written"] == len(HEADERS)
            assert result["url"] == TABLE_URL
            yield EngineEvent(type="final", content=f"[Открыть таблицу]({result['url']})")

    ctr = AppContainer.build(
        code_dir=project_root,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        engine_override=Model(),
    )
    provider = ctr.integrations.registry.get_provider("google_sheets")
    provider._http_transport = httpx.MockTransport(google)
    storage = ctr.integrations.storage
    storage.save_account(ConnectedAccount(
        id="sheets-qa", provider_id="google_sheets", account_identifier="sheets-qa@example.invalid",
        status=AccountStatus.CONNECTED, scopes=["https://www.googleapis.com/auth/spreadsheets"],
    ))
    storage.save_credentials("sheets-qa", access_token="synthetic-google-token", expires_at=time.time() + 3600)
    session = ctr.sessions.create_session(brain="Brain Default", title="Google Sheets QA")
    ctr.chat_runtime.start_turn(
        session_id=session.id, provider="local-llama", run_mode=run_mode,
        user_text="Создай новую Google таблицу «Звонки клиентов» с четырьмя заголовками.",
    )
    await ctr.chat_runtime.wait_turn(session.id, timeout=10)
    messages = ctr.sessions.list_messages(session.id)
    if run_mode == "full":
        assert TOOL in holder["names"]
        assert TABLE_URL in messages[-1].content
        assert [req[0] for req in requests] == ["POST", "PUT"]
        assert requests[0][2]["properties"]["title"] == TITLE
        assert requests[1][1].params["valueInputOption"] == "RAW"
        assert requests[1][2]["values"] == [HEADERS]
    else:
        assert TOOL not in holder["names"]
        assert requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize("via_universal", [False, True])
@pytest.mark.parametrize("approved", [False, True])
async def test_sheets_create_keeps_approval_and_session(tmp_path, project_root, via_universal, approved):
    calls = []

    def fake_google(request):
        calls.append(request.method)
        return httpx.Response(200, json={"spreadsheetId": "qa_spreadsheet"})

    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains")
    ctr.settings.update({"approval": {"require_for_write_tools": True, "timeout_s": 3}})
    ctr.integrations.registry.get_provider("google_sheets")._http_transport = httpx.MockTransport(fake_google)
    storage = ctr.integrations.storage
    storage.save_account(ConnectedAccount(
        id="sheets-confirm", provider_id="google_sheets", account_identifier="test@example.invalid",
        status=AccountStatus.CONNECTED, scopes=["https://www.googleapis.com/auth/spreadsheets"],
    ))
    storage.save_credentials("sheets-confirm", access_token="synthetic-google-token", expires_at=time.time() + 3600)
    session_id = "sheets-approval-qa"
    name = "integration_execute_tool" if via_universal else TOOL
    args = {"title": TITLE}
    if via_universal:
        args = {"action_id": TOOL, "arguments": args}
    task = asyncio.create_task(ctr.hub.call_tool(
        name=name, args=args, brain="Brain Default", session_id=session_id, run_mode="full",
        source="mobile" if via_universal else "web",
    ))
    try:
        for _ in range(100):
            pending = ctr.approvals.list_pending(session_id)
            if pending or task.done():
                break
            await asyncio.sleep(0.01)
        assert calls == []
        assert len(pending) == 1
        assert pending[0]["tool_name"] == TOOL
        assert pending[0]["account_id"] == "sheets-confirm"
        assert pending[0]["channel"] == ("mobile" if via_universal else "web")
        assert await ctr.approvals.resolve(pending[0]["approval_id"], approved=approved)
        result = await asyncio.wait_for(task, 2)
        assert calls == (["POST"] if approved else [])
        assert (TABLE_URL in result) is approved
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
