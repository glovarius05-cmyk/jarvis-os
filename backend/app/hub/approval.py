"""Persistent Interactive Approval Center (Human-in-the-Loop) for sensitive / L4+ tool calls.

Why this exists: Dangerous operations (shell commands, autonomous browser actions,
sending emails, deleting data, or publishing to social media) must pause and ask the
owner for explicit confirmation, bound to exact canonical arguments and single-use
consumed state persisted in SQLite.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import threading
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ApprovalNotifier = Callable[[dict[str, Any]], Awaitable[None] | None]

VALID_APPROVAL_STATUSES = frozenset(
    {"pending", "approved", "rejected", "expired", "cancelled", "consumed"}
)


def compute_canonical_args_hash(args: dict[str, Any] | None) -> str:
    """Compute a deterministic SHA-256 hash of canonicalized JSON arguments."""
    payload = args if isinstance(args, dict) else {}
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class ApprovalRequest:
    approval_id: str
    session_id: str
    brain: str
    tool_name: str
    args: dict[str, Any]
    reason: str
    channel: str = "web"
    actor_id: str = "owner"
    operation_id: str = ""
    account_id: str = ""
    risk_level: str = "sensitive"
    canonical_args_hash: str = ""
    created_at: float = field(default_factory=time.time)
    expires_at: float = 0.0
    resolved_at: float | None = None
    decision: str = ""
    status: str = "pending"  # pending | approved | rejected | expired | cancelled | consumed
    audit_metadata: dict[str, Any] = field(default_factory=dict)
    event: asyncio.Event = field(default_factory=asyncio.Event)

    def __post_init__(self) -> None:
        if not self.canonical_args_hash:
            self.canonical_args_hash = compute_canonical_args_hash(self.args)
        if self.expires_at <= 0.0:
            self.expires_at = self.created_at + 120.0

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "approval_id": self.approval_id,
            "actor_id": self.actor_id,
            "operation_id": self.operation_id,
            "account_id": self.account_id,
            "session_id": self.session_id,
            "brain": self.brain,
            "tool_name": self.tool_name,
            "args": self.args,
            "risk_level": self.risk_level,
            "canonical_args_hash": self.canonical_args_hash,
            "reason": self.reason,
            "channel": self.channel,
            "status": self.status,
            "decision": self.decision,
            "created_at": round(self.created_at, 3),
            "expires_at": round(self.expires_at, 3),
            "resolved_at": round(self.resolved_at, 3) if self.resolved_at is not None else None,
            "audit_metadata": dict(self.audit_metadata),
        }


class ApprovalManager:
    """SQLite-persisted coordinator for single-use, parameter-bound interactive tool approvals."""

    def __init__(
        self,
        *,
        default_timeout_s: float = 120.0,
        state_dir: Path | None = None,
    ) -> None:
        self._default_timeout_s = max(5.0, float(default_timeout_s))
        self._pending: dict[str, ApprovalRequest] = {}
        self._notifiers: list[ApprovalNotifier] = []
        self._lock = threading.RLock()
        self._mem_conn: sqlite3.Connection | None = None
        if state_dir is not None:
            self._db_path: Path | None = state_dir / "approvals.sqlite3"
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
        else:
            self._db_path = None
            self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._mem_conn.row_factory = sqlite3.Row
        self._init_schema()
        self._recover_on_startup()

    def _connect(self) -> sqlite3.Connection:
        if self._mem_conn is not None:
            return self._mem_conn
        assert self._db_path is not None
        conn = sqlite3.connect(self._db_path, timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _close_if_file(self, conn: sqlite3.Connection) -> None:
        if self._mem_conn is None:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS approvals (
                            approval_id TEXT PRIMARY KEY,
                            actor_id TEXT NOT NULL DEFAULT 'owner',
                            operation_id TEXT NOT NULL DEFAULT '',
                            account_id TEXT NOT NULL DEFAULT '',
                            session_id TEXT NOT NULL,
                            brain TEXT NOT NULL,
                            tool_name TEXT NOT NULL,
                            args_json TEXT NOT NULL DEFAULT '{}',
                            risk_level TEXT NOT NULL DEFAULT 'sensitive',
                            canonical_args_hash TEXT NOT NULL,
                            reason TEXT NOT NULL DEFAULT '',
                            channel TEXT NOT NULL DEFAULT 'web',
                            created_at REAL NOT NULL,
                            expires_at REAL NOT NULL,
                            resolved_at REAL,
                            decision TEXT NOT NULL DEFAULT '',
                            status TEXT NOT NULL DEFAULT 'pending',
                            audit_metadata_json TEXT NOT NULL DEFAULT '{}'
                        )
                        """
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals(status, created_at DESC)"
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_approvals_session ON approvals(session_id, created_at DESC)"
                    )
            finally:
                self._close_if_file(conn)

    def _recover_on_startup(self) -> None:
        """Expire any stale 'pending' approvals from a previous process; never auto-execute."""
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute(
                        """
                        UPDATE approvals
                        SET status = 'expired',
                            decision = CASE
                                WHEN expires_at <= ? THEN 'expired'
                                ELSE 'expired_on_restart'
                            END,
                            resolved_at = ?
                        WHERE status = 'pending'
                        """,
                        (now, now),
                    )
            finally:
                self._close_if_file(conn)

    def _persist_insert(self, req: ApprovalRequest) -> None:
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO approvals(
                            approval_id, actor_id, operation_id, account_id, session_id, brain,
                            tool_name, args_json, risk_level, canonical_args_hash, reason, channel,
                            created_at, expires_at, resolved_at, decision, status, audit_metadata_json
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            req.approval_id,
                            req.actor_id,
                            req.operation_id,
                            req.account_id,
                            req.session_id,
                            req.brain,
                            req.tool_name,
                            json.dumps(req.args, ensure_ascii=False, default=str),
                            req.risk_level,
                            req.canonical_args_hash,
                            req.reason,
                            req.channel,
                            req.created_at,
                            req.expires_at,
                            req.resolved_at,
                            req.decision,
                            req.status,
                            json.dumps(req.audit_metadata, ensure_ascii=False, default=str),
                        ),
                    )
            finally:
                self._close_if_file(conn)

    def _persist_update(
        self,
        approval_id: str,
        *,
        status: str,
        decision: str | None = None,
        resolved_at: float | None = None,
    ) -> None:
        if status not in VALID_APPROVAL_STATUSES:
            raise ValueError(f"Invalid approval status: {status}")
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    if decision is not None and resolved_at is not None:
                        conn.execute(
                            "UPDATE approvals SET status = ?, decision = ?, resolved_at = ? WHERE approval_id = ?",
                            (status, decision, resolved_at, approval_id),
                        )
                    else:
                        conn.execute(
                            "UPDATE approvals SET status = ? WHERE approval_id = ?",
                            (status, approval_id),
                        )
            finally:
                self._close_if_file(conn)

    def _row_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "approval_id": row["approval_id"],
            "actor_id": row["actor_id"],
            "operation_id": row["operation_id"],
            "account_id": row["account_id"],
            "session_id": row["session_id"],
            "brain": row["brain"],
            "tool_name": row["tool_name"],
            "args": json.loads(row["args_json"] or "{}"),
            "risk_level": row["risk_level"],
            "canonical_args_hash": row["canonical_args_hash"],
            "reason": row["reason"],
            "channel": row["channel"],
            "status": row["status"],
            "decision": row["decision"],
            "created_at": round(float(row["created_at"]), 3),
            "expires_at": round(float(row["expires_at"]), 3),
            "resolved_at": round(float(row["resolved_at"]), 3) if row["resolved_at"] is not None else None,
            "audit_metadata": json.loads(row["audit_metadata_json"] or "{}"),
        }

    def add_notifier(self, notifier: ApprovalNotifier) -> None:
        self._notifiers.append(notifier)

    def list_pending(self, session_id: str | None = None) -> list[dict[str, Any]]:
        items = []
        for req in self._pending.values():
            if req.status != "pending":
                continue
            if session_id and req.session_id != session_id:
                continue
            items.append(req.to_public_dict())
        return items

    def get_approval(self, approval_id: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)
                ).fetchone()
                return self._row_to_dict(row) if row is not None else None
            finally:
                self._close_if_file(conn)

    def list_history(self, *, session_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        lim = max(1, min(int(limit), 500))
        with self._lock:
            conn = self._connect()
            try:
                if session_id:
                    rows = conn.execute(
                        "SELECT * FROM approvals WHERE session_id = ? ORDER BY created_at DESC LIMIT ?",
                        (session_id, lim),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM approvals ORDER BY created_at DESC LIMIT ?",
                        (lim,),
                    ).fetchall()
                return [self._row_to_dict(r) for r in rows]
            finally:
                self._close_if_file(conn)

    async def _notify(self, payload: dict[str, Any]) -> None:
        for fn in list(self._notifiers):
            try:
                res = fn(payload)
                if asyncio.iscoroutine(res):
                    await res
            except Exception:  # noqa: BLE001
                continue

    @staticmethod
    def sheet_row_binding(
        *, session_id: str, brain: str, account_id: str, account_identifier: str, args: dict[str, Any],
    ) -> dict[str, Any]:
        """An owner-reviewed Personal append; never persist cell contents or target names."""
        return {
            "source": "voice-row", "actor_id": "owner", "provider_id": "google_sheets",
            "tool_name": "sheets_append_values", "session_id": session_id,
            "brain": brain, "account_id": account_id, "account_identifier": account_identifier,
            "parameters": args,
        }

    def record_confirmed_sheet_row(
        self, *, session_id: str, brain: str, account_id: str, account_identifier: str,
        args: dict[str, Any], timeout_s: float,
    ) -> str:
        """Record the owner's explicit, claimed preview decision for exactly one RAW row."""
        values = args.get("values")
        if not (
            session_id.startswith("voice-row:") and args.get("value_input_option") == "RAW"
            and set(args) == {"spreadsheet_id", "range", "values", "value_input_option"}
            and isinstance(values, list) and len(values) == 1
            and isinstance(values[0], list) and len(values[0]) == 4 and timeout_s > 0
        ):
            raise ValueError("Not a confirmed Personal row")
        binding = self.sheet_row_binding(
            session_id=session_id, brain=brain, account_id=account_id,
            account_identifier=account_identifier, args=args,
        )
        aid = f"row_{uuid.uuid4().hex}"
        now = time.time()
        self._persist_insert(ApprovalRequest(
            approval_id=aid, operation_id=aid, account_id=account_id, session_id=session_id, brain=brain,
            tool_name="sheets_append_values", args={"rows": 1, "mode": "voice-row"},
            reason="Владелец подтвердил одну строку в форме Personal.",
            canonical_args_hash=compute_canonical_args_hash(binding),
            risk_level="write", status="approved", decision="approved",
            created_at=now, resolved_at=now, expires_at=now + min(timeout_s, 120.0),
        ))
        return aid

    def consume(self, approval_id: str, *, args: dict[str, Any]) -> tuple[bool, str]:
        """Atomically consume an approved request if unexpired and bound to exact canonical args."""
        args_hash = compute_canonical_args_hash(args)
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT status, canonical_args_hash, expires_at FROM approvals WHERE approval_id = ?",
                    (approval_id,),
                ).fetchone()
                if row is None:
                    return False, "Approval record not found."
                status = str(row["status"])
                if status != "approved":
                    return False, f"Approval '{approval_id}' cannot be consumed (status={status})."
                if str(row["canonical_args_hash"]) != args_hash:
                    return (
                        False,
                        f"Approval '{approval_id}' parameter mismatch (canonical_args_hash changed); re-approval required.",
                    )
                if float(row["expires_at"]) < now:
                    with conn:
                        conn.execute(
                            "UPDATE approvals SET status = 'expired', decision = 'expired', resolved_at = ? "
                            "WHERE approval_id = ? AND status = 'approved'",
                            (now, approval_id),
                        )
                    return False, f"Approval '{approval_id}' has expired."
                with conn:
                    cur = conn.execute(
                        "UPDATE approvals SET status = 'consumed' WHERE approval_id = ? AND status = 'approved'",
                        (approval_id,),
                    )
                if cur.rowcount != 1:
                    return False, f"Approval '{approval_id}' was already consumed."
                return True, "consumed"
            finally:
                self._close_if_file(conn)

    async def request_approval(
        self,
        *,
        session_id: str,
        brain: str,
        tool_name: str,
        args: dict[str, Any],
        reason: str = "",
        channel: str = "web",
        timeout_s: float | None = None,
        actor_id: str = "owner",
        operation_id: str = "",
        account_id: str = "",
        risk_level: str = "sensitive",
        audit_metadata: dict[str, Any] | None = None,
    ) -> tuple[bool, str]:
        """Register a persistent pending approval request, notify UI/channels, and await single-use decision."""
        aid = f"apr_{uuid.uuid4().hex[:10]}"
        now = time.time()
        wait_s = max(0.05, float(timeout_s if timeout_s is not None else self._default_timeout_s))
        req_args = dict(args or {})
        req = ApprovalRequest(
            approval_id=aid,
            actor_id=actor_id or "owner",
            operation_id=operation_id or f"op_{uuid.uuid4().hex[:12]}",
            account_id=account_id or "",
            session_id=session_id,
            brain=brain,
            tool_name=tool_name,
            args=req_args,
            risk_level=risk_level or "sensitive",
            canonical_args_hash=compute_canonical_args_hash(req_args),
            reason=reason or f"Tool '{tool_name}' requires confirmation",
            channel=channel,
            created_at=now,
            expires_at=now + wait_s,
            audit_metadata=dict(audit_metadata or {}),
        )
        self._pending[aid] = req
        self._persist_insert(req)

        await self._notify(
            {
                "type": "approval_request",
                **req.to_public_dict(),
            }
        )

        try:
            await asyncio.wait_for(req.event.wait(), timeout=wait_s)
        except TimeoutError:
            resolved_at = time.time()
            req.status = "expired"
            req.decision = "expired"
            req.resolved_at = resolved_at
            self._persist_update(aid, status="expired", decision="expired", resolved_at=resolved_at)
            await self._notify(
                {
                    "type": "approval_resolved",
                    "approval_id": aid,
                    "session_id": session_id,
                    "status": "expired",
                }
            )
            self._pending.pop(aid, None)
            return False, f"Approval timed out after {wait_s:.2f}s for tool '{tool_name}'."

        status_label = req.status
        self._pending.pop(aid, None)
        if status_label == "approved":
            consumed_ok, consume_msg = self.consume(aid, args=req_args)
            if not consumed_ok:
                return False, f"Action '{tool_name}' approval failed consumption: {consume_msg}"
            return True, "approved by owner"
        return False, f"Action '{tool_name}' was denied by owner ({status_label})."

    async def resolve(self, approval_id: str, *, approved: bool) -> dict[str, Any] | None:
        """Resolve a pending approval request and wake up the waiting tool execution."""
        req = self._pending.get(approval_id)
        if req is None or req.status != "pending":
            return None
        now = time.time()
        if now > req.expires_at:
            req.status = "expired"
            req.decision = "expired"
            req.resolved_at = now
            self._persist_update(approval_id, status="expired", decision="expired", resolved_at=now)
            req.event.set()
            return None

        new_status = "approved" if approved else "rejected"
        req.status = new_status
        req.decision = new_status
        req.resolved_at = now
        self._persist_update(approval_id, status=new_status, decision=new_status, resolved_at=now)
        req.event.set()
        payload = {
            "type": "approval_resolved",
            "approval_id": approval_id,
            "session_id": req.session_id,
            "status": req.status,
        }
        await self._notify(payload)
        return req.to_public_dict()

    async def cancel(self, approval_id: str, *, reason: str = "cancelled") -> dict[str, Any] | None:
        """Cancel a pending approval request and wake up the waiting tool execution."""
        req = self._pending.get(approval_id)
        if req is None or req.status != "pending":
            return None
        now = time.time()
        req.status = "cancelled"
        req.decision = "cancelled"
        req.resolved_at = now
        self._persist_update(approval_id, status="cancelled", decision="cancelled", resolved_at=now)
        req.event.set()
        await self._notify(
            {
                "type": "approval_resolved",
                "approval_id": approval_id,
                "session_id": req.session_id,
                "status": "cancelled",
                "reason": reason,
            }
        )
        return req.to_public_dict()
