"""Regression tests for the explicit subscription-backed Luna voice mode."""
from pathlib import Path

from fastapi.testclient import TestClient

from app.container import AppContainer
from app.engines.base import EngineEvent, EngineRequest
from app.engines.cli_adapters import CodexCliEngine
from app.main import create_app


class RecordingEngine:
    def __init__(self):
        self.requests = []

    async def stream(self, request):
        self.requests.append(request)
        if "simulate provider error" in request.messages[-1]["content"]:
            yield EngineEvent(type="error", content="internal error detail", provider=request.provider, model=request.model)
            return
        yield EngineEvent(
            type="final",
            content="Dzień dobry!\nJARVIS_ASK_MAIN: Run an action.\nJARVIS_UI: open_page tasks",
            provider=request.provider,
            model=request.model,
        )


def test_luna_selection_is_pinned_private_and_has_no_delegation(tmp_path, project_root):
    engine = RecordingEngine()
    c = AppContainer.build(
        code_dir=project_root, state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains", engine_override=engine,
    )
    c.settings.update({"model": {"aux_provider": "gemini-api", "aux_model": "gemini-3.5-flash-lite"}})
    with TestClient(create_app(c, enable_scheduler=False)) as client:
        first = client.post("/api/voice/turn", json={
            "voice_model": "luna", "transcript": "Pierwsza próba", "session_id": "luna-one", "language": "pl",
        })
        assert first.status_code == 200, first.text
        result = first.json()
        assert (result["provider"], result["model"], result["reply"]) == ("codex-cli", "gpt-6-luna", "Dzień dobry!")
        assert result["delegated_request"] == result["delegated_session_id"] == result["ui_action"] == ""
        assert "JARVIS_" not in result["raw_text"]
        assert engine.requests[0].brain == ""
        assert engine.requests[0].tools == []
        assert engine.requests[0].tool_executor is None
        assert "Odpowiadaj użytkownikowi po polsku" in engine.requests[0].system_prompt

        for msg, sid in (("druga próba", "luna-one"), ("osobna rozmowa", "luna-two")):
            assert client.post("/api/voice/turn", json={
                "voice_model": "luna", "transcript": msg, "session_id": sid,
            }).status_code == 200
        assert len(engine.requests[1].messages) == 3
        assert engine.requests[2].messages == [{"role": "user", "content": "osobna rozmowa"}]
        bad = client.post("/api/voice/turn", json={"voice_model": "qwen", "transcript": "hi", "session_id": "bad"})
        assert bad.status_code == 422
        err = client.post("/api/voice/turn", json={
            "voice_model": "luna", "transcript": "simulate provider error", "session_id": "luna-one",
        })
        assert err.status_code == 503
        assert "internal error detail" not in err.text
        assert len(engine.requests) == 4  # no fallback/retry via another provider
    assert c.settings.load()["model"]["aux_provider"] == "gemini-api"


def test_luna_cli_flags_remove_shell_mcp_and_integration_secrets(monkeypatch, tmp_path):
    monkeypatch.setenv("JARVIS_HUB_TOKEN", "synthetic-private")
    monkeypatch.setenv("GMAIL_OAUTH_SECRET", "synthetic-private")
    monkeypatch.setenv("CODEX_HOME", "/some/auth-only-codex-home")
    engine = CodexCliEngine(binary="codex", hub_url="", hub_token="", cwd=tmp_path, conversation_only=True)
    req = EngineRequest(session_id="test", brain="", system_prompt="Conversation", messages=[],
                        provider="codex-cli", model="gpt-6-luna")
    cmd = engine._build_command("- test", req, Path("/tmp/not-used.json"))
    assert cmd[-2:] == ["--", "- test"]
    assert "--ignore-user-config" in cmd and "--ephemeral" in cmd and "read-only" in cmd
    assert "features.shell_tool=false" in cmd and "mcp_servers={}" in cmd
    assert "features.apps=false" in cmd
    assert not any("mcp_servers.jarvis." in arg for arg in cmd)
    env = engine._build_env(req, Path("/tmp/not-used.json"))
    assert env["CODEX_HOME"] == "/some/auth-only-codex-home"
    assert "JARVIS_HUB_TOKEN" not in env and "GMAIL_OAUTH_SECRET" not in env
