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

    acc = ConnectedAccount("acc_g1", "gmail", "ceo@firm.ru", status=AccountStatus.CONNECTED)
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
    acc = ConnectedAccount("acc_cal", "google_calendar", "ceo@firm.ru", status=AccountStatus.CONNECTED)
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
async def test_token_auto_refresh_on_expiration(temp_env):
    state_dir, secrets = temp_env

    refreshed = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal refreshed
        url = str(request.url)
        if "oauth2.googleapis.com/token" in url:
            refreshed = True
            return httpx.Response(200, json={"access_token": "new_fresh_token", "expires_in": 3600})
        if "/messages" in url:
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
