"""Tests for PR-06: Durable Event Bus (consumer state, retries, DLQ, replay, outbox, retention, lifespan)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.container import AppContainer
from app.main import create_app
from app.runtime.event_bus import EventBus, EventRecord


@pytest.mark.asyncio
async def test_consumer_idempotency_retry_dlq_and_replay(tmp_path: Path) -> None:
    bus = EventBus(tmp_path / "state")
    ok_calls = 0
    flaky_calls = 0
    should_fail = True

    def _ok_consumer(evt: EventRecord) -> None:
        nonlocal ok_calls
        ok_calls += 1
        assert evt.schema_version == 2

    def _flaky_consumer(evt: EventRecord) -> None:
        nonlocal flaky_calls
        flaky_calls += 1
        if should_fail:
            raise RuntimeError("transient downstream error")

    bus.subscribe("order.created", _ok_consumer, consumer_id="c_ok", max_attempts=2)
    bus.subscribe("order.created", _flaky_consumer, consumer_id="c_flaky", max_attempts=2)

    rec = await bus.publish("order.created", {"order_id": "o1"}, source="api", schema_version=2)
    assert rec is not None
    assert ok_calls == 1
    assert flaky_calls == 1

    # Force next_run_at into past and run retry -> hits max_attempts=2 -> moves to DLQ
    with bus._connect() as conn:
        conn.execute("UPDATE event_deliveries SET next_run_at = 0 WHERE consumer_id = 'c_flaky'")
    await bus.process_pending()

    assert ok_calls == 1  # Consumer idempotency: c_ok was NOT invoked again!
    assert flaky_calls == 2

    dlq = bus.list_dlq()
    assert len(dlq) == 1
    assert dlq[0]["consumer_id"] == "c_flaky"
    assert dlq[0]["event_id"] == rec.id

    # Fix downstream and replay DLQ
    should_fail = False
    replayed = await bus.replay_dlq()
    assert replayed == 1
    assert flaky_calls == 3
    assert ok_calls == 1
    assert bus.list_dlq() == []


@pytest.mark.asyncio
async def test_stale_claim_recovery_outbox_and_retention(tmp_path: Path) -> None:
    bus = EventBus(tmp_path / "state")
    seen: list[str] = []
    bus.subscribe("job.done", lambda e: seen.append(e.id), consumer_id="c_job")

    bus.enqueue_outbox("job.done", {"job": "j1"}, source="kanban", dedup_key="obx-1")
    flushed = await bus.flush_outbox()
    assert flushed == 1
    assert len(seen) == 1

    # Simulate stale claimed delivery
    eid = seen[0]
    with bus._connect() as conn:
        conn.execute(
            "UPDATE event_deliveries SET status = 'claimed', attempts = 1, lease_until = ? WHERE event_id = ?",
            (time.time() - 10.0, eid),
        )
    recovered = bus.recover_stale_claims()
    assert recovered == 1
    states = bus.get_delivery_states(eid)
    assert states[0]["status"] == "retry"

    # Retention pruning
    with bus._connect() as conn:
        conn.execute("UPDATE events SET status = 'delivered', created_at = ? WHERE id = ?", (time.time() - 1000.0, eid))
    pruned = bus.prune_old_events(retention_seconds=60.0)
    assert pruned == 1
    assert bus.list_events() == []


def test_event_bus_wired_into_container_and_lifespan(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    assert ctr.event_bus is not None

    app = create_app(ctr, enable_scheduler=True)
    with TestClient(app):
        assert ctr.event_bus._worker_task is not None
        assert not ctr.event_bus._worker_task.done()
    # After lifespan exit, worker task is cleanly stopped
    assert ctr.event_bus._worker_task is None
