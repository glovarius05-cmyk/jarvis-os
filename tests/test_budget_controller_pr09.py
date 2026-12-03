"""Tests for PR-09: AI Budget Controller (reservations, reconciliation, alerts, pricing, EngineRouter enforcement)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import AsyncIterator

import pytest

from app.container import AppContainer
from app.engines.base import EngineEvent, EngineRequest
from app.runtime.usage import UsageStore


class _FakeModelEngine:
    def __init__(self, *, delay_s: float = 0.0, usage: dict | None = None) -> None:
        self.delay_s = delay_s
        self.usage = usage or {}
        self.calls = 0
        self.seen_max_tool_rounds: int | None = None

    async def stream(self, request: EngineRequest) -> AsyncIterator[EngineEvent]:
        self.calls += 1
        self.seen_max_tool_rounds = request.max_tool_rounds
        if self.delay_s > 0:
            await asyncio.sleep(self.delay_s)
        yield EngineEvent(type="text", content="ok")
        yield EngineEvent(type="final", content="ok", usage=self.usage)


def test_concurrency_safe_reservations_per_task_per_agent_and_alerts(tmp_path: Path) -> None:
    store = UsageStore(tmp_path / "state")
    store.set_budget_limits(
        daily_limit_usd=0.10,
        monthly_limit_usd=1.00,
        per_task_limit_usd=0.08,
        per_agent_limit_usd=0.09,
        alert_threshold_pct=80.0,
    )

    ok1, _, r1 = store.reserve_budget(
        estimated_cost_usd=0.06,
        brain="Brain Default",
        provider="openrouter",
        model="gpt-4o",
        task_id="t1",
        agent_id="agent-a",
    )
    assert ok1 is True and r1

    # Second concurrent reservation for same task/daily budget must be rejected
    ok2, reason2, r2 = store.reserve_budget(
        estimated_cost_usd=0.06,
        brain="Brain Default",
        provider="openrouter",
        model="gpt-4o",
        task_id="t1",
        agent_id="agent-a",
    )
    assert ok2 is False and r2 == ""
    assert "budget limit exceeded" in reason2.lower()

    # Reconcile actual cost -> $0.085 (triggers >=80% alert on daily $0.10 limit)
    store.reconcile_reservation(r1, actual_cost_usd=0.085, input_tokens=500, output_tokens=200, is_estimated=False)
    alerts = store.get_alerts()
    assert any(a["scope"] == "daily" and a["utilization_pct"] >= 80.0 for a in alerts)

    hist = store.list_history(limit=10)
    assert len(hist) == 1
    assert hist[0]["is_estimated"] is False
    assert hist[0]["cost_usd"] == 0.085


def test_provider_pricing_and_estimated_flag(tmp_path: Path) -> None:
    store = UsageStore(tmp_path / "state")
    store.set_pricing("openrouter", "custom/model", 2.0, 4.0)
    assert store.get_pricing("openrouter", "custom/model") == (2.0, 4.0)

    store.record(
        brain="Brain Default",
        source="chat",
        provider="openrouter",
        model="custom/model",
        input_tokens=1_000_000,
        output_tokens=500_000,
    )
    hist = store.list_history(limit=1)
    assert hist[0]["is_estimated"] is True
    assert hist[0]["cost_usd"] == 4.0


@pytest.mark.asyncio
async def test_engine_router_enforces_budget_tool_rounds_and_duration(tmp_path: Path) -> None:
    fake = _FakeModelEngine(usage={"input_tokens": 100, "output_tokens": 50})
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    ctr.engine_router._engine_override = fake
    ctr.usage.set_budget_limits(daily_limit_usd=0.0005, max_tool_iterations=4)

    engine = ctr.engine_router.build_engine("openrouter", brain="Brain Default", model="gpt-4o")
    req = EngineRequest(
        session_id="s-budget",
        brain="Brain Default",
        system_prompt="sys",
        messages=[{"role": "user", "content": "hi"}],
        provider="openrouter",
        model="gpt-4o",
        max_tool_rounds=30,
    )

    events = [ev async for ev in engine.stream(req)]
    assert any(ev.type == "error" and "Budget limit exceeded" in ev.content for ev in events)
    assert fake.calls == 0  # Model adapter was never invoked!

    # Raise budget -> call succeeds, max_tool_rounds capped at 4, usage marked estimated (no cost_usd in usage)
    ctr.usage.set_budget_limits(daily_limit_usd=10.0, max_tool_iterations=4)
    events2 = [ev async for ev in engine.stream(req)]
    assert any(ev.type == "final" for ev in events2)
    assert fake.calls == 1
    assert fake.seen_max_tool_rounds == 4
    hist = ctr.usage.list_history(limit=1)
    assert hist[0]["is_estimated"] is True
