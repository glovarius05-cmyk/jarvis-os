"""Tests for PR-04 Durable Job Queue extensions in KanbanRuntime."""

from __future__ import annotations

import time
from pathlib import Path

from app.container import AppContainer


def test_durable_queue_heartbeat_pause_resume_checkpoint_and_dlq(tmp_path: Path) -> None:
    code_dir = Path(__file__).resolve().parent.parent
    ctr = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    kb = ctr.kanban

    t1 = kb.create_task(brain="Brain Default", title="Job 1", description="Test durable queue")
    assert t1.status == "ready"

    # Pause prevents claiming; resume restores
    paused = kb.pause_task(t1.id)
    assert paused.status == "paused"
    assert kb.claim_next("Brain Default") is None

    resumed = kb.resume_task(t1.id)
    assert resumed.status == "ready"

    claimed = kb.claim_next("Brain Default")
    assert claimed is not None
    assert claimed.id == t1.id
    assert claimed.status == "running"
    assert claimed.attempts == 1

    # Heartbeat extends lease
    assert kb.heartbeat(t1.id, extend_seconds=60.0) is True

    # Checkpoint persists across reload
    kb.save_checkpoint(t1.id, {"stage": "worker", "step": 2})
    assert kb.get_checkpoint(t1.id) == {"stage": "worker", "step": 2}

    # Simulate expired lease at max_attempts -> moves to blocked (dead-letter)
    with kb._connect() as conn:
        conn.execute(
            "UPDATE tasks SET lease_until = ?, attempts = 3, max_attempts = 3 WHERE id = ?",
            (time.time() - 10.0, t1.id),
        )
    assert kb.claim_next("Brain Default") is None
    dlq_task = kb.get_task(t1.id)
    assert dlq_task is not None
    assert dlq_task.status == "blocked"
    assert "dead-letter" in dlq_task.block_reason
