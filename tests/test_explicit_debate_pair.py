"""Explicit debate pairs through HTTP validation and websocket orchestration."""

from __future__ import annotations

from pathlib import Path
from typing import AsyncIterator

import pytest
from fastapi.testclient import TestClient

from app.container import AppContainer
from app.engines.base import EngineEvent, EngineRequest
from app.main import create_app


@pytest.mark.parametrize("failed_round", [None, "d1", "d2", "verdict"])
def test_explicit_debate_pair_reaches_both_models_and_first_arbitrates(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, failed_round,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-gemini")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-openai")
    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains")
    calls: list[tuple[str, str, str]] = []
    router = ctr.engine_router
    original = router.build_engine

    class FakeParticipant:
        async def stream(self, request: EngineRequest) -> AsyncIterator[EngineEvent]:
            assert not request.tools and request.tool_executor is None
            role = request.session_id.rsplit("_", 1)[-1]
            calls.append((role, request.provider, request.model))
            if role == failed_round:
                yield EngineEvent(type="error", content="synthetic model failure")
                return
            text = "Result from " + request.model
            yield EngineEvent(type="text", content=text)
            yield EngineEvent(type="final", content=text)

    def build(provider: str, **kwargs):
        if kwargs.get("run_mode") == "suggest":
            assert kwargs.get("allow_fallback") is False
            assert kwargs.get("model")
            return FakeParticipant()
        assert kwargs.get("run_mode") == "debate", "Unexpected provider call"
        assert kwargs.get("consensus_peer"), "Explicit peer was dropped"
        return original(provider, **kwargs)

    monkeypatch.setattr(router, "build_engine", build)
    left = {"provider": "gemini-api", "model": "gemini-3.5-flash-lite"}
    right = {"provider": "openai", "model": "gpt-4o"}

    with TestClient(create_app(ctr)) as client:
        rejected_sid = client.post("/api/sessions", json={"title": "Rejected pair"}).json()["id"]
        for peer, mode in [
            (left, "debate"),
            ({"provider": "openrouter", "model": "qwen/qwen3.8-flash"}, "debate"),
            (right, "full"),
            ({"provider": "codex-cli", "model": "unsupported"}, "debate"),
            ({"provider": "invalid", "model": "anything"}, "debate"),
        ]:
            response = client.post("/api/chat/send", json={
                "session_id": rejected_sid, "content": "Compare", "mode": mode, **left, "consensus_peer": peer,
            })
            assert response.status_code == 400, response.text
        assert client.get(f"/api/sessions/{rejected_sid}").json()["messages"] == []
        assert calls == []

        for first, second in [(left, right), (right, left)]:
            calls.clear()
            sid = client.post("/api/sessions", json={"title": "Explicit pair"}).json()["id"]
            with client.websocket_connect("/ws/chat") as ws:
                assert ws.receive_json()["type"] == "hello"
                ws.send_json({
                    "type": "send", "session_id": sid, "content": "Compare two options",
                    "mode": "debate", **first, "consensus_peer": second,
                })
                for _ in range(30):
                    ev = ws.receive_json()
                    if ev["type"] == "error":
                        assert failed_round and "synthetic model failure" in ev["content"], ev
                        break
                    if ev["type"] == "final":
                        assert failed_round is None
                        assert ev["content"] == "Result from " + first["model"]
                        break
                else:
                    pytest.fail("No final event")
            expected = [
                ("d1", first["provider"], first["model"]),
                ("d2", second["provider"], second["model"]),
                ("verdict", first["provider"], first["model"]),
            ]
            assert calls == (expected if failed_round is None else expected[:["d1", "d2", "verdict"].index(failed_round) + 1])
