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


def test_orchestrator_dispatches_only_expected_model_to_each_step(tmp_path, project_root, monkeypatch):
    import json
    from app.engines.base import EngineEvent

    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-deepseek")
    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains")
    old_build = ctr.engine_router.build_engine
    calls = []
    steps = [
        {"goal": "Summarize inputs", "files": [], "verify": "check assumptions", "level": "logic", "risk": "none"},
        {"goal": "Design calculation", "files": [], "verify": "check bounds", "level": "math", "risk": "none"},
        {"goal": "Write a note", "files": [], "verify": "read note", "level": "architecture", "risk": "none"},
    ]

    class StubModel:
        async def stream(self, request):
            role = request.session_id.split(":")[-1]
            calls.append((role, request.provider, request.model))
            assert not request.tools and request.tool_executor is None
            assert "PRIVATE HISTORY" not in json.dumps(request.messages)
            result = {"steps": steps, "strong_step": 2} if role == "plan" else {"status": "ready", "proposal": "Synthetic proposal for " + role}
            response = json.dumps(result)
            yield EngineEvent(type="text", content=response)
            yield EngineEvent(type="final", content=response)

    def route(provider, **kwargs):
        if kwargs["run_mode"] == "orchestrator":
            return old_build(provider, **kwargs)
        assert kwargs["allow_fallback"] is False
        return StubModel()

    monkeypatch.setattr(ctr.engine_router, "build_engine", route)
    with TestClient(create_app(ctr)) as client:
        sid = client.post("/api/sessions", json={"title": "Worker routing QA"}).json()["id"]
        ctr.sessions.add_message(sid, "user", "PRIVATE HISTORY")
        with client.websocket_connect("/ws/chat") as ws:
            assert ws.receive_json()["type"] == "hello"
            ws.send_json({"type": "send", "session_id": sid, "mode": "orchestrator", "content": "Plan a synthetic example"})
            for _ in range(40):
                event = ws.receive_json()
                assert event["type"] != "error", event
                if event["type"] == "final":
                    assert "Synthetic proposal" in event["content"]
                    assert "DeepSeek" in event["content"] or "deepseek-v4-pro" in event["content"]
                    break
            else:
                raise AssertionError("Expected final Orchestrator response")
    assert calls == [
        ("plan", "gemini-api", "gemini-3.5-flash-lite"),
        ("step1-1", "gemini-api", "gemini-3.5-flash-lite"),
        ("step2-1", "deepseek", "deepseek-v4-pro"),
        ("step3-1", "gemini-api", "gemini-3.5-flash-lite"),
    ]


def test_orchestrator_websocket_reports_only_safe_gemini_failure(tmp_path, project_root, monkeypatch, caplog):
    import httpx

    from app.engines import router

    original_engine = router.GeminiApiEngine
    key = "test-key-not-for-logs"
    prompt = "Synthetic task not for logs"
    provider_body = "Provider detail not for logs"
    monkeypatch.setenv("GEMINI_API_KEY", key)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-deepseek")
    requests = []

    def provider(request):
        requests.append(request)
        return httpx.Response(400, json={"error": {"message": f"{provider_body}: {key} {prompt}"}})

    monkeypatch.setattr(
        router, "GeminiApiEngine",
        lambda **kwargs: original_engine(**kwargs, transport=httpx.MockTransport(provider)),
    )
    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains")
    with TestClient(create_app(ctr)) as client:
        sid = client.post("/api/sessions", json={"title": "Gemini diagnostic QA"}).json()["id"]
        with client.websocket_connect("/ws/chat") as ws:
            assert ws.receive_json()["type"] == "hello"
            ws.send_json({"type": "send", "session_id": sid, "mode": "orchestrator", "content": prompt})
            for _ in range(20):
                event = ws.receive_json()
                assert event["type"] != "final"
                if event["type"] == "error":
                    assert event["content"] == "Планирование: ошибка Gemini API (HTTP 400)."
                    assert "error_code" not in event
                    break
            else:
                raise AssertionError("Expected safe diagnostic in the chat")
    assert len(requests) == 1
    assert "code=api_http http_status=400" in caplog.text
    for secret in (key, prompt, provider_body):
        assert secret not in caplog.text
