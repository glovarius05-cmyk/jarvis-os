"""Comprehensive tests for the Jarvis Integration Engine."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.hub.approval import ApprovalManager
from app.hub.gateway import MCPHubGateway
from app.hub.permissions import PermLevel
from app.integrations.models import (
    AccountStatus,
    ActionDef,
    ConnectedAccount,
    OAuthSession,
    RiskLevel,
)
from app.integrations.oauth import OAuthClientConfig, OAuthEngine, generate_pkce_pair
from app.integrations.policy import IntegrationPolicy, sanitize_untrusted_content
from app.integrations.providers.gmail import GmailProvider
from app.integrations.providers.google_calendar import GoogleCalendarProvider
from app.integrations.providers.google_drive import GoogleDriveProvider
from app.integrations.providers.slack import SlackProvider
from app.integrations.service import IntegrationService
from app.integrations.storage import IntegrationStorage
from app.security.secrets import SecretStore


@pytest.fixture
def temp_env(tmp_path: Path):
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    secrets = SecretStore(state_dir)
    return state_dir, secrets


def test_pkce_and_state_generation():
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) >= 43
    assert len(challenge) > 20
    assert "=" not in challenge


def test_storage_and_encryption_at_rest(temp_env):
    state_dir, secrets = temp_env
    storage = IntegrationStorage(state_dir / "integrations.sqlite3", secrets)

    # 1. Save and retrieve account
    acc = ConnectedAccount(
        id="acc_gmail_test_1",
        provider_id="gmail",
        account_identifier="director@company.com",
        account_name="Work Gmail",
        status=AccountStatus.CONNECTED,
        scopes=["https://www.googleapis.com/auth/gmail.readonly"],
        created_at=time.time(),
        updated_at=time.time(),
    )
    storage.save_account(acc)

    fetched = storage.get_account("acc_gmail_test_1")
    assert fetched is not None
    assert fetched.account_identifier == "director@company.com"
    assert fetched.status == AccountStatus.CONNECTED

    # 2. Save credentials and ensure ciphertext in DB is encrypted
    storage.save_credentials(
        "acc_gmail_test_1",
        access_token="ya29.super_secret_access_token",
        refresh_token="1//super_secret_refresh_token",
        expires_at=time.time() + 3600,
    )

    # Direct raw SQLite check: plaintext must NOT exist in the database
    conn = sqlite3.connect(str(state_dir / "integrations.sqlite3"))
    row = conn.execute("SELECT access_token, refresh_token FROM credentials WHERE account_id = 'acc_gmail_test_1'").fetchone()
    conn.close()

    assert "super_secret" not in row[0]
    assert row[0].startswith("enc:")
    assert "super_secret" not in row[1]
    assert row[1].startswith("enc:")

    # High-level retrieval returns decrypted tokens
    creds = storage.get_credentials("acc_gmail_test_1")
    assert creds["access_token"] == "ya29.super_secret_access_token"
    assert creds["refresh_token"] == "1//super_secret_refresh_token"


def test_oauth_session_lifecycle(temp_env):
    state_dir, secrets = temp_env
    storage = IntegrationStorage(state_dir / "integrations.sqlite3", secrets)

    sess = OAuthSession(
        state="xyz_random_state_123",
        provider_id="gmail",
        code_verifier="pkce_verifier_abc",
        redirect_uri="http://localhost:8000/callback",
        requested_scopes=["email"],
        created_at=time.time(),
        expires_at=time.time() + 60,
    )
    storage.create_oauth_session(sess)

    # First consume succeeds
    consumed = storage.consume_oauth_session("xyz_random_state_123")
    assert consumed is not None
    assert consumed.code_verifier == "pkce_verifier_abc"

    # Second consume must return None (one-time use)
    assert storage.consume_oauth_session("xyz_random_state_123") is None


def test_security_policy_and_approval():
    policy = IntegrationPolicy()
    action_read = ActionDef("gmail_search", "gmail", "Search", "desc", {}, RiskLevel.READ)
    action_send = ActionDef("gmail_send_draft", "gmail", "Send", "desc", {}, RiskLevel.SENSITIVE)
    action_cal = ActionDef("calendar_create_event", "google_calendar", "Create Event", "desc", {}, RiskLevel.WRITE)

    assert policy.determine_risk(action_read, {}) == RiskLevel.READ
    assert policy.determine_risk(action_send, {}) == RiskLevel.SENSITIVE
    # Event without attendees is WRITE
    assert policy.determine_risk(action_cal, {"summary": "Internal focus"}) == RiskLevel.WRITE
    # Event with attendees escalates to SENSITIVE
    assert policy.determine_risk(action_cal, {"summary": "Client pitch", "attendees": ["client@corp.com"]}) == RiskLevel.SENSITIVE


@pytest.mark.asyncio
async def test_gmail_provider_mock(temp_env):
    state_dir, secrets = temp_env

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/profile" in url:
            return httpx.Response(200, json={"emailAddress": "ceo@firm.ru", "messagesTotal": 42, "threadsTotal": 10})
        if "/messages?" in url:
            return httpx.Response(200, json={"messages": [{"id": "msg_123"}]})
        if "/messages/msg_123" in url:
            return httpx.Response(200, json={
                "id": "msg_123",
                "threadId": "th_1",
                "snippet": "Счет на оплату №54",
                "payload": {"headers": [{"name": "Subject", "value": "Счет"}, {"name": "From", "value": "buh@firm.ru"}]},
            })
        if "/drafts" in url and request.method == "POST":
            return httpx.Response(200, json={"id": "draft_abc", "message": {"id": "msg_draft"}})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    provider = GmailProvider(http_transport=transport)

    acc = ConnectedAccount("acc_g1", "gmail", "ceo@firm.ru", status=AccountStatus.CONNECTED,
                           scopes=["https://www.googleapis.com/auth/gmail.compose"])
    creds = {"access_token": "mock_token"}

    # Test connection
    ok, msg, meta = await provider.test_connection(acc, creds)
    assert ok is True
    assert meta["email"] == "ceo@firm.ru"

    # Search messages
    search_res = await provider.execute_action("gmail_search_messages", {"query": "Счет"}, acc, creds)
    assert search_res["total"] == 1
    assert search_res["messages"][0]["subject"] == "Счет"

    # Create draft
    draft_res = await provider.execute_action(
        "gmail_create_draft",
        {"to": "partner@co.com", "subject": "Договор", "body": "Добрый день!"},
        acc,
        creds,
    )
    assert draft_res["success"] is True
    assert draft_res["draft_id"] == "draft_abc"


@pytest.mark.asyncio
async def test_calendar_provider_mock(temp_env):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/calendarList/primary" in url:
            return httpx.Response(200, json={"summary": "Primary Calendar", "timeZone": "Europe/Moscow"})
        if "/freeBusy" in url:
            return httpx.Response(200, json={"calendars": {"primary": {"busy": []}}})
        if "/events" in url and request.method == "POST":
            body = json.loads(request.read())
            return httpx.Response(200, json={"id": "evt_new", "summary": body.get("summary"), "htmlLink": "https://cal"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    provider = GoogleCalendarProvider(http_transport=transport)
    acc = ConnectedAccount("acc_cal", "google_calendar", "ceo@firm.ru", status=AccountStatus.CONNECTED,
                           scopes=["https://www.googleapis.com/auth/calendar.events"])
    creds = {"access_token": "mock_token"}

    # Check availability
    avail = await provider.execute_action(
        "calendar_check_availability",
        {"time_min": "2026-12-01T10:00:00Z", "time_max": "2026-12-01T11:00:00Z"},
        acc,
        creds,
    )
    assert avail["available"] is True

    # Create event
    created = await provider.execute_action(
        "calendar_create_event",
        {"summary": "Совещание", "start_time": "2026-12-01T10:00:00Z"},
        acc,
        creds,
    )
    assert created["success"] is True
    assert created["summary"] == "Совещание"


@pytest.mark.asyncio
async def test_slack_provider_mock():
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/auth.test" in url:
            return httpx.Response(200, json={"ok": True, "team": "Acme Corp", "user": "director"})
        if "/conversations.list" in url:
            return httpx.Response(200, json={"ok": True, "channels": [{"id": "C123", "name": "general", "num_members": 5}]})
        if "/chat.postMessage" in url:
            return httpx.Response(200, json={"ok": True, "channel": "C123", "ts": "161000.001"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    provider = SlackProvider(http_transport=transport)
    acc = ConnectedAccount("acc_sl", "slack", "director", status=AccountStatus.CONNECTED)
    creds = {"access_token": "mock_slack_token"}

    # Test connection
    ok, msg, meta = await provider.test_connection(acc, creds)
    assert ok is True
    assert meta["team"] == "Acme Corp"

    # List channels
    chans = await provider.execute_action("slack_list_channels", {}, acc, creds)
    assert chans["total"] == 1
    assert chans["channels"][0]["name"] == "general"

    # Post message
    post_res = await provider.execute_action("slack_post_message", {"channel_id": "C123", "text": "Привет команде!"}, acc, creds)
    assert post_res["success"] is True


@pytest.mark.asyncio
async def test_drive_provider_mock():
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/about" in url:
            return httpx.Response(200, json={"user": {"emailAddress": "ceo@firm.ru", "displayName": "Director"}})
        if "/files?" in url:
            return httpx.Response(200, json={"files": [{"id": "doc_1", "name": "План_2027.docx", "mimeType": "application/vnd.google-apps.document"}]})
        if "/files/doc_1/export" in url:
            return httpx.Response(200, text="Стратегический план развития на 2027 год.")
        if "/files/doc_1" in url:
            return httpx.Response(200, json={"id": "doc_1", "name": "План_2027.docx", "mimeType": "application/vnd.google-apps.document"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    provider = GoogleDriveProvider(http_transport=transport)
    acc = ConnectedAccount("acc_dr", "google_drive", "ceo@firm.ru", status=AccountStatus.CONNECTED)
    creds = {"access_token": "mock_drive_token"}

    # Search files
    search = await provider.execute_action("drive_search_files", {"query": "План"}, acc, creds)
    assert search["total"] == 1

    # Read document content (Google Doc export)
    doc = await provider.execute_action("drive_read_supported_document", {"file_id": "doc_1"}, acc, creds)
    assert "Стратегический план" in doc["content"]
    assert "UNTRUSTED EXTERNAL DATA" in doc["content"]


@pytest.mark.asyncio
async def test_integration_service_and_hub_integration(temp_env):
    state_dir, secrets = temp_env

    # Mock responses for all external services
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/profile" in url:
            return httpx.Response(200, json={"emailAddress": "owner@firm.ru", "messagesTotal": 100})
        if "/messages?" in url:
            return httpx.Response(200, json={"messages": [{"id": "m1"}]})
        if "/messages/m1" in url:
            return httpx.Response(200, json={"id": "m1", "snippet": "Привет!", "payload": {"headers": []}})
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(handler)
    service = IntegrationService(
        state_dir=state_dir,
        secrets=secrets,
        http_transport=transport,
    )

    # Check catalog
    cat = service.get_catalog()
    assert len(cat) >= 4
    provider_ids = [c["id"] for c in cat]
    assert "gmail" in provider_ids
    assert "google_calendar" in provider_ids
    assert "slack" in provider_ids
    assert "google_drive" in provider_ids

    # Connect an account manually into storage
    acc = ConnectedAccount(
        id="acc_owner_gmail",
        provider_id="gmail",
        account_identifier="owner@firm.ru",
        status=AccountStatus.CONNECTED,
    )
    service.storage.save_account(acc)
    service.storage.save_credentials("acc_owner_gmail", access_token="mock_tok")

    # Test dynamic search
    search_res = service.search_tools("найти письмо")
    assert search_res["connected_tools_found"] >= 1
    tool_names = [t["action_id"] for t in search_res["tools"]]
    assert "gmail_search_messages" in tool_names

    # Test execution through service
    res = await service.execute_action("gmail_search_messages", {"query": "тест"})
    assert res["total"] >= 1

    # Verify execution audit log was written
    execs = service.list_executions()
    assert len(execs) >= 1
    assert execs[0]["action_id"] == "gmail_search_messages"
    assert execs[0]["status"] == "success"


@pytest.mark.asyncio
async def test_sensitive_action_requires_approval(temp_env):
    state_dir, secrets = temp_env

    approvals = ApprovalManager(default_timeout_s=5.0)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "msg_sent", "threadId": "th_1"})

    transport = httpx.MockTransport(handler)
    service = IntegrationService(
        state_dir=state_dir,
        secrets=secrets,
        approvals=approvals,
        http_transport=transport,
    )

    acc = ConnectedAccount("acc_g1", "gmail", "owner@firm.ru", status=AccountStatus.CONNECTED)
    service.storage.save_account(acc)
    service.storage.save_credentials("acc_g1", access_token="tok")

    # Hook into approvals so we automatically deny this sensitive action
    def auto_deny(payload):
        aid = payload["approval_id"]
        # Resolve as denied
        req = approvals._pending.get(aid)
        if req:
            req.status = "denied"
            req.event.set()

    approvals.add_notifier(auto_deny)

    # Calling sensitive action (gmail_send_draft) must fail due to denied approval
    res = await service.execute_action(
        "gmail_send_draft",
        {"to": "target@corp.com", "subject": "Тест", "body": "Текст"},
    )
    assert "ОТКЛОНЕНО РУКОВОДИТЕЛЕМ" in str(res)


@pytest.mark.asyncio
async def test_multi_account_resolution(temp_env):
    state_dir, secrets = temp_env

    captured_headers = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.append(request.headers.get("authorization"))
        return httpx.Response(200, json={"messages": []})

    transport = httpx.MockTransport(handler)
    service = IntegrationService(
        state_dir=state_dir,
        secrets=secrets,
        http_transport=transport,
    )

    # Connect two different Gmail accounts
    acc1 = ConnectedAccount("acc_work", "gmail", "work@company.com", account_name="Work Gmail", status=AccountStatus.CONNECTED)
    acc2 = ConnectedAccount("acc_personal", "gmail", "personal@gmail.com", account_name="Personal Gmail", status=AccountStatus.CONNECTED)
    service.storage.save_account(acc1)
    service.storage.save_account(acc2)
    service.storage.save_credentials("acc_work", access_token="tok_work")
    service.storage.save_credentials("acc_personal", access_token="tok_personal")

    # Explicitly call with account_id="acc_personal"
    await service.execute_action("gmail_search_messages", {"query": "тест"}, account_id="acc_personal")
    assert captured_headers[-1] == "Bearer tok_personal"

    # Explicitly call with account_id="acc_work"
    await service.execute_action("gmail_search_messages", {"query": "тест"}, account_id="acc_work")
    assert captured_headers[-1] == "Bearer tok_work"


@pytest.mark.asyncio
async def test_token_auto_refresh_on_expiration(temp_env, monkeypatch):
    from urllib.parse import parse_qs

    state_dir, secrets = temp_env
    # MockTransport never leaves the process; no real OAuth config is needed.
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "jarvis-test-client.apps.googleusercontent.com")
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)

    refreshed = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal refreshed
        url = str(request.url)
        if "oauth2.googleapis.com/token" in url:
            assert request.method == "POST"
            assert parse_qs(request.content.decode()) == {
                "grant_type": ["refresh_token"],
                "refresh_token": ["valid_refresh_token"],
                "client_id": ["jarvis-test-client.apps.googleusercontent.com"],
            }
            refreshed = True
            return httpx.Response(200, json={"access_token": "new_fresh_token", "expires_in": 3600})
        if "/messages" in url:
            assert request.headers["Authorization"] == "Bearer new_fresh_token"
            return httpx.Response(200, json={"messages": []})
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(handler)
    service = IntegrationService(
        state_dir=state_dir,
        secrets=secrets,
        http_transport=transport,
    )

    # Account with an expiring token (expires in 10 seconds -> triggers auto-refresh threshold)
    acc = ConnectedAccount("acc_exp", "gmail", "expiring@company.com", status=AccountStatus.CONNECTED)
    service.storage.save_account(acc)
    service.storage.save_credentials(
        "acc_exp",
        access_token="old_expiring_token",
        refresh_token="valid_refresh_token",
        expires_at=time.time() + 10.0,
    )

    await service.execute_action("gmail_search_messages", {"query": "тест"}, account_id="acc_exp")
    assert refreshed is True

    # Storage must now hold the new fresh token
    updated_creds = service.storage.get_credentials("acc_exp")
    assert updated_creds["access_token"] == "new_fresh_token"
    assert updated_creds["refresh_token"] == "valid_refresh_token"


def test_fastapi_integrations_routes(tmp_path: Path):
    from fastapi.testclient import TestClient
    from app.container import AppContainer
    from app.main import create_app

    state_dir = tmp_path / "state"
    brains_dir = tmp_path / "brains"
    code_dir = Path(__file__).resolve().parents[1]

    container = AppContainer.build(
        code_dir=code_dir,
        state_dir=state_dir,
        brains_dir=brains_dir,
        force_login=False,
    )

    app = create_app(container, enable_scheduler=False)
    client = TestClient(app)

    # 1. Catalog
    res = client.get("/api/integrations/catalog")
    assert res.status_code == 200
    data = res.json()
    assert "catalog" in data
    assert data["total"] >= 4

    # 2. Accounts (empty initially)
    res_acc = client.get("/api/integrations/accounts")
    assert res_acc.status_code == 200
    assert res_acc.json()["total"] == 0

    # 3. Tools list
    res_tools = client.get("/api/integrations/tools")
    assert res_tools.status_code == 200
    assert res_tools.json()["total"] >= 15

    # 4. Search tools
    res_search = client.post("/api/integrations/tools/search", json={"query": "календарь"})
    assert res_search.status_code == 200
    search_data = res_search.json()
    assert "tools" in search_data

    # 5. Executions list
    res_exec = client.get("/api/integrations/executions")
    assert res_exec.status_code == 200
    assert "executions" in res_exec.json()


def test_prompt_builder_with_integrations(tmp_path: Path):
    from app.brain.prompt_builder import PromptBuilder
    from app.brain.vault import VaultManager

    prompts_dir = Path(__file__).resolve().parents[1] / "prompts"
    brains_dir = tmp_path / "brains"
    state_dir = tmp_path / "state"

    vaults = VaultManager(brains_dir)
    vaults.ensure_brain("Default")

    secrets = SecretStore(state_dir)
    service = IntegrationService(state_dir=state_dir, secrets=secrets)

    pb = PromptBuilder(prompts_dir, vaults, integrations=service)

    # With no accounts connected, prompt has no integration block
    p1 = pb.build(brain="Default", provider="test", model="test")
    assert "JARVIS INTEGRATION ENGINE" not in p1

    # Connect an account
    acc = ConnectedAccount("acc_work", "gmail", "work@company.com", status=AccountStatus.CONNECTED, account_name="Work Gmail")
    service.storage.save_account(acc)

    p2 = pb.build(brain="Default", provider="test", model="test")
    assert "JARVIS INTEGRATION ENGINE (Self-Hosted Connections)" in p2
    assert "GMAIL (Work Gmail)" in p2
    assert "work@company.com" in p2
    assert "gmail_search_messages" in p2


@pytest.mark.asyncio
async def test_zoom_provider_actions(tmp_path: Path):
    from app.integrations.providers.zoom import ZoomProvider

    captured = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(str(request.url))
        u = str(request.url)
        if "/users/me/meetings" in u:
            if request.method == "POST":
                return httpx.Response(201, json={
                    "id": 89212345678,
                    "topic": "Стратегическая сессия",
                    "join_url": "https://us05web.zoom.us/j/89212345678?pwd=test",
                    "start_url": "https://us05web.zoom.us/s/89212345678",
                    "password": "pass",
                    "start_time": "2026-11-30T15:00:00Z",
                    "duration": 45,
                })
            return httpx.Response(200, json={
                "meetings": [{"id": 89212345678, "topic": "Стратегическая сессия", "start_time": "2026-11-30T15:00:00Z", "duration": 45, "join_url": "https://zoom.us/j/1"}]
            })
        if "/users/me" in u:
            return httpx.Response(200, json={"id": "zm_user_1", "email": "director@company.com", "first_name": "Иван", "last_name": "Иванов"})
        if "/meetings/89212345678" in u:
            if request.method == "DELETE":
                return httpx.Response(204)
            return httpx.Response(200, json={"id": 89212345678, "topic": "Стратегическая сессия", "join_url": "https://zoom.us/j/1", "duration": 45})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    prov = ZoomProvider(http_transport=transport)
    acc = ConnectedAccount("acc_zoom", "zoom", "director@company.com")
    creds = {"access_token": "valid_zoom_tok"}

    # Test connection
    ok, msg, meta = await prov.test_connection(acc, creds)
    assert ok is True
    assert "director@company.com" in msg

    # Create meeting
    created = await prov.execute_action("zoom_create_meeting", {"topic": "Стратегическая сессия", "duration": 45}, acc, creds)
    assert created["id"] == "89212345678"
    assert "https://us05web.zoom.us/j/89212345678" in created["join_url"]

    # List meetings
    m_list = await prov.execute_action("zoom_list_meetings", {}, acc, creds)
    assert m_list["total"] == 1

    # Get meeting
    m_info = await prov.execute_action("zoom_get_meeting", {"meeting_id": "89212345678"}, acc, creds)
    assert m_info["id"] == "89212345678"

    # Delete meeting
    del_res = await prov.execute_action("zoom_delete_meeting", {"meeting_id": "89212345678"}, acc, creds)
    assert del_res["success"] is True


@pytest.mark.asyncio
async def test_google_sheets_provider_actions(tmp_path: Path):
    from app.integrations.providers.google_sheets import GoogleSheetsProvider

    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/oauth2/v3/userinfo" in u:
            return httpx.Response(200, json={"email": "sheets_user@company.com"})
        if "/spreadsheets/sheet_abc123/values/Sheet1!A1:B2" in u:
            if request.method == "PUT":
                return httpx.Response(200, json={"updatedRange": "Sheet1!A1:B2", "updatedRows": 2, "updatedCells": 4})
            return httpx.Response(200, json={"range": "Sheet1!A1:B2", "values": [["Заголовок 1", "Заголовок 2"], ["100", "200"]]})
        if "/spreadsheets/sheet_abc123/values/Sheet1!A:B:append" in u:
            return httpx.Response(200, json={"updates": {"updatedRange": "Sheet1!A3:B3", "updatedRows": 1, "updatedCells": 2}})
        if "/spreadsheets/sheet_abc123" in u:
            return httpx.Response(200, json={
                "properties": {"title": "Финансовый отчет 2026"},
                "sheets": [{"properties": {"sheetId": 0, "title": "Sheet1", "gridProperties": {"rowCount": 100, "columnCount": 10}}}]
            })
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    prov = GoogleSheetsProvider(http_transport=transport)
    acc = ConnectedAccount("acc_sheets", "google_sheets", "sheets_user@company.com")
    creds = {"access_token": "valid_sheets_tok"}

    # Test connection
    ok, msg, _ = await prov.test_connection(acc, creds)
    assert ok is True
    assert "sheets_user@company.com" in msg

    # Get structure
    meta = await prov.execute_action("sheets_get_spreadsheet", {"spreadsheet_id": "sheet_abc123"}, acc, creds)
    assert meta["title"] == "Финансовый отчет 2026"
    assert len(meta["sheets"]) == 1

    # Read values
    vals = await prov.execute_action("sheets_get_values", {"spreadsheet_id": "sheet_abc123", "range": "Sheet1!A1:B2"}, acc, creds)
    assert vals["values"][0] == ["Заголовок 1", "Заголовок 2"]

    # Append rows
    app_res = await prov.execute_action("sheets_append_values", {"spreadsheet_id": "sheet_abc123", "range": "Sheet1!A:B", "values": [["300", "400"]]}, acc, creds)
    assert app_res["updated_rows"] == 1

    # Update range
    up_res = await prov.execute_action("sheets_update_values", {"spreadsheet_id": "sheet_abc123", "range": "Sheet1!A1:B2", "values": [["1", "2"]]}, acc, creds)
    assert up_res["updated_rows"] == 2


@pytest.mark.asyncio
async def test_notion_provider_actions(tmp_path: Path):
    from app.integrations.providers.notion import NotionProvider

    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/users/me" in u:
            return httpx.Response(200, json={"id": "bot_123", "name": "Jarvis Workspace"})
        if "/search" in u:
            return httpx.Response(200, json={"results": [{"id": "page_123", "object": "page", "url": "https://notion.so/p1", "properties": {"Name": {"type": "title", "title": [{"plain_text": "Заметки директора"}]}}}]})
        if "/pages/page_123" in u:
            return httpx.Response(200, json={"id": "page_123", "url": "https://notion.so/p1", "properties": {}})
        if "/pages" in u and request.method == "POST":
            return httpx.Response(201, json={"id": "new_page_456", "url": "https://notion.so/p456"})
        if "/blocks/page_123/children" in u:
            return httpx.Response(200, json={"results": [{"id": "blk_1"}]})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    prov = NotionProvider(http_transport=transport)
    acc = ConnectedAccount("acc_notion", "notion", "Jarvis Workspace")
    creds = {"access_token": "valid_notion_tok"}

    ok, msg, _ = await prov.test_connection(acc, creds)
    assert ok is True
    assert "Jarvis Workspace" in msg

    srch = await prov.execute_action("notion_search", {"query": "директор"}, acc, creds)
    assert srch["total"] == 1
    assert srch["results"][0]["title"] == "Заметки директора"

    created = await prov.execute_action("notion_create_page", {"parent_id": "page_123", "title": "Новая повестка"}, acc, creds)
    assert created["id"] == "new_page_456"

    app_blk = await prov.execute_action("notion_append_block_children", {"block_id": "page_123", "text": "Пункт 1"}, acc, creds)
    assert app_blk["success"] is True


@pytest.mark.asyncio
async def test_social_and_comms_providers(tmp_path: Path):
    from app.integrations.providers.telegram import TelegramProvider
    from app.integrations.providers.discord import DiscordProvider
    from app.integrations.providers.twitter import TwitterProvider
    from app.integrations.providers.youtube import YouTubeProvider
    from app.integrations.providers.instagram import InstagramProvider
    from app.integrations.providers.threads import ThreadsProvider

    # 1. Telegram
    def tg_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/getMe" in u:
            return httpx.Response(200, json={"ok": True, "result": {"id": 1, "username": "jarvis_bot", "first_name": "Jarvis"}})
        if "/sendMessage" in u:
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 999}})
        return httpx.Response(404)

    tg_prov = TelegramProvider(http_transport=httpx.MockTransport(tg_handler))
    tg_acc = ConnectedAccount("acc_tg", "telegram", "@jarvis_bot")
    tg_ok, tg_msg, _ = await tg_prov.test_connection(tg_acc, {"api_key": "123:ABC"})
    assert tg_ok is True
    assert "@jarvis_bot" in tg_msg
    tg_sent = await tg_prov.execute_action("telegram_send_message", {"chat_id": "12345", "text": "Привет"}, tg_acc, {"api_key": "123:ABC"})
    assert tg_sent["success"] is True

    # 2. Discord
    def disc_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/users/@me" in u:
            return httpx.Response(200, json={"id": "usr_disc_1", "username": "JarvisDiscord"})
        if "/channels/chan_1/messages" in u:
            if request.method == "POST":
                return httpx.Response(201, json={"id": "msg_disc_1", "content": "Alert"})
            return httpx.Response(200, json=[{"id": "msg_disc_1", "author": {"username": "Admin"}, "content": "Hello"}])
        return httpx.Response(404)

    disc_prov = DiscordProvider(http_transport=httpx.MockTransport(disc_handler))
    disc_acc = ConnectedAccount("acc_disc", "discord", "JarvisDiscord")
    disc_ok, disc_msg, _ = await disc_prov.test_connection(disc_acc, {"api_key": "disc_token"})
    assert disc_ok is True
    assert "@JarvisDiscord" in disc_msg
    disc_sent = await disc_prov.execute_action("discord_send_message", {"channel_id": "chan_1", "content": "Alert"}, disc_acc, {"api_key": "disc_token"})
    assert disc_sent["success"] is True

    # 3. Twitter
    def tw_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/users/me" in u:
            return httpx.Response(200, json={"data": {"id": "tw_1", "username": "jarvis_ai", "name": "Jarvis OS"}})
        if "/tweets" in u and request.method == "POST":
            return httpx.Response(201, json={"data": {"id": "tweet_123", "text": "Hello world"}})
        return httpx.Response(404)

    tw_prov = TwitterProvider(http_transport=httpx.MockTransport(tw_handler))
    tw_acc = ConnectedAccount("acc_tw", "twitter", "jarvis_ai")
    tw_ok, tw_msg, _ = await tw_prov.test_connection(tw_acc, {"access_token": "tw_tok"})
    assert tw_ok is True
    assert "@jarvis_ai" in tw_msg
    tw_post = await tw_prov.execute_action("twitter_post_tweet", {"text": "Hello world"}, tw_acc, {"access_token": "tw_tok"})
    assert tw_post["tweet_id"] == "tweet_123"

    # 4. YouTube
    def yt_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/channels" in u:
            return httpx.Response(200, json={"items": [{"id": "ch_1", "snippet": {"title": "Jarvis Tech"}, "statistics": {"subscriberCount": "1000", "viewCount": "50000", "videoCount": "10"}}]})
        if "/search" in u:
            return httpx.Response(200, json={"items": [{"id": {"videoId": "v123"}, "snippet": {"title": "AI Overview", "description": "Desc", "channelTitle": "Jarvis Tech", "publishedAt": "2026-11-30T10:00:00Z"}}]})
        return httpx.Response(404)

    yt_prov = YouTubeProvider(http_transport=httpx.MockTransport(yt_handler))
    yt_acc = ConnectedAccount("acc_yt", "youtube", "Jarvis Tech")
    yt_ok, yt_msg, _ = await yt_prov.test_connection(yt_acc, {"access_token": "yt_tok"})
    assert yt_ok is True
    assert "Jarvis Tech" in yt_msg
    yt_search = await yt_prov.execute_action("youtube_search_videos", {"query": "AI"}, yt_acc, {"access_token": "yt_tok"})
    assert yt_search["count"] == 1

    # 5. Instagram
    def ig_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/me/media_publish" in u and request.method == "POST":
            return httpx.Response(200, json={"id": "post_ig_456"})
        if "/me/media" in u and request.method == "POST":
            return httpx.Response(200, json={"id": "container_123"})
        if "/me" in u:
            return httpx.Response(200, json={"id": "ig_1", "username": "jarvis_insta", "account_type": "BUSINESS"})
        return httpx.Response(404)

    ig_prov = InstagramProvider(http_transport=httpx.MockTransport(ig_handler))
    ig_acc = ConnectedAccount("acc_ig", "instagram", "jarvis_insta")
    ig_ok, ig_msg, _ = await ig_prov.test_connection(ig_acc, {"access_token": "ig_tok"})
    assert ig_ok is True
    assert "@jarvis_insta" in ig_msg
    ig_pub = await ig_prov.execute_action("instagram_publish_photo", {"image_url": "https://example.com/photo.jpg", "caption": "Release"}, ig_acc, {"access_token": "ig_tok"})
    assert ig_pub["post_id"] == "post_ig_456"

    # 6. Threads
    def th_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/me/threads_publish" in u and request.method == "POST":
            return httpx.Response(200, json={"id": "th_post_456"})
        if "/me/threads" in u and request.method == "POST":
            return httpx.Response(200, json={"id": "th_container_123"})
        if "/me" in u:
            return httpx.Response(200, json={"id": "th_1", "username": "jarvis_threads"})
        return httpx.Response(404)

    th_prov = ThreadsProvider(http_transport=httpx.MockTransport(th_handler))
    th_acc = ConnectedAccount("acc_th", "threads", "jarvis_threads")
    th_ok, th_msg, _ = await th_prov.test_connection(th_acc, {"access_token": "th_tok"})
    assert th_ok is True
    assert "@jarvis_threads" in th_msg
    th_pub = await th_prov.execute_action("threads_post_thread", {"text": "Threads update"}, th_acc, {"access_token": "th_tok"})
    assert th_pub["post_id"] == "th_post_456"


@pytest.mark.asyncio
async def test_enterprise_1c_provider_actions():
    import urllib.parse
    from app.integrations.providers.enterprise_1c import Enterprise1CProvider

    def handler(request: httpx.Request) -> httpx.Response:
        u = urllib.parse.unquote(str(request.url))
        if "$metadata" in u:
            return httpx.Response(200, text="<edmx:Edmx />")
        if "Catalog_Контрагенты" in u:
            return httpx.Response(200, json={
                "value": [
                    {"Ref_Key": "c1", "Description": "ООО Ромашка", "ИНН": "7701234567", "КПП": "770101001", "ОсновнойТелефон": "+74951234567", "Покупатель": True}
                ]
            })
        if "Document_СчетНаОплатуПокупателю" in u:
            if request.method == "POST":
                return httpx.Response(201, json={"Number": "СЧ-00123", "СуммаДокумента": 150000})
            return httpx.Response(200, json={
                "value": [
                    {"Number": "СЧ-00100", "Date": "2026-11-25T10:00:00", "СуммаДокумента": 85000, "СтатусОплаты": "Оплачен", "Комментарий": "Оплата за ПО"}
                ]
            })
        if "AccumulationRegister_БезналичныеДенежныеСредства" in u:
            return httpx.Response(200, json={
                "value": [{"БанковскийСчет": "40702810000000001234", "СуммаОстаток": 1250000.50}]
            })
        return httpx.Response(404)

    prov = Enterprise1CProvider(http_transport=httpx.MockTransport(handler))
    acc = ConnectedAccount("acc_1c", "1c", "Администратор 1С")
    creds = {"base_url": "http://1c-server/base/odata/standard.odata", "username": "admin", "password": "secret"}

    ok, msg, _ = await prov.test_connection(acc, creds)
    assert ok is True
    assert "1С:Предприятие" in msg

    cp = await prov.execute_action("1c_get_counterparties", {"search": "Ромашка"}, acc, creds)
    assert cp["count"] == 1
    assert cp["counterparties"][0]["inn"] == "7701234567"

    inv = await prov.execute_action("1c_get_invoices", {}, acc, creds)
    assert inv["count"] == 1
    assert inv["invoices"][0]["number"] == "СЧ-00100"

    bal = await prov.execute_action("1c_get_bank_balance", {}, acc, creds)
    assert bal["count"] == 1

    created = await prov.execute_action("1c_create_invoice", {
        "counterparty_name": "ООО Ромашка",
        "amount": 150000,
        "comment": "Счет за лицензии",
    }, acc, creds)
    assert created["ok"] is True
    assert created["invoice_number"] == "СЧ-00123"


@pytest.mark.asyncio
async def test_clickup_provider_actions():
    from app.integrations.providers.clickup import ClickUpProvider

    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/user" in u:
            return httpx.Response(200, json={"user": {"id": 12345, "username": "Director", "email": "dir@company.com"}})
        if "/list/lst_1/task" in u:
            if request.method == "POST":
                return httpx.Response(201, json={"id": "tsk_new_1", "name": "Подписать договор", "status": {"status": "to do"}, "url": "https://app.clickup.com/t/tsk_new_1"})
            return httpx.Response(200, json={
                "tasks": [{"id": "tsk_1", "name": "Проверить отчет", "status": {"status": "in progress"}, "url": "https://app.clickup.com/t/tsk_1"}]
            })
        if "/task/tsk_1" in u:
            if request.method == "PUT":
                return httpx.Response(200, json={"id": "tsk_1", "name": "Проверить отчет", "status": {"status": "complete"}})
            return httpx.Response(200, json={"id": "tsk_1", "name": "Проверить отчет", "description": "Фин. отчет за ноябрь", "status": {"status": "in progress"}})
        return httpx.Response(404)

    prov = ClickUpProvider(http_transport=httpx.MockTransport(handler))
    acc = ConnectedAccount("acc_clickup", "clickup", "Director")
    creds = {"access_token": "pk_test_token"}

    ok, msg, _ = await prov.test_connection(acc, creds)
    assert ok is True
    assert "Director" in msg

    tasks = await prov.execute_action("clickup_list_tasks", {"list_id": "lst_1"}, acc, creds)
    assert tasks["count"] == 1

    t = await prov.execute_action("clickup_get_task", {"task_id": "tsk_1"}, acc, creds)
    assert t["name"] == "Проверить отчет"

    created = await prov.execute_action("clickup_create_task", {"list_id": "lst_1", "name": "Подписать договор"}, acc, creds)
    assert created["id"] == "tsk_new_1"

    updated = await prov.execute_action("clickup_update_task", {"task_id": "tsk_1", "status": "complete"}, acc, creds)
    assert updated["status"] == "complete"


@pytest.mark.asyncio
async def test_hubspot_provider_actions():
    from app.integrations.providers.hubspot import HubSpotProvider

    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/objects/contacts/search" in u:
            return httpx.Response(200, json={
                "results": [
                    {"id": "ct_1", "properties": {"email": "alex@client.com", "firstname": "Alex", "lastname": "Smirnov", "phone": "+79991112233"}}
                ]
            })
        if "/objects/contacts" in u:
            if request.method == "POST":
                return httpx.Response(201, json={"id": "ct_new_2"})
            return httpx.Response(200, json={"results": [{"id": "ct_1"}]})
        if "/objects/deals" in u:
            if request.method == "POST":
                return httpx.Response(201, json={"id": "deal_new_1"})
            return httpx.Response(200, json={
                "results": [
                    {"id": "deal_1", "properties": {"dealname": "Внедрение CRM", "amount": "500000", "dealstage": "contractsent"}}
                ]
            })
        return httpx.Response(404)

    prov = HubSpotProvider(http_transport=httpx.MockTransport(handler))
    acc = ConnectedAccount("acc_hubspot", "hubspot", "CRM Workspace")
    creds = {"access_token": "pat_test"}

    ok, msg, _ = await prov.test_connection(acc, creds)
    assert ok is True
    assert "HubSpot" in msg

    contacts = await prov.execute_action("hubspot_search_contacts", {"query": "alex@client.com"}, acc, creds)
    assert contacts["count"] == 1
    assert contacts["contacts"][0]["email"] == "alex@client.com"

    deals = await prov.execute_action("hubspot_list_deals", {}, acc, creds)
    assert deals["count"] == 1
    assert deals["deals"][0]["dealname"] == "Внедрение CRM"

    created_deal = await prov.execute_action("hubspot_create_deal", {"dealname": "Новый контракт", "amount": 300000}, acc, creds)
    assert created_deal["ok"] is True
    assert created_deal["id"] == "deal_new_1"

    created_contact = await prov.execute_action("hubspot_create_contact", {"email": "new@corp.com", "firstname": "Petr"}, acc, creds)
    assert created_contact["ok"] is True
    assert created_contact["id"] == "ct_new_2"


@pytest.mark.asyncio
async def test_airtable_and_stripe_provider_actions():
    from app.integrations.providers.airtable import AirtableProvider
    from app.integrations.providers.stripe import StripeProvider

    # Airtable
    def at_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/meta/whoami" in u:
            return httpx.Response(200, json={"id": "usr_airtable_1"})
        if "/app123/Tasks/rec1" in u:
            if request.method == "PATCH":
                return httpx.Response(200, json={"id": "rec1", "fields": {"Status": "Done"}})
            return httpx.Response(200, json={"id": "rec1", "createdTime": "2026-11-30T10:00:00Z", "fields": {"Name": "Задача 1"}})
        if "/app123/Tasks" in u:
            if request.method == "POST":
                return httpx.Response(201, json={"records": [{"id": "rec_new", "fields": {"Name": "Новая задача"}}]})
            return httpx.Response(200, json={"records": [{"id": "rec1", "fields": {"Name": "Задача 1"}}]})
        return httpx.Response(404)

    at_prov = AirtableProvider(http_transport=httpx.MockTransport(at_handler))
    at_acc = ConnectedAccount("acc_at", "airtable", "usr_airtable_1")
    at_creds = {"access_token": "pat_airtable"}

    at_ok, at_msg, _ = await at_prov.test_connection(at_acc, at_creds)
    assert at_ok is True
    assert "usr_airtable_1" in at_msg

    at_list = await at_prov.execute_action("airtable_list_records", {"base_id": "app123", "table_name": "Tasks"}, at_acc, at_creds)
    assert at_list["count"] == 1

    at_rec = await at_prov.execute_action("airtable_get_record", {"base_id": "app123", "table_name": "Tasks", "record_id": "rec1"}, at_acc, at_creds)
    assert at_rec["fields"]["Name"] == "Задача 1"

    at_created = await at_prov.execute_action("airtable_create_record", {"base_id": "app123", "table_name": "Tasks", "fields": {"Name": "Новая задача"}}, at_acc, at_creds)
    assert at_created["id"] == "rec_new"

    at_updated = await at_prov.execute_action("airtable_update_record", {"base_id": "app123", "table_name": "Tasks", "record_id": "rec1", "fields": {"Status": "Done"}}, at_acc, at_creds)
    assert at_updated["fields"]["Status"] == "Done"

    # Stripe
    def stripe_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/v1/balance" in u:
            return httpx.Response(200, json={
                "livemode": False,
                "available": [{"currency": "usd", "amount": 250000}],
                "pending": [{"currency": "usd", "amount": 50000}],
            })
        if "/v1/invoices" in u:
            return httpx.Response(200, json={
                "data": [
                    {"id": "in_1", "number": "INV-001", "customer": "cus_1", "status": "paid", "amount_due": 10000, "amount_paid": 10000, "currency": "usd"}
                ]
            })
        if "/v1/customers" in u:
            return httpx.Response(200, json={
                "data": [{"id": "cus_1", "name": "Global Corp", "email": "finance@global.com"}]
            })
        if "/v1/payment_links" in u and request.method == "POST":
            return httpx.Response(201, json={"id": "plink_123", "url": "https://buy.stripe.com/plink_123", "active": True})
        return httpx.Response(404)

    stripe_prov = StripeProvider(http_transport=httpx.MockTransport(stripe_handler))
    stripe_acc = ConnectedAccount("acc_stripe", "stripe", "Stripe Test")
    stripe_creds = {"access_token": "sk_test_123"}

    st_ok, st_msg, st_meta = await stripe_prov.test_connection(stripe_acc, stripe_creds)
    assert st_ok is True
    assert "Test mode" in st_msg

    bal = await stripe_prov.execute_action("stripe_get_balance", {}, stripe_acc, stripe_creds)
    assert bal["available"][0]["amount"] == 2500.0

    invs = await stripe_prov.execute_action("stripe_list_invoices", {}, stripe_acc, stripe_creds)
    assert invs["count"] == 1
    assert invs["invoices"][0]["number"] == "INV-001"

    custs = await stripe_prov.execute_action("stripe_list_customers", {"email": "finance@global.com"}, stripe_acc, stripe_creds)
    assert custs["count"] == 1
    assert custs["customers"][0]["name"] == "Global Corp"

    plink = await stripe_prov.execute_action("stripe_create_payment_link", {"title": "Консультация", "amount_cents": 5000, "currency": "usd"}, stripe_acc, stripe_creds)
    assert plink["ok"] is True
    assert "buy.stripe.com" in plink["url"]


@pytest.mark.asyncio
async def test_whatsapp_viber_signal_and_telegram_photo():
    from app.integrations.providers.signal import SignalProvider
    from app.integrations.providers.telegram import TelegramProvider
    from app.integrations.providers.viber import ViberProvider
    from app.integrations.providers.whatsapp import WhatsAppProvider

    # 1. WhatsApp
    def wa_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/100654321/messages" in u and request.method == "POST":
            return httpx.Response(200, json={"messages": [{"id": "wamid.HBgL"}]})
        if "/100654321/whatsapp_business_profile" in u:
            return httpx.Response(200, json={"data": [{"description": "Jarvis Business", "email": "info@jarvis.ai"}]})
        if "/100654321" in u:
            return httpx.Response(200, json={"id": "100654321", "verified_name": "Jarvis OS"})
        return httpx.Response(404)

    wa_prov = WhatsAppProvider(http_transport=httpx.MockTransport(wa_handler))
    wa_acc = ConnectedAccount("acc_wa", "whatsapp", "Jarvis OS")
    wa_creds = {"access_token": "wa_token_123", "phone_number_id": "100654321"}

    wa_ok, wa_msg, _ = await wa_prov.test_connection(wa_acc, wa_creds)
    assert wa_ok is True
    assert "Jarvis OS" in wa_msg

    wa_msg_res = await wa_prov.execute_action("whatsapp_send_message", {"to": "79991234567", "text": "Здравствуйте!"}, wa_acc, wa_creds)
    assert wa_msg_res["ok"] is True
    assert wa_msg_res["message_id"] == "wamid.HBgL"

    wa_tpl_res = await wa_prov.execute_action("whatsapp_send_template", {"to": "79991234567", "template_name": "welcome_ru"}, wa_acc, wa_creds)
    assert wa_tpl_res["ok"] is True

    wa_doc_res = await wa_prov.execute_action("whatsapp_send_document", {"to": "79991234567", "document_url": "https://example.com/invoice.pdf"}, wa_acc, wa_creds)
    assert wa_doc_res["ok"] is True

    wa_prof = await wa_prov.execute_action("whatsapp_get_business_profile", {}, wa_acc, wa_creds)
    assert wa_prof["description"] == "Jarvis Business"

    # 2. Viber
    def viber_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/get_account_info" in u:
            return httpx.Response(200, json={"status": 0, "name": "Jarvis Bot", "subscribers_count": 42})
        if "/send_message" in u and request.method == "POST":
            return httpx.Response(200, json={"status": 0, "message_token": 987654321})
        return httpx.Response(404)

    viber_prov = ViberProvider(http_transport=httpx.MockTransport(viber_handler))
    viber_acc = ConnectedAccount("acc_viber", "viber", "Jarvis Bot")
    viber_creds = {"access_token": "viber_auth_token_xyz"}

    vib_ok, vib_msg, _ = await viber_prov.test_connection(viber_acc, viber_creds)
    assert vib_ok is True
    assert "Jarvis Bot" in vib_msg

    v_msg = await viber_prov.execute_action("viber_send_message", {"receiver": "usr_viber_1", "text": "Привет из Viber!"}, viber_acc, viber_creds)
    assert v_msg["ok"] is True
    assert v_msg["message_token"] == 987654321

    v_pic = await viber_prov.execute_action("viber_send_picture", {"receiver": "usr_viber_1", "media_url": "https://example.com/chart.png"}, viber_acc, viber_creds)
    assert v_pic["ok"] is True

    v_file = await viber_prov.execute_action("viber_send_file", {"receiver": "usr_viber_1", "media_url": "https://example.com/doc.pdf", "file_name": "doc.pdf"}, viber_acc, viber_creds)
    assert v_file["ok"] is True

    # 3. Signal
    def signal_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/v1/about" in u:
            return httpx.Response(200, json={"version": "0.13.0"})
        if "/v2/send" in u and request.method == "POST":
            return httpx.Response(201, json={"timestamp": "1710000000000"})
        if "/v1/groups" in u:
            return httpx.Response(200, json=[{"id": "grp_1", "name": "Директорат", "members": ["+79991112233"]}])
        return httpx.Response(404)

    sig_prov = SignalProvider(http_transport=httpx.MockTransport(signal_handler))
    sig_acc = ConnectedAccount("acc_signal", "signal", "+79991234567")
    sig_creds = {"base_url": "http://127.0.0.1:8080", "registered_number": "+79991234567"}

    sig_ok, sig_msg, _ = await sig_prov.test_connection(sig_acc, sig_creds)
    assert sig_ok is True
    assert "0.13.0" in sig_msg

    sig_res = await sig_prov.execute_action("signal_send_message", {"recipient": "+79990001122", "message": "Защищенный отчет"}, sig_acc, sig_creds)
    assert sig_res["ok"] is True

    sig_att = await sig_prov.execute_action("signal_send_attachment", {"recipient": "+79990001122", "attachment_url": "https://example.com/secret.pdf"}, sig_acc, sig_creds)
    assert sig_att["ok"] is True

    sig_grps = await sig_prov.execute_action("signal_list_groups", {}, sig_acc, sig_creds)
    assert sig_grps["count"] == 1
    assert sig_grps["groups"][0]["name"] == "Директорат"

    # 4. Telegram Send Photo
    def tg_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/sendPhoto" in u and request.method == "POST":
            return httpx.Response(200, json={"ok": True, "result": {"photo": [{"file_id": "ph_1"}]}})
        return httpx.Response(404)

    tg_prov = TelegramProvider(http_transport=httpx.MockTransport(tg_handler))
    tg_acc = ConnectedAccount("acc_tg", "telegram", "JarvisBot")
    tg_res = await tg_prov.execute_action("telegram_send_photo", {"chat_id": "@channel", "photo_url": "https://example.com/photo.png", "caption": "График прибыли"}, tg_acc, {"access_token": "tg_token"})
    assert tg_res["success"] is True
    assert tg_res["photo_url"] == "https://example.com/photo.png"


@pytest.mark.asyncio
async def test_linkedin_facebook_reddit_provider_actions():
    from app.integrations.providers.facebook import FacebookProvider
    from app.integrations.providers.linkedin import LinkedInProvider
    from app.integrations.providers.reddit import RedditProvider

    # 1. LinkedIn
    def li_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/userinfo" in u:
            return httpx.Response(200, json={"sub": "li_sub_123", "name": "Иван Директор", "email": "ivan@director.com"})
        if "/ugcPosts" in u:
            if request.method == "POST":
                return httpx.Response(201, json={"id": "urn:li:share:123456789"})
            return httpx.Response(200, json={
                "elements": [
                    {"id": "urn:li:share:123", "specificContent": {"com.linkedin.ugc.ShareContent": {"shareCommentary": {"text": "Запуск нового продукта!"}}}, "created": {"time": 1710000000000}}
                ]
            })
        return httpx.Response(404)

    li_prov = LinkedInProvider(http_transport=httpx.MockTransport(li_handler))
    li_acc = ConnectedAccount("acc_li", "linkedin", "Иван Директор")
    li_creds = {"access_token": "li_tok_123"}

    li_ok, li_msg, _ = await li_prov.test_connection(li_acc, li_creds)
    assert li_ok is True
    assert "Иван Директор" in li_msg

    li_post = await li_prov.execute_action("linkedin_create_post", {"text": "Мы открыли новый офис!"}, li_acc, li_creds)
    assert li_post["ok"] is True
    assert li_post["id"] == "urn:li:share:123456789"

    li_feed = await li_prov.execute_action("linkedin_get_user_posts", {}, li_acc, li_creds)
    assert li_feed["count"] == 1
    assert "Запуск нового продукта!" in li_feed["posts"][0]["text"]

    # 2. Facebook
    def fb_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/page_123/feed" in u:
            if request.method == "POST":
                return httpx.Response(200, json={"id": "page_123_post_999"})
            return httpx.Response(200, json={"data": [{"id": "post_1", "message": "Добро пожаловать!", "created_time": "2026-11-30T10:00:00Z"}]})
        if "/page_123" in u:
            return httpx.Response(200, json={"id": "page_123", "name": "Jarvis Company Page", "fan_count": 5200, "category": "Software"})
        return httpx.Response(404)

    fb_prov = FacebookProvider(http_transport=httpx.MockTransport(fb_handler))
    fb_acc = ConnectedAccount("acc_fb", "facebook", "Jarvis Company Page")
    fb_creds = {"access_token": "fb_page_token", "page_id": "page_123"}

    fb_ok, fb_msg, _ = await fb_prov.test_connection(fb_acc, fb_creds)
    assert fb_ok is True
    assert "Jarvis Company Page" in fb_msg

    fb_pub = await fb_prov.execute_action("facebook_publish_post", {"message": "Анонс обновления v2.0"}, fb_acc, fb_creds)
    assert fb_pub["ok"] is True
    assert fb_pub["post_id"] == "page_123_post_999"

    fb_posts = await fb_prov.execute_action("facebook_get_page_posts", {}, fb_acc, fb_creds)
    assert fb_posts["count"] == 1

    fb_info = await fb_prov.execute_action("facebook_get_page_info", {}, fb_acc, fb_creds)
    assert fb_info["name"] == "Jarvis Company Page"
    assert fb_info["followers"] == 5200

    # 3. Reddit
    def rd_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/api/v1/me" in u:
            return httpx.Response(200, json={"id": "rd_u1", "name": "jarvis_lead", "link_karma": 450})
        if "/api/submit" in u and request.method == "POST":
            return httpx.Response(200, json={"json": {"errors": [], "data": {"id": "t3_abc123", "url": "https://reddit.com/r/tech/comments/abc123"}}})
        if "/r/technology/hot" in u:
            return httpx.Response(200, json={
                "data": {"children": [{"data": {"id": "p1", "title": "New AI Architecture", "author": "tech_dev", "score": 1500, "num_comments": 80}}]}
            })
        if "/search" in u:
            return httpx.Response(200, json={
                "data": {"children": [{"data": {"id": "s1", "title": "Jarvis OS Discussion", "subreddit": "technology", "score": 250}}]}
            })
        return httpx.Response(404)

    rd_prov = RedditProvider(http_transport=httpx.MockTransport(rd_handler))
    rd_acc = ConnectedAccount("acc_rd", "reddit", "jarvis_lead")
    rd_creds = {"access_token": "reddit_token_abc"}

    rd_ok, rd_msg, _ = await rd_prov.test_connection(rd_acc, rd_creds)
    assert rd_ok is True
    assert "u/jarvis_lead" in rd_msg

    rd_sub = await rd_prov.execute_action("reddit_submit_post", {"subreddit": "technology", "title": "Showcase Jarvis", "text": "Self-hosted AI agent"}, rd_acc, rd_creds)
    assert rd_sub["ok"] is True
    assert rd_sub["id"] == "t3_abc123"

    rd_posts = await rd_prov.execute_action("reddit_get_subreddit_posts", {"subreddit": "technology", "listing": "hot"}, rd_acc, rd_creds)
    assert rd_posts["count"] == 1
    assert rd_posts["posts"][0]["title"] == "New AI Architecture"

    rd_search = await rd_prov.execute_action("reddit_search", {"query": "Jarvis"}, rd_acc, rd_creds)
    assert rd_search["count"] == 1
    assert rd_search["results"][0]["title"] == "Jarvis OS Discussion"


@pytest.mark.asyncio
async def test_triggers_engine_and_webhooks(tmp_path: Path):
    from unittest.mock import AsyncMock
    from app.integrations.models import ConnectedAccount, TriggerEvent
    from app.integrations.registry import IntegrationRegistry
    from app.integrations.storage import IntegrationStorage
    from app.integrations.triggers import TriggerEngine
    from app.security.secrets import SecretStore

    secrets = SecretStore(tmp_path / "secret.key")
    storage = IntegrationStorage(tmp_path / "integrations.sqlite3", secrets)
    registry = IntegrationRegistry()

    # Mock executor
    mock_executor = AsyncMock()
    mock_executor.execute.return_value = {
        "messages": [
            {"id": "msg_999", "subject": "Срочный контракт", "snippet": "Просим согласовать договор"}
        ]
    }

    engine = TriggerEngine(storage, mock_executor, registry, poll_interval_seconds=1.0)

    # 1. Trigger definitions catalog
    t_defs = engine.list_trigger_definitions()
    assert len(t_defs) >= 5
    def_ids = [d.id for d in t_defs]
    assert "gmail_new_email" in def_ids
    assert "stripe_webhook" in def_ids

    # 2. Event listener
    dispatched: list[TriggerEvent] = []

    def on_event(ev: TriggerEvent):
        dispatched.append(ev)

    engine.add_listener(on_event)

    # 3. Webhook handling and deduplication
    wh_payload = {"id": "evt_stripe_1001", "type": "charge.succeeded", "amount": 25000}
    ok, msg, evt = await engine.handle_webhook("stripe", wh_payload)
    assert ok is True
    assert evt is not None
    assert evt.dedup_key == "wh:stripe:charge.succeeded:evt_stripe_1001"
    assert len(dispatched) == 1

    # Second arrival of identical webhook must be deduplicated
    ok2, msg2, evt2 = await engine.handle_webhook("stripe", wh_payload)
    assert ok2 is False
    assert "дубликат" in msg2
    assert evt2 is None
    assert len(dispatched) == 1

    # 4. Polling triggers
    sub = engine.create_subscription("gmail_new_email", "gmail", "acc_work_gmail")
    assert sub.id.startswith("sub_")
    assert sub.enabled is True

    polled_evts = await engine.poll_subscription(sub)
    assert len(polled_evts) == 1
    assert polled_evts[0].event_type == "new_email"
    assert polled_evts[0].dedup_key == "gmail:msg_999"
    assert len(dispatched) == 2

    # Polling again with identical message returns 0 new events due to dedup
    polled_evts_2 = await engine.poll_subscription(sub)
    assert len(polled_evts_2) == 0

    # 5. List events in storage
    stored_events = storage.list_events(limit=10)
    assert len(stored_events) == 2

    # 6. Delete subscription
    del_ok = storage.delete_subscription(sub.id)
    assert del_ok is True
    assert storage.get_subscription(sub.id) is None

    # 7. Start & Stop cycle
    engine.start()
    assert engine._running is True
    engine.stop()
    assert engine._running is False





