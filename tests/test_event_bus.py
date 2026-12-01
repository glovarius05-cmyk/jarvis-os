"""Tests for PR-12 Persisted Event Bus."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.runtime.event_bus import EventBus, EventRecord


@pytest.mark.asyncio
async def test_event_bus_publish_dedup_and_routing(tmp_path: Path) -> None:
    bus = EventBus(tmp_path / "state")
    received: list[str] = []

    def _on_task(evt: EventRecord) -> None:
        received.append(f"task:{evt.payload.get('id')}")

    async def _on_all(evt: EventRecord) -> None:
        received.append(f"all:{evt.event_type}")

    bus.subscribe("task.completed", _on_task)
    bus.subscribe("*", _on_all)

    r1 = await bus.publish("task.completed", {"id": "t1"}, source="kanban", dedup_key="k1")
    assert r1 is not None
    assert r1.status == "delivered"
    assert received == ["task:t1", "all:task.completed"]

    # Duplicate dedup_key is ignored
    r_dup = await bus.publish("task.completed", {"id": "t1"}, source="kanban", dedup_key="k1")
    assert r_dup is None
    assert len(received) == 2

    events = bus.list_events(event_type="task.completed")
    assert len(events) == 1
    assert events[0]["status"] == "delivered"
