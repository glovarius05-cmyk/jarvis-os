"""Tests for PR-03: Persistent Approval Center (SQLite state, single-use consumed, args hash, restart recovery)."""

from __future__ import annotations

import asyncio
import sqlite3
import time
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.container import AppContainer
from app.hub.approval import ApprovalManager, compute_canonical_args_hash
from app.main import create_app


@pytest.mark.asyncio
async def test_approval_persists_fields_and_transitions_to_consumed(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    mgr = ApprovalManager(default_timeout_s=10.0, state_dir=state_dir)

    args = {"to": "alice@example.com", "subject": "Report", "count": 2}

    async def _req():
        return await mgr.request_approval(
            session_id="sess-1",
            brain="Brain Default",
            tool_name="gmail_send_draft",
            args=args,
            reason="Confirm sending email",
            channel="web",
            timeout_s=5.0,
            actor_id="owner-1",
            operation_id="op_abc123",
            account_id="acc_gmail_1",
            risk_level="sensitive",
            audit_metadata={"provider": "gmail"},
        )

    task = asyncio.create_task(_req())
    await asyncio.sleep(0.05)

    pending = mgr.list_pending("sess-1")
    assert len(pending) == 1
    item = pending[0]
    aid = item["approval_id"]
    assert item["actor_id"] == "owner-1"
    assert item["operation_id"] == "op_abc123"
    assert item["account_id"] == "acc_gmail_1"
    assert item["risk_level"] == "sensitive"
    assert item["canonical_args_hash"] == compute_canonical_args_hash(args)
    assert item["expires_at"] > item["created_at"]

    resolved = await mgr.resolve(aid, approved=True)
    assert resolved is not None
    assert resolved["status"] == "approved"
    assert resolved["decision"] == "approved"
    assert resolved["resolved_at"] is not None

    approved, reason = await task
    assert approved is True
    assert "approved" in reason

    # Re-read from fresh manager / SQLite: must be 'consumed' and single-use
    mgr2 = ApprovalManager(default_timeout_s=10.0, state_dir=state_dir)
    stored = mgr2.get_approval(aid)
    assert stored is not None
    assert stored["status"] == "consumed"
    assert stored["decision"] == "approved"
    assert stored["canonical_args_hash"] == compute_canonical_args_hash(args)
    assert stored["audit_metadata"] == {"provider": "gmail"}

    # Replay / second consume must fail
    ok2, msg2 = mgr2.consume(aid, args=args)
    assert ok2 is False
    assert "consumed" in msg2.lower()


@pytest.mark.asyncio
async def test_approval_rejects_parameter_tampering(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    mgr = ApprovalManager(default_timeout_s=10.0, state_dir=state_dir)
    orig_args = {"recipient": "alice@example.com", "amount": 10}
    tampered_args = {"recipient": "attacker@example.com", "amount": 10000}

    async def _req():
        return await mgr.request_approval(
            session_id="sess-tamper",
            brain="Brain Default",
            tool_name="stripe_transfer",
            args=orig_args,
            timeout_s=5.0,
        )

    task = asyncio.create_task(_req())
    await asyncio.sleep(0.05)
    aid = mgr.list_pending("sess-tamper")[0]["approval_id"]
    await mgr.resolve(aid, approved=True)
    approved, _ = await task
    assert approved is True

    # Even if status were manually reset to 'approved', tampered args must fail hash check
    with sqlite3.connect(state_dir / "approvals.sqlite3") as conn:
        conn.execute("UPDATE approvals SET status = 'approved' WHERE approval_id = ?", (aid,))

    ok, msg = mgr.consume(aid, args=tampered_args)
    assert ok is False
    assert "mismatch" in msg.lower()


@pytest.mark.asyncio
async def test_approval_restart_recovery_never_auto_executes(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    db_path = state_dir / "approvals.sqlite3"
    mgr1 = ApprovalManager(default_timeout_s=10.0, state_dir=state_dir)
    del mgr1

    # Simulate an un-resolved 'pending' approval left in DB from a crashed process
    now = time.time()
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO approvals(
                approval_id, actor_id, operation_id, account_id, session_id, brain,
                tool_name, args_json, risk_level, canonical_args_hash, reason, channel,
                created_at, expires_at, resolved_at, decision, status, audit_metadata_json
            ) VALUES (?, 'owner', 'op_crash', 'acc1', 's-crash', 'Brain Default',
                      'gmail_send_draft', '{}', 'sensitive', 'abc', 'crash test', 'web',
                      ?, ?, NULL, '', 'pending', '{}')
            """,
            ("apr_crash001", now - 5.0, now + 60.0),
        )

    # New instance on restart must expire stale pending approvals and never execute them
    mgr2 = ApprovalManager(default_timeout_s=10.0, state_dir=state_dir)
    recovered = mgr2.get_approval("apr_crash001")
    assert recovered is not None
    assert recovered["status"] == "expired"
    assert recovered["decision"] == "expired_on_restart"
    assert len(mgr2.list_pending()) == 0


@pytest.mark.asyncio
async def test_approval_cancel_and_history_routes(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    app = create_app(ctr, enable_scheduler=False)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost:7777") as client:
        async def _req():
            return await ctr.approvals.request_approval(
                session_id="sess-cancel",
                brain="Brain Default",
                tool_name="zoom_delete_meeting",
                args={"meeting_id": "123"},
                timeout_s=5.0,
            )

        task = asyncio.create_task(_req())
        await asyncio.sleep(0.05)

        aid = ctr.approvals.list_pending("sess-cancel")[0]["approval_id"]
        cancel_resp = await client.post(f"/api/hub/approvals/{aid}/cancel")
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["approval"]["status"] == "cancelled"

        approved, reason = await task
        assert approved is False
        assert "cancelled" in reason

        hist_resp = await client.get("/api/hub/approvals/history?session_id=sess-cancel")
        assert hist_resp.status_code == 200
        history = hist_resp.json()["history"]
        assert len(history) == 1
        assert history[0]["approval_id"] == aid
        assert history[0]["status"] == "cancelled"
