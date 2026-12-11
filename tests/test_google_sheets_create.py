import asyncio
import json

import httpx
import pytest

from app.integrations.models import RiskLevel
from app.integrations.providers.google_sheets import GoogleSheetsProvider, SHEETS_API_BASE


def run_action(handler, args):
    provider = GoogleSheetsProvider(http_transport=httpx.MockTransport(handler))
    action = next(a for a in provider.list_actions() if a.id == "sheets_create_spreadsheet")
    assert action.risk_level == RiskLevel.WRITE
    assert action.parameters["required"] == ["title"]
    return asyncio.run(provider.execute_action(action.id, args, None, {"access_token": "synthetic"}))


@pytest.mark.parametrize("fail_headers", [False, True])
def test_create_and_fill(fail_headers):
    methods = []
    columns = ["Телефон", "Имя", "Email", "=1+1"]
    def handle(req):
        methods.append(req.method)
        assert req.headers["authorization"] == "Bearer synthetic"
        if req.method == "POST":
            assert str(req.url) == SHEETS_API_BASE
            assert json.loads(req.content)["properties"]["title"] == "Звонки клиентов"
            return httpx.Response(200, json={"spreadsheetId": "test_123", "spreadsheetUrl": "https://wrong.invalid"})
        assert req.url.path.endswith("/test_123/values/'O''Brien'!A1")
        assert req.url.params["valueInputOption"] == "RAW"
        assert json.loads(req.content)["values"] == [columns]
        return httpx.Response(503 if fail_headers else 200, json={"updatedCells": 4})
    result = run_action(handle, {"title": "Звонки клиентов", "sheet_title": "O'Brien", "headers": columns})
    assert methods == ["POST", "PUT"]
    assert result["url"] == "https://docs.google.com/spreadsheets/d/test_123/edit"
    assert result["headers_written"] == (None if fail_headers else 4)
    if fail_headers:
        assert result["status"] == "partial"


def test_create_blank():
    def handle(req):
        assert req.method == "POST"
        return httpx.Response(200, json={"spreadsheetId": "abc"})
    assert run_action(handle, {"title": "Тест"})["headers_written"] == 0


@pytest.mark.parametrize("args", [{}, {"title": " "}, {"title": "T", "headers": "bad"}, {"title": "T", "headers": [""]}])
def test_invalid_before_network(args):
    with pytest.raises(ValueError):
        run_action(lambda _: pytest.fail("unexpected network call"), args)


@pytest.mark.parametrize("status", [200, 503, 408, 0])
def test_uncertain_create_never_replayed(status):
    calls = []
    def handle(req):
        calls.append(req.method)
        if not status:
            raise httpx.ReadTimeout("synthetic")
        return httpx.Response(status, json={"spreadsheetId": "../evil"})
    with pytest.raises(ConnectionError):
        run_action(handle, {"title": "T"})
    assert calls == ["POST"]
