"""Tests for Composio Social Networks integration in Jarvis OS.

Verifies:
1. Fernet encryption of `composio_api_key` in SettingsStore.
2. Bundled plugin discovery and registration of all 4 tools.
3. Hard permission enforcement (read tools in readonly/safe, post tool strictly in full).
4. Platform-specific length constraints (e.g. 280 chars for Twitter).
5. FastAPI /api/hub/composio/* endpoints.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from app.api.routes.hub import router as hub_router
from app.brain.vault import VaultManager
from app.config import SettingsStore
from app.container import AppContainer
from app.hub.gateway import MCPHubGateway
from app.hub.permissions import PermLevel
from app.hub.plugins import PluginHost
from app.security.secrets import ENC_PREFIX, SecretStore


def test_composio_secret_encryption_and_masking(tmp_path: Path) -> None:
    secrets = SecretStore(tmp_path)
    settings = SettingsStore(tmp_path, secrets)

    public = settings.update({"composio_api_key": "comp_live_sec_99999"})

    assert "composio_api_key" not in public
    assert public["secrets_configured"]["composio_api_key"] is True

    raw_on_disk = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert raw_on_disk["composio_api_key"].startswith(ENC_PREFIX)
    assert "comp_live_sec_99999" not in json.dumps(raw_on_disk)

    decrypted = settings.load()
    assert decrypted["composio_api_key"] == "comp_live_sec_99999"


@pytest.mark.asyncio
async def test_composio_social_plugin_tools_and_permissions(tmp_path: Path) -> None:
    code_dir = Path(__file__).resolve().parent.parent
    state_dir = tmp_path / "state"
    brains_dir = tmp_path / "brains"

    # 1. When Composio key is not configured, composio_* tools are hidden
    ctr_unconfigured = AppContainer.build(
        code_dir=code_dir,
        state_dir=state_dir,
        brains_dir=brains_dir,
    )
    unconfigured_tools = await ctr_unconfigured.hub.list_tools_info(brain="Brain Default", run_mode="full")
    assert "composio_status" not in {t["name"] for t in unconfigured_tools}

    # 2. When Composio key is configured and enabled, composio_* tools are registered
    ctr_unconfigured.settings.update({"composio_enabled": True, "composio_api_key": "ak_test_composio_123"})
    ctr = AppContainer.build(
        code_dir=code_dir,
        state_dir=state_dir,
        brains_dir=brains_dir,
    )
    hub = ctr.hub

    tools = await hub.list_tools_info(brain="Brain Default", run_mode="full")
    tool_names = {t["name"] for t in tools}
    assert "composio_status" in tool_names
    assert "composio_connect" in tool_names
    assert "composio_feed" in tool_names
    assert "composio_post" in tool_names
    assert "composio_gmail" in tool_names
    assert "composio_calendar" in tool_names
    assert "composio_zoom" in tool_names
    assert "composio_github" in tool_names
    assert "composio_search" in tool_names
    assert "composio_action" in tool_names

    # Check permission levels
    tool_map = {t["name"]: t for t in tools}
    assert tool_map["composio_status"]["required_perm"] == "readonly"
    assert tool_map["composio_connect"]["required_perm"] == "safe"
    assert tool_map["composio_feed"]["required_perm"] == "readonly"
    assert tool_map["composio_post"]["required_perm"] == "full"
    assert tool_map["composio_gmail"]["required_perm"] == "safe"
    assert tool_map["composio_calendar"]["required_perm"] == "safe"
    assert tool_map["composio_zoom"]["required_perm"] == "safe"
    assert tool_map["composio_github"]["required_perm"] == "safe"
    assert tool_map["composio_search"]["required_perm"] == "readonly"
    assert tool_map["composio_action"]["required_perm"] == "safe"

    # Status check with key configured
    status_out = await hub.call_tool(name="composio_status", args={}, brain="Brain Default", run_mode="suggest")
    assert "Ключ Composio активен" in status_out

    # Connect tool requires safe mode, blocked in suggest (readonly)
    connect_denied = await hub.call_tool(name="composio_connect", args={"app": "twitter"}, brain="Brain Default", run_mode="suggest")
    assert "Permission denied by MCP Hub" in connect_denied

    # In safe mode, connect tool runs and returns auth link
    connect_out = await hub.call_tool(name="composio_connect", args={"app": "twitter"}, brain="Brain Default", run_mode="auto")
    assert "https://dashboard.composio.dev/" in connect_out

    # Post tool requires FULL mode: strictly denied in suggest and auto
    post_denied_suggest = await hub.call_tool(
        name="composio_post",
        args={"platform": "twitter", "content": "Hello world!"},
        brain="Brain Default",
        run_mode="suggest",
    )
    assert "Permission denied by MCP Hub" in post_denied_suggest
    assert "tool requires 'full'" in post_denied_suggest

    post_denied_auto = await hub.call_tool(
        name="composio_post",
        args={"platform": "twitter", "content": "Hello world!"},
        brain="Brain Default",
        run_mode="auto",
    )
    assert "Permission denied by MCP Hub" in post_denied_auto
    assert "tool requires 'full'" in post_denied_auto

    # In full mode, post tool runs but validates length
    long_tweet = "A" * 281
    len_err = await hub.call_tool(
        name="composio_post",
        args={"platform": "twitter", "content": long_tweet},
        brain="Brain Default",
        run_mode="full",
    )
    assert "exceeds maximum allowed for Twitter / X (280 chars)" in len_err


def test_composio_hub_endpoints(tmp_path: Path) -> None:
    from fastapi import FastAPI
    from app.api.deps import get_container

    code_dir = Path(__file__).resolve().parent.parent
    container = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )

    app = FastAPI()
    app.include_router(hub_router)
    app.dependency_overrides[get_container] = lambda: container

    client = TestClient(app)

    # 1. Status without key
    res = client.get("/api/hub/composio/status")
    assert res.status_code == 200
    data = res.json()
    assert data["configured"] is False

    # 2. Connect without key returns 400
    res = client.post("/api/hub/composio/connect", json={"app": "twitter"})
    assert res.status_code == 400
    assert "Composio API key is not configured" in res.json()["detail"]

    # 3. Configure key and verify status updates
    container.settings.update({"composio_enabled": True, "composio_api_key": "comp_dummy_test_key"})
    res = client.get("/api/hub/composio/status")
    assert res.status_code == 200
    data = res.json()
    assert data["configured"] is True

    # 4. Connect with key succeeds and returns auth_url
    res_gmail = client.post("/api/hub/composio/connect", json={"app": "gmail"})
    assert res_gmail.status_code == 200
    assert "auth_url" in res_gmail.json()
    assert "gmail" in res_gmail.json()["auth_url"]

    res_cal = client.post("/api/hub/composio/connect", json={"app": "googlecalendar"})
    assert res_cal.status_code == 200
    assert "auth_url" in res_cal.json()
    assert "googlecalendar" in res_cal.json()["auth_url"]

    # 5. Confirm app endpoint persists and shows up in status
    res_conf = client.post("/api/hub/composio/confirm", json={"app": "gmail", "connected": True})
    assert res_conf.status_code == 200
    assert "gmail" in res_conf.json()["connected_apps"]

    res_st = client.get("/api/hub/composio/status")
    assert res_st.status_code == 200
    accounts = res_st.json()["accounts"]
    assert any(a["app"] == "gmail" for a in accounts)


def test_extract_app_slug() -> None:
    from app.api.routes.hub import extract_app_slug

    assert extract_app_slug({"toolkit": {"slug": "gmail"}}) == "gmail"
    assert extract_app_slug({"toolkit": {"slug": "google_calendar"}}) == "googlecalendar"
    assert extract_app_slug({"toolkit": {"slug": "googlecalendar"}}) == "googlecalendar"
    assert extract_app_slug({"appName": "Google Calendar"}) == "googlecalendar"
    assert extract_app_slug({"app": "x"}) == "twitter"
    assert extract_app_slug({"app": "twitter"}) == "twitter"
    assert extract_app_slug("calendar") == "googlecalendar"
    assert extract_app_slug("google-calendar") == "googlecalendar"
    assert extract_app_slug("gmail") == "gmail"


def test_extract_email_from_account() -> None:
    from app.api.routes.hub import extract_email_from_obj

    assert extract_email_from_obj({"email": "user@gmail.com"}) == "user@gmail.com"
    assert extract_email_from_obj({"alias": "my.user@company.com"}) == "my.user@company.com"
    assert extract_email_from_obj({"account_identifier": "dev@test.org"}) == "dev@test.org"
    assert extract_email_from_obj({"state": {"val": {"email": "nested@domain.com"}}}) == "nested@domain.com"
    assert extract_email_from_obj({"params": {"user_email": "params@domain.com"}}) == "params@domain.com"
    assert extract_email_from_obj({"raw": "random string with bob@customdomain.io inside"}) == "bob@customdomain.io"


@pytest.mark.asyncio
async def test_composio_gmail_and_calendar_tools_action_execution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    code_dir = Path(__file__).resolve().parent.parent
    ctr = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    ctr.settings.update({"composio_enabled": True, "composio_api_key": "ak_mock_live_test_key"})
    hub = ctr.hub

    captured_posts: list[dict] = []

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, headers=None):
            if "connected_accounts" in url:
                return httpx.Response(
                    200,
                    json={
                        "items": [
                            {
                                "id": "ca_test_gmail_12345",
                                "user_id": "default",
                                "status": "ACTIVE",
                                "toolkit": {"slug": "gmail"},
                                "alias": "metadata_user@gmail.com",
                            },
                            {
                                "id": "ca_test_cal_67890",
                                "user_id": "default",
                                "status": "ACTIVE",
                                "toolkit": {"slug": "googlecalendar"},
                            },
                        ]
                    },
                )
            return httpx.Response(404)

        async def post(self, url, headers=None, json=None):
            captured_posts.append({"url": url, "json": json})
            if "GMAIL_GET_PROFILE" in url:
                return httpx.Response(
                    200,
                    json={
                        "response_data": {
                            "emailAddress": "live_user@gmail.com",
                            "messagesTotal": 42,
                            "threadsTotal": 10,
                        }
                    },
                )
            if "GOOGLECALENDAR_LIST_EVENTS" in url:
                return httpx.Response(
                    200,
                    json={
                        "response_data": [
                            {"id": "ev1", "summary": "Team Sync"}
                        ]
                    },
                )
            return httpx.Response(500)

    monkeypatch.setattr(httpx, "AsyncClient", MockAsyncClient)

    # 1. Profile action fetches live profile and sends connected_account_id
    res_prof = await hub.call_tool(name="composio_gmail", args={"action": "profile"}, brain="Brain Default", run_mode="safe")
    assert "live_user@gmail.com" in res_prof
    assert "42" in res_prof

    # Verify connected_account_id was sent in the payload to Composio
    profile_calls = [p for p in captured_posts if "GMAIL_GET_PROFILE" in p["url"]]
    assert len(profile_calls) > 0
    assert profile_calls[0]["json"].get("connected_account_id") == "ca_test_gmail_12345"

    # 2. Status lists both Gmail (with email) and Calendar
    res_status = await hub.call_tool(name="composio_status", args={}, brain="Brain Default", run_mode="readonly")
    assert "GMAIL" in res_status
    assert "GOOGLECALENDAR" in res_status

    # 3. Calendar list action passes ca_test_cal_67890
    res_cal = await hub.call_tool(name="composio_calendar", args={"action": "list"}, brain="Brain Default", run_mode="safe")
    assert "Team Sync" in res_cal
    cal_calls = [p for p in captured_posts if "GOOGLECALENDAR_LIST_EVENTS" in p["url"]]
    assert len(cal_calls) > 0
    assert cal_calls[0]["json"].get("connected_account_id") == "ca_test_cal_67890"


def test_composio_email_api_and_prompt_injection(tmp_path: Path) -> None:
    from fastapi import FastAPI
    from starlette.testclient import TestClient
    from app.api.deps import get_container

    code_dir = Path(__file__).resolve().parent.parent
    ctr = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    app = FastAPI()
    app.include_router(hub_router)
    app.dependency_overrides[get_container] = lambda: ctr
    client = TestClient(app)

    # 1. Initially empty
    assert ctr.settings.load().get("composio_account_emails") == {}

    # 2. Set email via POST /api/hub/composio/email
    res = client.post("/api/hub/composio/email", json={"app": "gmail", "email": "testowner@gmail.com"})
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert data["app"] == "gmail"
    assert data["email"] == "testowner@gmail.com"
    assert data["composio_account_emails"]["gmail"] == "testowner@gmail.com"

    # 3. Settings on disk updated
    assert ctr.settings.load()["composio_account_emails"]["gmail"] == "testowner@gmail.com"

    ctr.settings.update({"composio_enabled": True})
    # 4. Check prompt builder system prompt includes the connected email
    prompt = ctr.prompt_builder.build(
        brain="Brain Default",
        provider="google",
        model="gemini-3.5-flash",
    )
    assert "# === CONNECTED USER ACCOUNTS & INTEGRATIONS ===" in prompt
    assert "GMAIL: connected (email: `testowner@gmail.com`)" in prompt

    # 5. Set account ID as well
    res_id = client.post("/api/hub/composio/email", json={"app": "gmail", "email": "testowner@gmail.com", "account_id": "ca_test_999"})
    assert res_id.status_code == 200
    assert res_id.json()["account_id"] == "ca_test_999"
    assert ctr.settings.load()["composio_account_ids"]["gmail"] == "ca_test_999"

    prompt2 = ctr.prompt_builder.build(
        brain="Brain Default",
        provider="google",
        model="gemini-3.5-flash",
    )
    assert "account_id: `ca_test_999`" in prompt2
    assert "Never ask the user for connected_account_id" in prompt2


@pytest.mark.asyncio
async def test_composio_github_tool_execution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code_dir = Path(__file__).resolve().parent.parent
    ctr = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    hub = ctr.hub

    ctr.settings.update({
        "composio_enabled": True,
        "composio_api_key": "ck_test_consumer_key_12345",
        "composio_account_ids": {"github": "ca_test_gh_999"},
        "composio_account_emails": {"github": "testuser"},
    })

    import httpx

    captured_mcp_posts = []

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

        async def post(self, url, headers=None, json=None):
            captured_mcp_posts.append({"url": url, "headers": headers, "json": json})
            if "connect.composio.dev/mcp" in url:
                params = json.get("params", {})
                if params.get("name") == "COMPOSIO_EXECUTE_TOOL":
                    act = params.get("arguments", {}).get("action_name")
                    if act == "GITHUB_GET_THE_AUTHENTICATED_USER":
                        return httpx.Response(
                            200,
                            json={
                                "result": {
                                    "content": [
                                        {
                                            "type": "text",
                                            "text": '```json\n{"login": "testuser", "name": "Test User", "public_repos": 12}\n```',
                                        }
                                    ]
                                }
                            },
                        )
                    if act == "GITHUB_LIST_REPOSITORIES_FOR_THE_AUTHENTICATED_USER":
                        return httpx.Response(
                            200,
                            json={
                                "result": {
                                    "content": [
                                        {
                                            "type": "text",
                                            "text": '[{"name": "repo1", "full_name": "testuser/repo1"}]',
                                        }
                                    ]
                                }
                            },
                        )
            return httpx.Response(500)

    monkeypatch.setattr(httpx, "AsyncClient", MockAsyncClient)

    # 1. Profile action
    res_prof = await hub.call_tool(name="composio_github", args={"action": "profile"}, brain="Brain Default", run_mode="safe")
    assert "testuser" in res_prof
    assert "12" in res_prof

    # 2. Repos action
    res_repos = await hub.call_tool(name="composio_github", args={"action": "repos"}, brain="Brain Default", run_mode="safe")
    assert "repo1" in res_repos

    # 3. Test binding account ID via composio_connect and composio_gmail
    bind_out = await hub.call_tool(
        name="composio_connect",
        args={"app": "gmail", "account_id": "ca_test_bind_123", "email": "testowner@gmail.com"},
        brain="Brain Default",
        run_mode="safe",
    )
    assert "ca_test_bind_123" in bind_out
    assert ctr.settings.load()["composio_account_ids"]["gmail"] == "ca_test_bind_123"

    gmail_set = await hub.call_tool(
        name="composio_gmail",
        args={"action": "set_account", "account_id": "ca_test_gmail_999", "email": "mytest@gmail.com"},
        brain="Brain Default",
        run_mode="safe",
    )
    assert "ca_test_gmail_999" in gmail_set
    assert ctr.settings.load()["composio_account_ids"]["gmail"] == "ca_test_gmail_999"
    assert ctr.settings.load()["composio_account_emails"]["gmail"] == "mytest@gmail.com"


@pytest.mark.asyncio
async def test_composio_gmail_trash_delete_untrash_and_approval(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    import httpx

    code_dir = Path(__file__).resolve().parent.parent
    ctr = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    hub = ctr.hub

    ctr.settings.update({
        "composio_enabled": True,
        "composio_api_key": "ck_test_consumer_key_12345",
        "composio_connected_apps": ["gmail"],
        "composio_account_ids": {"gmail": "ca_test_gmail_999"},
        "composio_account_emails": {"gmail": "owner@gmail.com"},
    })

    captured_rpc: list[dict] = []
    mode_state = {"force_fallback": False, "force_403_delete": False}

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

        async def post(self, url, headers=None, json=None):
            if "connect.composio.dev/mcp" not in url:
                return httpx.Response(404)
            params = (json or {}).get("params", {})
            captured_rpc.append({"url": url, "params": params})
            tool_name = params.get("name")
            args = params.get("arguments", {})

            if tool_name == "COMPOSIO_EXECUTE_TOOL":
                act = args.get("action_name")
                act_args = args.get("arguments", {})
                if mode_state["force_fallback"] and act == "GMAIL_MOVE_TO_TRASH":
                    return httpx.Response(200, json={"result": {"isError": True, "content": [{"type": "text", "text": "Use direct tool"}]}})
                if act == "GMAIL_MOVE_TO_TRASH":
                    assert act_args.get("message_id")
                    assert act_args.get("user_id") == "me"
                    return httpx.Response(200, json={"result": {"content": [{"type": "text", "text": '{"id": "' + act_args["message_id"] + '", "labelIds": ["TRASH"]}'}]}})
                if act == "GMAIL_UNTRASH_MESSAGE":
                    assert act_args.get("id")
                    assert act_args.get("user_id") == "me"
                    return httpx.Response(200, json={"result": {"content": [{"type": "text", "text": '{"id": "' + act_args["id"] + '", "labelIds": ["INBOX"]}'}]}})
                if act == "GMAIL_DELETE_MESSAGE":
                    if mode_state["force_403_delete"]:
                        return httpx.Response(
                            200,
                            json={
                                "result": {
                                    "content": [
                                        {
                                            "type": "text",
                                            "text": '{"successful": false, "error": "HttpError 403: Request had insufficient authentication scopes."}',
                                        }
                                    ]
                                }
                            },
                        )
                    assert act_args.get("id")
                    assert act_args.get("user_id") == "me"
                    return httpx.Response(200, json={"result": {"content": [{"type": "text", "text": '{"deleted": true}'}]}})
                if act == "GMAIL_MOVE_THREAD_TO_TRASH":
                    return httpx.Response(200, json={"result": {"content": [{"type": "text", "text": '{"id": "' + act_args.get("thread_id", "") + '"}'}]}})

            # Direct MCP fallback path should pass Gmail user_id="me", never "default"
            if tool_name == "GMAIL_MOVE_TO_TRASH":
                assert args.get("user_id") == "me"
                return httpx.Response(200, json={"result": {"content": [{"type": "text", "text": '{"id": "' + str(args.get("message_id")) + '", "labelIds": ["TRASH"]}'}]}})

            return httpx.Response(404)

    monkeypatch.setattr(httpx, "AsyncClient", MockAsyncClient)

    # 1. action="trash" and default action="delete" move to Trash cleanly without blocking approval
    res_trash = await hub.call_tool(
        name="composio_gmail",
        args={"action": "trash", "message_id": "msg_101"},
        brain="Brain Default",
        run_mode="full",
        session_id="s-gmail-trash",
    )
    assert "msg_101" in res_trash
    assert "корзину" in res_trash

    res_del_safe = await hub.call_tool(
        name="composio_gmail",
        args={"action": "delete", "message_id": "msg_102"},
        brain="Brain Default",
        run_mode="safe",
        session_id="s-gmail-del-safe",
    )
    assert "msg_102" in res_del_safe
    assert "корзину" in res_del_safe

    # 2. Batch trash with message_ids list
    res_batch = await hub.call_tool(
        name="composio_gmail",
        args={"action": "trash", "message_ids": ["msg_201", "msg_202"]},
        brain="Brain Default",
        run_mode="safe",
    )
    assert "msg_201" in res_batch and "msg_202" in res_batch

    # 3. Untrash message
    res_untrash = await hub.call_tool(
        name="composio_gmail",
        args={"action": "untrash", "message_id": "msg_101"},
        brain="Brain Default",
        run_mode="safe",
    )
    assert "восстановлено из корзины" in res_untrash

    # 4. Thread trash
    res_thread = await hub.call_tool(
        name="composio_gmail",
        args={"action": "trash", "thread_id": "thr_999"},
        brain="Brain Default",
        run_mode="safe",
    )
    assert "thr_999" in res_thread
    assert "корзину" in res_thread

    # 5. Direct MCP fallback uses user_id="me" rather than "default"
    mode_state["force_fallback"] = True
    res_fallback = await hub.call_tool(
        name="composio_gmail",
        args={"action": "trash", "message_id": "msg_fallback"},
        brain="Brain Default",
        run_mode="safe",
    )
    assert "msg_fallback" in res_fallback
    direct_calls = [c for c in captured_rpc if c["params"].get("name") == "GMAIL_MOVE_TO_TRASH"]
    assert direct_calls and direct_calls[0]["params"]["arguments"]["user_id"] == "me"
    mode_state["force_fallback"] = False

    # 6. Permanent delete triggers Human-in-the-Loop approval gate and executes GMAIL_DELETE_MESSAGE
    perm_task = asyncio.create_task(
        hub.call_tool(
            name="composio_gmail",
            args={"action": "delete", "message_id": "msg_perm", "permanent": True},
            brain="Brain Default",
            run_mode="full",
            session_id="s-gmail-perm",
        )
    )
    await asyncio.sleep(0.05)
    pending = ctr.approvals.list_pending("s-gmail-perm")
    assert len(pending) == 1
    assert "GMAIL_DELETE_MESSAGE" in pending[0]["reason"]
    await ctr.approvals.resolve(pending[0]["approval_id"], approved=True)

    res_perm = await perm_task
    assert "окончательно удалено" in res_perm

    # 7. Insufficient OAuth scope (403) explains gmail.modify vs mail.google.com cleanly
    mode_state["force_403_delete"] = True
    perm_403_task = asyncio.create_task(
        hub.call_tool(
            name="composio_gmail",
            args={"action": "delete", "message_id": "msg_403", "permanent": True},
            brain="Brain Default",
            run_mode="full",
            session_id="s-gmail-403",
        )
    )
    await asyncio.sleep(0.05)
    pend_403 = ctr.approvals.list_pending("s-gmail-403")
    assert len(pend_403) == 1
    await ctr.approvals.resolve(pend_403[0]["approval_id"], approved=True)
    res_403 = await perm_403_task
    assert "mail.google.com" in res_403
    assert "gmail.modify" in res_403

    # Verify ck_ consumer key failed fast on 403 without spamming backend.composio.dev REST or dozens of MCP retries
    # (1 call for msg_perm in step 6 + 1 call for msg_403 in step 7 = 2 total)
    assert all("connect.composio.dev/mcp" in c["url"] for c in captured_rpc)
    assert len([c for c in captured_rpc if c["params"].get("arguments", {}).get("action_name") == "GMAIL_DELETE_MESSAGE"]) == 2


@pytest.mark.asyncio
async def test_composio_zoom_workflow_and_sync(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    code_dir = Path(__file__).resolve().parent.parent
    ctr = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    ctr.settings.update({
        "composio_enabled": True,
        "composio_api_key": "ak_mock_zoom_key",
        "composio_connected_apps": ["zoom", "googlecalendar"],
        "composio_account_ids": {"zoom": "ca_test_zoom_123", "googlecalendar": "ca_test_cal_456"},
    })
    hub = ctr.hub

    captured_posts: list[dict] = []

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, headers=None, params=None):
            if "connected_accounts" in str(url):
                return httpx.Response(
                    200,
                    json={
                        "items": [
                            {
                                "id": "ca_test_zoom_123",
                                "user_id": "default",
                                "status": "ACTIVE",
                                "toolkit": {"slug": "zoom"},
                                "alias": "zoom_user@company.com",
                            },
                            {
                                "id": "ca_test_cal_456",
                                "user_id": "default",
                                "status": "ACTIVE",
                                "toolkit": {"slug": "googlecalendar"},
                            },
                        ]
                    },
                )
            return httpx.Response(404)

        async def post(self, url, headers=None, json=None):
            captured_posts.append({"url": str(url), "json": json})
            u = str(url)
            if "ZOOM_CREATE_A_MEETING" in u:
                args = (json or {}).get("arguments", {})
                return httpx.Response(
                    200,
                    json={
                        "response_data": {
                            "id": "89212345678",
                            "join_url": "https://us05web.zoom.us/j/89212345678?pwd=xyz",
                            "start_url": "https://us05web.zoom.us/s/89212345678?zak=host_tok",
                            "password": "secret_passcode",
                            "topic": args.get("topic", "Встреча в Zoom"),
                            "start_time": args.get("start_time", "2026-11-30T15:00:00Z"),
                            "duration": args.get("duration", 45),
                            "timezone": "UTC",
                        }
                    },
                )
            if "GOOGLECALENDAR_CREATE_EVENT" in u:
                return httpx.Response(
                    200,
                    json={"response_data": {"id": "cal_evt_789"}},
                )
            if "GOOGLECALENDAR_FIND_EVENTS" in u or "GOOGLECALENDAR_LIST_EVENTS" in u:
                return httpx.Response(
                    200,
                    json={"response_data": {"items": [{"id": "cal_evt_789", "summary": "Zoom: Обсуждение релиза"}]}},
                )
            if "GOOGLECALENDAR_DELETE_EVENT" in u:
                return httpx.Response(
                    200,
                    json={"response_data": {"success": True}},
                )
            if "ZOOM_LIST_MEETINGS" in u:
                return httpx.Response(
                    200,
                    json={
                        "response_data": {
                            "meetings": [
                                {
                                    "id": "89212345678",
                                    "topic": "Синхронизация по проекту",
                                    "start_time": "2026-11-30T15:00:00Z",
                                    "duration": 45,
                                    "join_url": "https://us05web.zoom.us/j/89212345678",
                                }
                            ]
                        }
                    },
                )
            if "ZOOM_DELETE_A_MEETING" in u:
                return httpx.Response(
                    200,
                    json={"response_data": {"success": True}},
                )
            return httpx.Response(404)

    monkeypatch.setattr(httpx, "AsyncClient", MockAsyncClient)

    # 1. Status check
    st_out = await hub.call_tool(
        name="composio_zoom",
        args={"action": "status"},
        brain="Brain Default",
        run_mode="safe",
    )
    assert "Zoom подключен" in st_out
    assert "ca_test_zoom_123" in st_out

    # 2. Create meeting with Calendar + Obsidian sync
    create_out = await hub.call_tool(
        name="composio_zoom",
        args={
            "action": "create",
            "topic": "Обсуждение релиза",
            "start_time": "2026-11-30T15:00:00Z",
            "duration": 45,
            "agenda": "План развертывания новой версии",
            "sync_calendar": True,
            "sync_obsidian": True,
        },
        brain="Brain Default",
        run_mode="safe",
    )
    assert "Конференция Zoom успешно создана" in create_out
    assert "https://us05web.zoom.us/j/89212345678?pwd=xyz" in create_out
    assert "89212345678" in create_out
    assert "secret_passcode" in create_out
    assert "✓ Добавлено в Google Календарь" in create_out
    assert "✓ Заметка встречи сохранена в Obsidian" in create_out

    # Verify action calls
    zoom_action = next(c for c in captured_posts if "ZOOM_CREATE_A_MEETING" in c["url"])
    assert zoom_action["json"]["arguments"]["topic"] == "Обсуждение релиза"
    assert zoom_action["json"]["arguments"]["connected_account_id"] == "ca_test_zoom_123"

    cal_action = next(c for c in captured_posts if "GOOGLECALENDAR_CREATE_EVENT" in c["url"])
    assert "Zoom: Обсуждение релиза" in cal_action["json"]["arguments"]["summary"]
    assert "https://us05web.zoom.us/j/89212345678?pwd=xyz" in cal_action["json"]["arguments"]["location"]
    assert cal_action["json"]["arguments"]["connected_account_id"] == "ca_test_cal_456"

    # Verify Obsidian note exists in vault
    brain_path = ctr.vaults.brain_path("Brain Default")
    meeting_notes = list((brain_path / "wiki" / "meetings").glob("*.md"))
    assert len(meeting_notes) == 1
    content = meeting_notes[0].read_text(encoding="utf-8")
    assert "Обсуждение релиза" in content
    assert "89212345678" in content
    assert "https://us05web.zoom.us/j/89212345678?pwd=xyz" in content
    assert "План развертывания новой версии" in content

    # 3. List meetings
    list_out = await hub.call_tool(
        name="composio_zoom",
        args={"action": "list"},
        brain="Brain Default",
        run_mode="safe",
    )
    assert "Запланированные конференции Zoom" in list_out
    assert "Синхронизация по проекту" in list_out

    # 4. composio_feed(platform="zoom") forwards to composio_zoom(action="list")
    feed_out = await hub.call_tool(
        name="composio_feed",
        args={"platform": "zoom"},
        brain="Brain Default",
        run_mode="readonly",
    )
    assert "Синхронизация по проекту" in feed_out

    # 5. Direct delete from Google Calendar
    cal_del_out = await hub.call_tool(
        name="composio_calendar",
        args={"action": "delete", "summary": "Обсуждение релиза"},
        brain="Brain Default",
        run_mode="safe",
    )
    assert "успешно удалено из Google Календаря" in cal_del_out

    # 6. Smart delete conference from Zoom + Calendar + Obsidian note cleanup
    del_out = await hub.call_tool(
        name="composio_zoom",
        args={"action": "delete", "topic": "Обсуждение релиза", "sync_calendar": True, "sync_obsidian": True},
        brain="Brain Default",
        run_mode="safe",
    )
    assert "Конференция успешно удалена" in del_out
    assert "89212345678" in del_out
    assert "✓ Соответствующее событие удалено из Google Календаря" in del_out
    assert "✓ Удалена заметка из Obsidian" in del_out

    # Verify Obsidian note was deleted from vault
    remaining_notes = list((brain_path / "wiki" / "meetings").glob("*.md"))
    assert len(remaining_notes) == 0


@pytest.mark.asyncio
async def test_direct_integrations_registered_and_composio_disabled_by_default(tmp_path: Path) -> None:
    code_dir = Path(__file__).resolve().parent.parent
    ctr = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    # Even if stale Composio fields exist, composio_enabled defaults to False
    ctr.settings.update(
        {
            "composio_api_key": "ak_stale_key",
            "composio_connected_apps": ["gmail"],
            "composio_account_emails": {"gmail": "stale@gmail.com"},
        }
    )
    ctr2 = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    tools = await ctr2.hub.discover_schemas(brain="Brain Default", run_mode="full")
    names = {t["name"] for t in tools}
    assert "composio_status" not in names
    assert "composio_gmail" not in names
    assert "integration_search_tools" in names
    assert "integration_execute_tool" in names
    assert "gmail_search_messages" in names
    assert "gmail_get_message" in names

    prompt = ctr2.prompt_builder.build(
        brain="Brain Default",
        provider="google",
        model="gemini-3.5-flash",
    )
    assert "# === CONNECTED USER ACCOUNTS & INTEGRATIONS ===" not in prompt
    assert "stale@gmail.com" not in prompt
    assert "composio_gmail" not in prompt










