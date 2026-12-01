"""Tests for PR-08 AI Budget Controller in UsageStore."""

from __future__ import annotations

from pathlib import Path

from app.runtime.usage import UsageStore


def test_budget_controller_daily_and_monthly_limits(tmp_path: Path) -> None:
    store = UsageStore(tmp_path / "state")

    # No limits by default
    ok, _ = store.check_budget(estimated_cost_usd=10.0)
    assert ok is True

    store.set_budget_limits(daily_limit_usd=1.0, monthly_limit_usd=5.0)
    assert store.get_budget_limits() == {"daily_limit_usd": 1.0, "monthly_limit_usd": 5.0}

    store.record(
        brain="Brain Default",
        source="chat",
        provider="openai",
        model="gpt-4o",
        input_tokens=1000,
        output_tokens=500,
        cost_usd=0.80,
    )
    ok_under, _ = store.check_budget(estimated_cost_usd=0.10)
    assert ok_under is True

    ok_over, reason = store.check_budget(estimated_cost_usd=0.30)
    assert ok_over is False
    assert "Daily AI budget limit exceeded" in reason
