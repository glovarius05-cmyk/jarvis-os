"""Load & latency benchmark separating local backend performance from external LLM latency (PR-15)."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import AsyncIterator

import pytest
from fastapi.testclient import TestClient

from app.container import AppContainer
from app.engines.base import EngineEvent, EngineRequest
from app.main import create_app


class _SimulatedExternalLlmEngine:
    def __init__(self, simulated_ttft_s: float = 0.05) -> None:
        self.simulated_ttft_s = simulated_ttft_s

    async def stream(self, request: EngineRequest) -> AsyncIterator[EngineEvent]:
        await asyncio.sleep(self.simulated_ttft_s)
        yield EngineEvent(type="text", content="ok")
        yield EngineEvent(type="final", content="ok", usage={"input_tokens": 20, "output_tokens": 5})


@pytest.mark.asyncio
async def test_load_benchmark_local_vs_llm_latency(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    app = create_app(ctr, enable_scheduler=False)

    # 1. Measure local HTTP /health & /ready throughput (50 requests)
    t0 = time.perf_counter()
    with TestClient(app) as client:
        for _ in range(50):
            assert client.get("/health").status_code == 200
    local_http_ms = ((time.perf_counter() - t0) * 1000.0) / 50.0
    assert local_http_ms < 50.0  # local health endpoint should average <50ms

    # 2. Measure local Kanban + Usage reservation throughput (30 ops)
    t1 = time.perf_counter()
    for i in range(30):
        t = ctr.kanban.create_task(brain="Brain Default", title=f"Bench {i}")
        claimed = ctr.kanban.claim_next("Brain Default", worker_id="bench")
        assert claimed is not None and claimed.id == t.id
        ok, _, rid = ctr.usage.reserve_budget(
            estimated_cost_usd=0.001,
            brain="Brain Default",
            provider="local-llama",
            model="llama3.1:8b",
        )
        assert ok is True
        ctr.usage.reconcile_reservation(rid, input_tokens=10, output_tokens=5, actual_cost_usd=0.0)
    local_db_ms = ((time.perf_counter() - t1) * 1000.0) / 30.0
    assert local_db_ms < 100.0

    # 3. Separately measure simulated external LLM provider latency
    ctr.engine_router._engine_override = _SimulatedExternalLlmEngine(simulated_ttft_s=0.05)
    eng = ctr.engine_router.build_engine("openrouter", brain="Brain Default", model="gpt-4o")
    req = EngineRequest(
        session_id="bench-llm",
        brain="Brain Default",
        system_prompt="sys",
        messages=[{"role": "user", "content": "hi"}],
        provider="openrouter",
        model="gpt-4o",
    )
    t2 = time.perf_counter()
    events = [ev async for ev in eng.stream(req)]
    llm_ms = (time.perf_counter() - t2) * 1000.0
    assert any(e.type == "final" for e in events)
    assert llm_ms >= 45.0
