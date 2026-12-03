"""Tests for PR-05: Durable Execution Engine (fencing tokens, heartbeat, checkpoints, backoff, ledger)."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import AsyncIterator

import pytest

from app.container import AppContainer
from app.engines.base import EngineEvent, EngineRequest


class _CountingFakeEngine:
    def __init__(self, delay_s: float = 0.0) -> None:
        self.delay_s = delay_s
        self.calls: list[str] = []

    async def stream(self, req: EngineRequest) -> AsyncIterator[EngineEvent]:
        self.calls.append(req.session_id)
        if self.delay_s > 0:
            await asyncio.sleep(self.delay_s)
        if req.session_id.startswith("kanban:qa:"):
            out = '{"pass": true, "reason": "ok"}'
        elif req.session_id.startswith("kanban:spec:"):
            out = "- Criterion 1"
        else:
            out = "Worker completed"
        yield EngineEvent(type="text", content=out)
        yield EngineEvent(type="final", content=out)


def test_atomic_claim_fencing_token_and_stale_worker_rejection(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    kb = ctr.kanban
    t = kb.create_task(brain="Brain Default", title="Fenced Job")

    c1 = kb.claim_next("Brain Default", worker_id="w1", lease_seconds=0.05)
    assert c1 is not None
    assert c1.lease_owner == "w1"
    assert c1.fencing_token == 1

    # Parallel claim while lease is active returns None
    assert kb.claim_next("Brain Default", worker_id="w2") is None

    # Wait for lease to expire; w2 reclaims with fencing_token == 2
    time.sleep(0.08)
    c2 = kb.claim_next("Brain Default", worker_id="w2", lease_seconds=30.0)
    assert c2 is not None
    assert c2.lease_owner == "w2"
    assert c2.fencing_token == 2

    # Stale w1 heartbeat and checkpoint must be rejected
    assert kb.heartbeat(t.id, extend_seconds=30.0, fencing_token=1) is False
    assert kb.save_checkpoint(t.id, {"stage": "stale"}, fencing_token=1) is False

    # Active w2 heartbeat and checkpoint succeed
    assert kb.heartbeat(t.id, extend_seconds=30.0, fencing_token=2) is True
    assert kb.save_checkpoint(t.id, {"stage": "worker"}, fencing_token=2) is True


def test_retry_backoff_and_dead_letter(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    kb = ctr.kanban
    t = kb.create_task(brain="Brain Default", title="Retry Job")

    c1 = kb.claim_next("Brain Default", worker_id="w1")
    assert c1 is not None
    retried = kb.schedule_retry(t.id, reason="temp error", base_backoff_s=5.0, fencing_token=c1.fencing_token)
    assert retried is not None
    assert retried.status == "ready"
    assert retried.next_run_at > time.time()
    # Cannot be claimed before backoff expires
    assert kb.claim_next("Brain Default", worker_id="w1") is None

    # Force next_run_at into past and exhaust max_attempts -> dead-letter ('blocked')
    with kb._connect() as conn:
        conn.execute("UPDATE tasks SET next_run_at = 0, attempts = 3, max_attempts = 3 WHERE id = ?", (t.id,))
    c_final = kb.claim_next("Brain Default", worker_id="w1")
    assert c_final is not None
    dlq = kb.schedule_retry(t.id, reason="fatal", fencing_token=c_final.fencing_token)
    assert dlq is not None
    assert dlq.status == "blocked"
    assert "dead-letter" in dlq.block_reason


@pytest.mark.asyncio
async def test_execute_task_background_heartbeat_checkpoint_recovery_and_cancel(tmp_path: Path) -> None:
    engine = _CountingFakeEngine(delay_s=0.06)
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
        engine_override=engine,
    )
    kb = ctr.kanban

    # 1. Background heartbeat updates heartbeat_at during execution
    t1 = kb.create_task(brain="Brain Default", title="Heartbeat Job")
    done_task = await kb.execute_task(t1.id, worker_id="w-hb", heartbeat_interval_s=0.03)
    assert done_task.status == "done"
    assert done_task.fencing_token >= 1

    # 2. Checkpoint recovery skips specifier & worker when acceptance checkpoint already exists
    engine.calls.clear()
    t2 = kb.create_task(brain="Brain Default", title="Recovery Job")
    with kb._connect() as conn:
        conn.execute("UPDATE tasks SET spec = '- Pre-spec' WHERE id = ?", (t2.id,))
    kb.save_checkpoint(t2.id, {"stage": "acceptance", "spec_done": True, "worker_out": "Recovered output"})
    rec_task = await kb.execute_task(t2.id, worker_id="w-rec")
    assert rec_task.status == "done"
    assert rec_task.result == "Recovered output"
    assert engine.calls == [f"kanban:qa:{t2.id}"]

    # 3. Cancellation transitions task cleanly to 'cancelled'
    slow_engine = _CountingFakeEngine(delay_s=1.0)
    ctr_slow = AppContainer.build(
        state_dir=tmp_path / "state2",
        brains_dir=tmp_path / "brains2",
        force_login=False,
        engine_override=slow_engine,
    )
    t3 = ctr_slow.kanban.create_task(brain="Brain Default", title="Cancel Job")
    run_coro = asyncio.create_task(ctr_slow.kanban.execute_task(t3.id, worker_id="w-cancel"))
    await asyncio.sleep(0.05)
    run_coro.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run_coro
    cancelled = ctr_slow.kanban.get_task(t3.id)
    assert cancelled is not None
    assert cancelled.status == "cancelled"


@pytest.mark.asyncio
async def test_execution_ledger_idempotency_and_reconciliation(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    kb = ctr.kanban
    calls = 0

    async def _send_email() -> dict[str, str]:
        nonlocal calls
        calls += 1
        return {"message_id": "msg_123"}

    # 1. First execution succeeds; second with same idempotency_key returns cached result without re-running
    r1 = await kb.execute_with_ledger(
        idempotency_key="email:task1:step1",
        action_name="gmail_send",
        fn=_send_email,
        task_id="task1",
    )
    assert r1["status"] == "succeeded"
    assert r1["result"] == {"message_id": "msg_123"}
    assert calls == 1

    r2 = await kb.execute_with_ledger(
        idempotency_key="email:task1:step1",
        action_name="gmail_send",
        fn=_send_email,
        task_id="task1",
    )
    assert r2["status"] == "succeeded"
    assert r2["result"] == {"message_id": "msg_123"}
    assert calls == 1  # Never re-executed!

    # 2. Ambiguous failure (TimeoutError) enters reconciliation_required and blocks blind retry
    ambig_calls = 0

    async def _ambiguous_call() -> None:
        nonlocal ambig_calls
        ambig_calls += 1
        raise TimeoutError("Upstream timed out after request dispatch")

    r3 = await kb.execute_with_ledger(
        idempotency_key="stripe:charge:1",
        action_name="stripe_charge",
        fn=_ambiguous_call,
    )
    assert r3["status"] == "reconciliation_required"
    assert ambig_calls == 1

    r4 = await kb.execute_with_ledger(
        idempotency_key="stripe:charge:1",
        action_name="stripe_charge",
        fn=_ambiguous_call,
    )
    assert r4["status"] == "reconciliation_required"
    assert ambig_calls == 1  # No blind retry!
