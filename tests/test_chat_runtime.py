"""Tests for server-owned ChatRuntime (F5 resilience, coalescing, cancellation) and /ws/chat."""

from __future__ import annotations

import asyncio
from collections import deque
from pathlib import Path
from typing import AsyncIterator

import pytest
from fastapi.testclient import TestClient

from app.container import AppContainer
from app.engines.base import EngineEvent, EngineRequest
from app.main import create_app
from app.runtime.chat_runtime import coalesce_event


class _SlowFakeEngine:
    """Streams deterministic chunks with small delays to test disconnect survival and stop."""

    def __init__(self, chunks: list[str], delay: float = 0.02) -> None:
        self._chunks = chunks
        self._delay = delay

    async def stream(self, request: EngineRequest) -> AsyncIterator[EngineEvent]:
        acc = []
        for chunk in self._chunks:
            if request.cancel_event and request.cancel_event.is_set():
                break
            await asyncio.sleep(self._delay)
            acc.append(chunk)
            yield EngineEvent(type="text", content=chunk, provider=request.provider, model=request.model)
        yield EngineEvent(type="final", content="".join(acc), provider=request.provider, model=request.model)


def test_coalesce_event_merges_adjacent_streams() -> None:
    q: deque[dict] = deque()
    coalesce_event(q, {"type": "stream", "session_id": "s1", "provider": "p", "model": "m", "content": "Hel"})
    coalesce_event(q, {"type": "stream", "session_id": "s1", "provider": "p", "model": "m", "content": "lo!"})
    coalesce_event(q, {"type": "final", "session_id": "s1", "content": "Hello!"})
    assert len(q) == 2
    assert q[0]["content"] == "Hello!"
    assert q[1]["type"] == "final"


@pytest.mark.asyncio
async def test_chat_runtime_survives_client_disconnect_and_persists(tmp_path: Path, project_root: Path) -> None:
    ctr = AppContainer.build(
        code_dir=project_root,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        engine_override=_SlowFakeEngine(["Привет, ", "я ", "Джарвис!"], delay=0.02),
    )
    session = ctr.sessions.create_session(brain="Brain Default", title="New chat")
    received: list[dict] = []

    async def writer(ev: dict) -> None:
        received.append(ev)

    ctr.chat_runtime.add_client("tab1", writer)
    ctr.chat_runtime.start_turn(session_id=session.id, provider="local-llama", user_text="Поздоровайся")

    # Simulate browser tab closing / F5 mid-stream
    await asyncio.sleep(0.03)
    ctr.chat_runtime.remove_client("tab1")

    # Turn MUST still complete and persist to SQLite
    await ctr.chat_runtime.wait_turn(session.id, timeout=5.0)
    msgs = ctr.sessions.list_messages(session.id)
    assert len(msgs) == 2
    assert msgs[0].role == "user"
    assert msgs[1].role == "assistant"
    assert msgs[1].content == "Привет, я Джарвис!"

    # Session auto-titled from first message
    refreshed = ctr.sessions.get_session(session.id)
    assert refreshed is not None
    assert refreshed.title == "Поздоровайся"


@pytest.mark.asyncio
async def test_chat_runtime_stop_cancels_in_flight_turn(tmp_path: Path, project_root: Path) -> None:
    ctr = AppContainer.build(
        code_dir=project_root,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        engine_override=_SlowFakeEngine(["a", "b", "c", "d", "e", "f"], delay=0.05),
    )
    session = ctr.sessions.create_session(brain="Brain Default", title="Cancel test")
    ctr.chat_runtime.start_turn(session_id=session.id, provider="local-llama", user_text="Long answer")

    await asyncio.sleep(0.07)
    assert ctr.chat_runtime.stop_turn(session.id) is True
    await ctr.chat_runtime.wait_turn(session.id, timeout=5.0)

    msgs = ctr.sessions.list_messages(session.id)
    assert len(msgs) == 2
    assert msgs[1].meta.get("cancelled") is True
    assert len(msgs[1].content) < 6


def test_websocket_chat_end_to_end_and_providers_endpoint(tmp_path: Path, project_root: Path) -> None:
    ctr = AppContainer.build(
        code_dir=project_root,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        engine_override=_SlowFakeEngine(["Hello ", "world!"], delay=0.005),
    )
    app = create_app(ctr)

    with TestClient(app) as tc:
        # Settings requests the complete catalog; chat pickers get connected models.
        prov_resp = tc.get("/api/models/providers?catalog=true")
        assert prov_resp.status_code == 200
        ids = {p["id"] for p in prov_resp.json()["providers"]}
        assert {"openrouter", "local-llama", "gemini-api", "codex-cli", "antigravity-cli"} <= ids
        selectable = tc.get("/api/models/providers")
        assert selectable.status_code == 200
        assert all(p["ready"] and p["models"] for p in selectable.json()["providers"])
        assert {p["id"] for p in selectable.json()["providers"]} <= ids

        assert "deepseek" not in {p["id"] for p in selectable.json()["providers"]}
        before_model = selectable.json()["model"]
        ctr.settings.update({"deepseek_api_key": "synthetic-deepseek-test-key"})
        connected = tc.get("/api/models/providers")
        assert connected.status_code == 200
        assert connected.json()["model"] == before_model
        deepseek = next(p for p in connected.json()["providers"] if p["id"] == "deepseek")
        assert deepseek["models"] == ["deepseek-flash", "deepseek-v4-pro"]
        assert "synthetic-deepseek-test-key" not in connected.text

        sess = tc.post("/api/sessions", json={"title": "WS Session"}).json()
        sid = sess["id"]

        with tc.websocket_connect("/ws/chat") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello"

            ws.send_json({"type": "send", "session_id": sid, "content": "Say hello", "provider": "local-llama"})
            seen_types: list[str] = []
            final_ev: dict | None = None
            for _ in range(10):
                ev = ws.receive_json()
                seen_types.append(ev["type"])
                if ev["type"] == "final":
                    final_ev = ev
                    break

            assert "turn_start" in seen_types
            assert "stream" in seen_types
            assert final_ev is not None
            assert final_ev["content"] == "Hello world!"

        # Verify persisted in SQLite
        history = tc.get(f"/api/sessions/{sid}").json()["messages"]
        assert len(history) == 2
        assert history[1]["content"] == "Hello world!"


