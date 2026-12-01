"""Tests for Stage 1 Core Reliability: Health/Ready probes & ProviderCircuitBreaker."""

from __future__ import annotations

from pathlib import Path
from typing import AsyncIterator

import pytest
from fastapi.testclient import TestClient

from app.container import AppContainer
from app.engines.base import EngineEvent, EngineRequest
from app.engines.fallback import FallbackEngine, ProviderCircuitBreaker
from app.main import create_app


def test_health_and_ready_endpoints(tmp_path: Path) -> None:
    code_dir = Path(__file__).resolve().parent.parent
    ctr = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    app = create_app(ctr, enable_scheduler=False)
    with TestClient(app) as client:
        for path in ("/health", "/api/health"):
            res = client.get(path)
            assert res.status_code == 200
            assert res.json()["status"] == "ok"

        for path in ("/ready", "/api/ready"):
            res = client.get(path)
            assert res.status_code == 200
            data = res.json()
            assert data["status"] == "ready"
            assert data["checks"]["vault"]["ok"] is True
            assert data["checks"]["database"]["ok"] is True

        st = client.get("/api/system/status")
        assert st.status_code == 200
        assert st.json()["ready"] is True


class _DummyEngine:
    def __init__(self, events: list[EngineEvent]) -> None:
        self._events = events
        self.calls = 0

    async def stream(self, req: EngineRequest) -> AsyncIterator[EngineEvent]:
        self.calls += 1
        for ev in self._events:
            yield ev


class _DummyRouter:
    def __init__(self, engines: dict[str, _DummyEngine]) -> None:
        self._engines = engines

    def build_engine(self, provider: str, **_kwargs):
        return self._engines[provider]


@pytest.mark.asyncio
async def test_circuit_breaker_skips_failing_primary() -> None:
    cb = ProviderCircuitBreaker(failure_threshold=2, recovery_timeout_sec=60.0)
    primary = _DummyEngine([EngineEvent(type="error", content="HTTP 429 rate limit")])
    backup = _DummyEngine([EngineEvent(type="final", content="ok from backup")])
    router = _DummyRouter({"openai": primary, "gemini": backup})

    fb = FallbackEngine(
        primary_engine=primary,
        primary_provider="openai",
        primary_model="gpt-4o",
        fallback_targets=[("gemini", "gemini-2.5-flash")],
        router=router,  # type: ignore[arg-type]
        circuit_breaker=cb,
    )
    req = EngineRequest(
        brain="Brain Default",
        session_id="s1",
        provider="openai",
        model="gpt-4o",
        system_prompt="You are Jarvis.",
        messages=[{"role": "user", "content": "hi"}],
    )

    # First 2 calls hit primary and fail -> circuit opens
    for _ in range(2):
        evs = [e async for e in fb.stream(req)]
        assert evs[-1].content == "ok from backup"
    assert primary.calls == 2
    assert cb.is_open("openai") is True

    # 3rd call skips primary completely
    evs3 = [e async for e in fb.stream(req)]
    assert evs3[-1].content == "ok from backup"
    assert primary.calls == 2
    assert backup.calls == 3

    cb.record_success("openai")
    assert cb.is_open("openai") is False
