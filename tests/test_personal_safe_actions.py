"""Opt-in chat permissions and a review-only inbox. No live tools, accounts or providers."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from app.container import AppContainer
from app.hub.permissions import checked_chat_mode
from app.main import create_app
from app.runtime.kanban import ManualTaskError
from fastapi.testclient import TestClient


def test_http_ws_cli_and_mcp_default_suggest(client, container, monkeypatch):
    run = Mock(return_value=SimpleNamespace(session_id="demo", model="", provider=""))
    monkeypatch.setattr(container.chat_runtime, "start_turn", run)
    assert client.post("/api/chat/send", json={"content": "Demo"}).status_code == 200
    assert run.call_args.kwargs["run_mode"] == "suggest"
    run.reset_mock()
    with client.websocket_connect("/ws/chat") as ws:
        assert ws.receive_json()["type"] == "hello"
        ws.send_json({"type": "send", "content": "Demo"})
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"
        assert run.call_args.kwargs["run_mode"] == "suggest"
    cli = AsyncMock(return_value={"reply": "ok"})
    monkeypatch.setattr(container.turn_shell, "handle_message", cli)
    assert client.post("/api/chat/cli", json={"prompt": "Demo"}).status_code == 200
    assert cli.call_args.kwargs["run_mode"] == "suggest"
    headers = {"Authorization": "Bearer " + container.hub.hub_token()}
    resp = client.post("/hub/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    tools = [t["name"] for t in resp.json()["result"]["tools"]]
    assert "vault_read" in tools and "vault_write" not in tools


def test_explicit_mode_and_operator_ceiling(client, container, monkeypatch):
    monkeypatch.delenv("JARVIS_CHAT_MODE_CEILING", raising=False)
    assert checked_chat_mode("unknown") == "suggest" and checked_chat_mode("full") == "full"
    monkeypatch.setenv("JARVIS_CHAT_MODE_CEILING", "auto")
    assert checked_chat_mode("auto") == "auto"
    with pytest.raises(ValueError):
        checked_chat_mode("full")
    monkeypatch.setenv("JARVIS_CHAT_MODE_CEILING", "misconfigured")
    with pytest.raises(ValueError):
        checked_chat_mode("auto")
    monkeypatch.setenv("JARVIS_CHAT_MODE_CEILING", "suggest")
    sid = client.post("/api/sessions", json={"title": "Demo"}).json()["id"]
    msg = {"session_id": sid, "content": "Demo", "mode": "full"}
    assert client.post("/api/chat/send", json=msg).status_code == 400
    with client.websocket_connect("/ws/chat") as ws:
        assert ws.receive_json()["type"] == "hello"
        ws.send_json({"type": "send", **msg})
        assert ws.receive_json()["type"] == "error"
    assert client.post("/api/chat/cli", json={"prompt": "Demo", "mode": "auto"}).status_code == 403
    headers = {"Authorization": "Bearer " + container.hub.hub_token(), "X-Jarvis-Mode": "full"}
    assert client.post("/hub/mcp", headers=headers, json={"id": 1, "method": "tools/list"}).status_code == 403
    assert not container.sessions.list_messages(sid)


@pytest.mark.parametrize("action", ["kanban", "chat"])
async def test_webhook_retries_restart_review_only(tmp_path, project_root, action):
    options = {"code_dir": project_root, "state_dir": tmp_path / "state", "brains_dir": tmp_path / "brains", "force_login": False}
    hook = None
    ids = set()
    for restart in (False, True):
        ctr = AppContainer.build(**options)
        ctr.turn_shell.handle_message = AsyncMock(side_effect=AssertionError("no chat"))
        ctr.integrations.executor.execute_structured = AsyncMock(side_effect=AssertionError("no integration"))
        with TestClient(create_app(ctr, enable_scheduler=False)) as tc:
            if not restart:
                hook = tc.post("/api/webhooks", json={"name": "Demo", "action": action, "mode": "full"}).json()
            url = "/hooks/" + hook["id"]
            headers = {"X-Webhook-Token": hook["token"]}
            if not restart:
                assert tc.post(url, json={"event": "demo"}).status_code == 401
                assert tc.post(url, headers=headers, json={"event_id": "id", "note": "private"}).status_code == 400
                assert not ctr.kanban.list_tasks()
            for index in range(5):
                response = tc.post(url, headers=headers, json={
                    "event_id": "sample", "event": "invoice", "reference": "QA", "private": f"not-saved-{index}",
                })
                info = response.json()
                assert info["review_only"] and info["duplicate"] == (restart or index > 0)
                ids.add(info["task_id"])
            task, = ctr.kanban.list_tasks()
            assert ids == {task.id} and task.route == "personal-manual" and task.mode == "suggest"
            assert task.status == "review" and not task.owner_chat and task.attempts == 0
            assert "not-saved" not in task.description and "invoice" in task.description
            assert ctr.kanban.claim_next(task.brain) is None
            with pytest.raises(ManualTaskError):
                await ctr.kanban.execute_task(task.id)
            if restart:
                assert ctr.kanban.accept_task(task.id).status == "done"
                assert tc.post(url, headers=headers, json={"event_id": "sample", "event": "updated"}).json()["duplicate"]
                assert ctr.kanban.get_task(task.id).status == "done"
        ctr.turn_shell.handle_message.assert_not_called()
        ctr.integrations.executor.execute_structured.assert_not_called()


def test_webhook_scoped_by_source_and_canonical_legacy_fallback(client, container):
    for name in ["first", "second"]:
        hook = client.post("/api/webhooks", json={"name": name}).json()
        headers = {"Authorization": "Bearer " + hook["token"]}
        trigger = "/hooks/" + hook["id"]
        assert not client.post(trigger, headers=headers, json={"tag": "v1", "event": "release"}).json()["duplicate"]
        assert client.post(trigger, headers=headers, json={"event": "release", "tag": "v1"}).json()["duplicate"]
        assert not client.post(trigger, headers=headers, json={"event_id": "1", "event": "release"}).json()["duplicate"]
    assert len(container.kanban.list_tasks()) == 4
