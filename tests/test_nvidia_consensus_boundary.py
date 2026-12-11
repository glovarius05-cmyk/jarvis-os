from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.container import AppContainer
from app.engines.api_engine import OpenAICompatEngine
from app.engines.data_boundary import NVIDIA_CONSENSUS_MODELS, PUBLIC_TEXT_ONLY_PROMPT
from app.main import create_app


@pytest.mark.parametrize("nvidia_first", [True, False])
@pytest.mark.parametrize("nvidia_model", sorted(NVIDIA_CONSENSUS_MODELS))
def test_nvidia_consensus_wire_has_no_private_context(tmp_path, project_root, monkeypatch, nvidia_first, nvidia_model):
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-router")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-gemini")
    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains")
    payloads = []
    router = ctr.engine_router
    original = router.build_engine
    nvidia = {"provider": "openrouter", "model": nvidia_model}
    other = {"provider": "gemini-api", "model": "gemini-3.8-flash"}
    left, right = (nvidia, other) if nvidia_first else (other, nvidia)

    def respond(req):
        payloads.append(json.loads(req.content))
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"Synthetic result"}}]}\n\ndata: [DONE]\n\n')

    def build(provider, **kwargs):
        if kwargs.get("run_mode") == "suggest":
            assert kwargs["allow_fallback"] is False
            return OpenAICompatEngine(provider_id=provider, base_url="https://mock.invalid", transport=httpx.MockTransport(respond))
        return original(provider, **kwargs)

    async def forbidden(*args, **kwargs):
        pytest.fail("Consensus unexpectedly tried to discover integrations")

    monkeypatch.setattr(router, "build_engine", build)
    monkeypatch.setattr(ctr.hub, "discover_schemas", forbidden)
    with TestClient(create_app(ctr)) as client:
        sid = client.post("/api/sessions", json={"title": "QA"}).json()["id"]
        ctr.sessions.add_message(sid, "user", "PRIVATE PREVIOUS TEXT")
        body = {"session_id": sid, "content": "Compare public ideas", "mode": "consensus", **left, "consensus_peer": right}
        for invalid in (
            body,
            {**body, "public_text_only": True, "content": "--- Прикрепленный файл: private.txt"},
            {**body, "mode": "debate", "public_text_only": True},
            {**body, "public_text_only": True, **other, "consensus_peer": {"provider": "openrouter", "model": "qwen/qwen3.8-flash"}},
            {**body, "public_text_only": True, **other, "consensus_peer": {"provider": "openrouter", "model": "unknown/free:free"}},
        ):
            assert client.post("/api/chat/send", json=invalid).status_code == 400
        assert payloads == []
        with client.websocket_connect("/ws/chat") as ws:
            assert ws.receive_json()["type"] == "hello"
            ws.send_json({"type": "send", **body, "public_text_only": True})
            for _ in range(30):
                event = ws.receive_json()
                assert event["type"] != "error", event
                if event["type"] == "final":
                    assert event["content"] == "Synthetic result"
                    break
            else:
                pytest.fail("missing final result")
    assert len(payloads) == 3
    for payload in payloads:
        assert "tools" not in payload
        assert "PRIVATE PREVIOUS TEXT" not in json.dumps(payload)
    for payload in payloads[:2]:
        assert payload["messages"] == [
            {"role": "system", "content": PUBLIC_TEXT_ONLY_PROMPT},
            {"role": "user", "content": "Compare public ideas"},
        ]
    assert payloads[2]["model"] == left["model"]
    assert "Synthetic result" in payloads[2]["messages"][-1]["content"]