@pytest.mark.asyncio
async def test_chat_runtime_never_saves_empty_assistant_bubble(tmp_path: Path, project_root: Path) -> None:
    class _EmptyAfterToolEngine:
        async def stream(self, request: EngineRequest) -> AsyncIterator[EngineEvent]:
            yield EngineEvent(type="tool_call", tool_name="composio_gmail", tool_args={"action": "trash"})
            yield EngineEvent(type="tool_result", tool_name="composio_gmail", content="Письмо m1 перемещено в корзину.")
            yield EngineEvent(type="final", content="", provider=request.provider, model=request.model)

    class _PureEmptyEngine:
        async def stream(self, request: EngineRequest) -> AsyncIterator[EngineEvent]:
            yield EngineEvent(type="final", content="", provider=request.provider, model=request.model)

    # 1. Tools ran, model emitted empty final text -> fallback summarizes tool results
    ctr1 = AppContainer.build(
        code_dir=project_root,
        state_dir=tmp_path / "st1",
        brains_dir=tmp_path / "br1",
        engine_override=_EmptyAfterToolEngine(),
    )
    s1 = ctr1.sessions.create_session(brain="Brain Default", title="Tool fallback")
    ctr1.chat_runtime.start_turn(session_id=s1.id, provider="local-llama", user_text="Удали письмо")
    await ctr1.chat_runtime.wait_turn(s1.id, timeout=5.0)
    msgs1 = ctr1.sessions.list_messages(s1.id)
    assert len(msgs1) == 2
    assert "composio_gmail" in msgs1[1].content
    assert "перемещено в корзину" in msgs1[1].content
    assert msgs1[1].meta.get("empty_answer_fallback") is True

    # 2. Pure empty output with no tools -> emits error event, never saves empty assistant bubble
    ctr2 = AppContainer.build(
        code_dir=project_root,
        state_dir=tmp_path / "st2",
        brains_dir=tmp_path / "br2",
        engine_override=_PureEmptyEngine(),
    )
    s2 = ctr2.sessions.create_session(brain="Brain Default", title="Empty error")
    published: list[dict] = []

    async def _cap(ev: dict) -> None:
        published.append(ev)

    ctr2.chat_runtime.add_client("c1", _cap)
    ctr2.chat_runtime.start_turn(session_id=s2.id, provider="local-llama", user_text="Удали письмо")
    await ctr2.chat_runtime.wait_turn(s2.id, timeout=5.0)
    msgs2 = ctr2.sessions.list_messages(s2.id)
    assert len(msgs2) == 1  # only user message, no blank assistant message
    assert any(ev.get("type") == "error" for ev in published)



def test_explicit_consensus_pair_reaches_both_models_and_first_arbitrates(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-gemini")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-openai")
    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains")
    calls: list[tuple[str, str, str]] = []
    router = ctr.engine_router
    original = router.build_engine

    class FakeParticipant:
        async def stream(self, request: EngineRequest) -> AsyncIterator[EngineEvent]:
            role = request.session_id.rsplit("_", 1)[-1]
            calls.append((role, request.provider, request.model))
            text = "Result from " + request.model
            yield EngineEvent(type="text", content=text)
            yield EngineEvent(type="final", content=text)

    def build(provider: str, **kwargs):
        if kwargs.get("run_mode") == "suggest":
            assert kwargs.get("allow_fallback") is False
            assert kwargs.get("model")
            return FakeParticipant()
        assert kwargs.get("run_mode") == "consensus", "Unexpected provider call"
        assert kwargs.get("consensus_peer"), "Explicit peer was dropped"
        return original(provider, **kwargs)

    monkeypatch.setattr(router, "build_engine", build)
    left = {"provider": "gemini-api", "model": "gemini-3.5-flash-lite"}
    right = {"provider": "openai", "model": "gpt-4o"}

    with TestClient(create_app(ctr)) as client:
        rejected_sid = client.post("/api/sessions", json={"title": "Rejected pair"}).json()["id"]
        for peer, mode in [
            (left, "consensus"),
            ({"provider": "openrouter", "model": "qwen/qwen3.8-flash"}, "consensus"),
            (right, "full"),
            ({"provider": "codex-cli", "model": "gpt-6-luna"}, "consensus"),
            ({"provider": "invalid", "model": "anything"}, "consensus"),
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
                    "mode": "consensus", **first, "consensus_peer": second,
                })
                for _ in range(30):
                    ev = ws.receive_json()
                    if ev["type"] == "error":
                        pytest.fail(ev["content"])
                    if ev["type"] == "final":
                        assert ev["content"] == "Result from " + first["model"]
                        break
                else:
                    pytest.fail("No final event")
            assert set(calls[:2]) == {
                ("c1", first["provider"], first["model"]),
                ("c2", second["provider"], second["model"]),
            }
            assert calls[2:] == [("arbiter", first["provider"], first["model"])]
