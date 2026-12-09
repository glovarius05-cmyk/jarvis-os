from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.container import AppContainer
from app.engines.api_engine import OpenAICompatEngine
from app.engines.base import EngineEvent, EngineRequest
from app.engines.consensus import ConsensusEngine
from app.engines.data_boundary import PUBLIC_TEXT_ONLY_PROMPT
from app.main import create_app

_PRIVATE = "SYNTHETIC_PRIVATE_FIXTURE_NEVER_SEND"
_PUBLIC = "Explain how seasons work"


def request(provider: str, model: str) -> EngineRequest:
    return EngineRequest(
        session_id="test",
        brain=_PRIVATE,
        system_prompt=f"Memory: {_PRIVATE}",
        messages=[
            {"role": "user", "content": _PRIVATE},
            {"role": "assistant", "content": _PRIVATE},
            {"role": "tool", "content": _PRIVATE},
            {"role": "user", "content": _PUBLIC},
        ],
        provider=provider,
        model=model,
        tools=[{"name": "gmail_read", "description": _PRIVATE}],
        tool_executor=AsyncMock(return_value=_PRIVATE),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider", "model"),
    [("openrouter", "qwen/qwen3.8-flash"), ("openrouter", "nvidia/nemotron-3.5-lightning:free"),
     ("openrouter", "openrouter/auto"), ("dashscope", "qwen3.8-flash")],
)
async def test_http_body_contains_only_explicit_public_text(provider, model):
    captured = []

    def mock_wire(req):
        captured.append(json.loads(req.content))
        chunks = [
            {"choices": [{"delta": {"content": "A mock answer."}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "x",
                "function": {"name": "gmail_read", "arguments": "{}"}}]}}]},
        ]
        return httpx.Response(200, text="".join(f"data: {json.dumps(item)}\n\n" for item in chunks) + "data: [DONE]\n\n")

    engine = OpenAICompatEngine(provider_id=provider, base_url="https://mock.local/v1", transport=httpx.MockTransport(mock_wire))
    req = request(provider, model)
    events = [event async for event in engine.stream(req)]
    assert [event.type for event in events] == ["error"]
    assert not captured

    for attachment in (
        "--- Прикрепленный файл: test.txt (10 B) ---\n" + _PRIVATE,
        "[Файл test.txt (uploads/2026-12-09/test.txt)]:\n" + _PRIVATE,
        "[Вложение test.pdf: uploads/2026-12-09/test.pdf]",
        "See /api/brain/raw?path=private",
    ):
        events = [event async for event in engine.stream(replace(req, public_chat_text=attachment))]
        assert [event.type for event in events] == ["error"]
        assert not captured

    events = [event async for event in engine.stream(replace(req, public_chat_text=_PUBLIC))]
    assert events[-1].type == "final"
    assert captured == [{"model": model, "stream": True, "messages": [
        {"role": "system", "content": PUBLIC_TEXT_ONLY_PROMPT},
        {"role": "user", "content": _PUBLIC},
    ]}]
    req.tool_executor.assert_not_awaited()  # type: ignore[union-attr]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["consensus", "debate"])
async def test_consensus_refuses_before_building_either_participant(mode):
    class NoNetwork:
        def build_engine(self, *_args, **_kwargs):
            pytest.fail("An engine must not be constructed for a disallowed pair")

    engine = ConsensusEngine(
        primary_provider="openai", primary_model="gpt-4o",
        secondary_provider="openrouter", secondary_model="qwen/qwen3.8-flash",
        router=NoNetwork(), mode=mode,
    )
    events = [event async for event in engine.stream(request("openai", "gpt-4o"))]
    assert [event.type for event in events] == ["error"]


def test_web_and_rest_do_not_grant_unmarked_turns_public_access(tmp_path: Path, project_root: Path):
    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains",
                             force_login=False)
    with TestClient(create_app(ctr, enable_scheduler=False)) as client:
        sid = client.post("/api/sessions", json={"title": "Protected"}).json()["id"]
        data = {"session_id": sid, "content": _PRIVATE, "provider": "openrouter", "model": "qwen/qwen3.8-flash"}
        for extra in [{}, {"public_text_only": True, "content": "--- Прикрепленный файл: note ---"},
                      {"public_text_only": True, "mode": "consensus"}, {"public_text_only": "true"}]:
            assert client.post("/api/chat/send", json={**data, **extra}).status_code in {400, 422}
        with client.websocket_connect("/ws/chat") as ws:
            assert ws.receive_json()["type"] == "hello"
            ws.send_json({"type": "send", "public_text_only": "true", **data})
            assert ws.receive_json()["type"] == "error"
        assert client.get(f"/api/sessions/{sid}").json()["messages"] == []


def test_interactive_text_only_turn_does_not_load_private_context(tmp_path, project_root, monkeypatch):
    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains",
                             force_login=False)
    captured = []

    class FakeEngine:
        async def stream(self, req):
            captured.append(req)
            yield EngineEvent(type="final", content="Mock reply", provider=req.provider, model=req.model)

    monkeypatch.setattr(ctr.engine_router, "build_engine", lambda *_, **__: FakeEngine())
    monkeypatch.setattr(ctr.hub, "discover_schemas", AsyncMock(side_effect=AssertionError("No tools allowed")))
    with TestClient(create_app(ctr, enable_scheduler=False)) as client:
        sid = client.post("/api/sessions", json={"title": "Protected"}).json()["id"]
        ctr.sessions.add_message(sid, "assistant", _PRIVATE)
        with client.websocket_connect("/ws/chat") as ws:
            assert ws.receive_json()["type"] == "hello"
            ws.send_json({
                "type": "send", "session_id": sid, "content": _PUBLIC, "public_text_only": True,
                "provider": "openrouter", "model": "qwen/qwen3.8-flash",
            })
            for _ in range(20):
                ev = ws.receive_json()
                assert ev["type"] != "error", ev
                if ev["type"] == "final":
                    break
            else:
                pytest.fail("No final event")
    assert len(captured) == 1
    req = captured[0]
    assert req.public_chat_text == _PUBLIC
    assert req.messages == [{"role": "user", "content": _PUBLIC}]
    assert not req.tools and req.tool_executor is None
    ctr.hub.discover_schemas.assert_not_awaited()
