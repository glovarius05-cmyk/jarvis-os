"""Exercise the isolated Orchestrator mode through the real chat entry points."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.container import AppContainer
from app.engines.base import EngineEvent
from app.engines import orchestrator
from app.main import create_app


def test_orchestrator_uses_pinned_modes_without_private_context(tmp_path, project_root, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-deepseek")
    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains")
    args_seen = []

    class StubOrchestrator:
        def __init__(self, *, router, **args):
            assert router is ctr.engine_router
            args_seen.append(args)

        async def stream(self, request):
            assert request.messages == [{"role": "user", "content": "Plan the test"}]
            assert request.public_chat_text == "Plan the test"
            assert not request.tools and request.tool_executor is None
            assert "PRIVATE" not in request.system_prompt
            yield EngineEvent(type="text", content="Synthetic result")
            yield EngineEvent(type="final", content="Synthetic result")

    async def forbidden(*args, **kwargs):
        raise AssertionError("The orchestrator must not discover tools")

    monkeypatch.setattr(orchestrator, "OrchestratorEngine", StubOrchestrator)
    monkeypatch.setattr(ctr.hub, "discover_schemas", forbidden)
    with TestClient(create_app(ctr)) as client:
        sid = client.post("/api/sessions", json={"title": "Orchestrator QA"}).json()["id"]
        ctr.sessions.add_message(sid, "user", "PRIVATE previous content")
        body = {
            "session_id": sid, "mode": "orchestrator", "content": "Plan the test",
            "provider": "openrouter", "model": "ignored",
        }
        for invalid in (
            {**body, "content": "--- Прикрепленный файл: private.md"},
            {**body, "content": "a" * 12_001},
            {**body, "consensus_peer": {"provider": "local-llama", "model": "ignored"}},
        ):
            response = client.post("/api/chat/send", json=invalid)
            assert response.status_code == 400, response.text
        assert not args_seen
        with client.websocket_connect("/ws/chat") as ws:
            assert ws.receive_json()["type"] == "hello"
            ws.send_json({"type": "send", **body})
            for _ in range(30):
                ev = ws.receive_json()
                assert ev["type"] != "error", ev
                if ev["type"] == "final":
                    assert ev["content"] == "Synthetic result"
                    break
            else:
                raise AssertionError("Orchestrator did not finish")
    assert args_seen == [{
        "primary_provider": "deepseek", "primary_model": "deepseek-v4-pro",
        "worker_provider": "gemini-api", "worker_model": "gemini-3.5-flash-lite",
    }]


def test_orchestrator_requires_both_connected_accounts(tmp_path, project_root, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-deepseek")
    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains")
    with TestClient(create_app(ctr)) as client:
        sid = client.post("/api/sessions", json={"title": "Orchestrator QA"}).json()["id"]
        response = client.post("/api/chat/send", json={"session_id": sid, "mode": "orchestrator", "content": "Plan"})
        assert response.status_code == 400
        assert "Gemini API" in response.text
        assert ctr.sessions.list_messages(sid) == []
