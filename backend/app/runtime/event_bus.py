"""Durable Persisted Event Bus with consumer delivery state, atomic claiming, retries/backoff, DLQ, replay, retention, and outbox."""

from __future__ import annotations

import asyncio
import inspect
import json
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


@dataclass(frozen=True)
class EventRecord:
    id: str
    event_type: str
    source: str
    dedup_key: str
    payload: dict[str, Any]
    status: str
    created_at: float
    schema_version: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "event_type": self.event_type,
            "source": self.source,
            "dedup_key": self.dedup_key,
            "payload": dict(self.payload),
            "status": self.status,
            "created_at": self.created_at,
            "schema_version": self.schema_version,
        }


@dataclass(frozen=True)
class _Subscriber:
    consumer_id: str
    event_type: str
    handler: Callable[[EventRecord], Any]
    max_attempts: int = 5


class EventBus:
    """SQLite-persisted durable event bus with per-consumer delivery tracking and background worker."""

    def __init__(self, state_dir: Path, *, default_lease_s: float = 30.0) -> None:
        self._db_path = state_dir / "events.sqlite3"
        self._default_lease_s = max(1.0, float(default_lease_s))
        self._lock = threading.RLock()
        self._subscribers: list[_Subscriber] = []
        self._worker_task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    source TEXT NOT NULL,
                    dedup_key TEXT,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    schema_version INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    delivered_at REAL NOT NULL DEFAULT 0
                )
                """
            )
            try:
                conn.execute("ALTER TABLE events ADD COLUMN schema_version INTEGER NOT NULL DEFAULT 1")
            except sqlite3.OperationalError:
                pass
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_events_dedup "
                "ON events(dedup_key) WHERE dedup_key IS NOT NULL AND dedup_key != ''"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_type ON events(event_type, created_at DESC)")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS event_deliveries (
                    event_id TEXT NOT NULL,
                    consumer_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 5,
                    lease_until REAL NOT NULL DEFAULT 0,
                    next_run_at REAL NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    delivered_at REAL NOT NULL DEFAULT 0,
                    PRIMARY KEY (event_id, consumer_id)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_deliveries_ready ON event_deliveries(status, next_run_at)"
            )

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS event_outbox (
                    id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    source TEXT NOT NULL,
                    dedup_key TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    schema_version INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    flushed_at REAL NOT NULL DEFAULT 0
                )
                """
            )

    def subscribe(
        self,
        event_type: str,
        handler: Callable[[EventRecord], Any],
        *,
        consumer_id: str | None = None,
        max_attempts: int = 5,
    ) -> str:
        with self._lock:
            cid = (consumer_id or "").strip()
            if not cid:
                h_name = getattr(handler, "__qualname__", None) or getattr(handler, "__name__", "handler")
                cid = f"{event_type}:{h_name}:{len(self._subscribers)}"
            self._subscribers.append(
                _Subscriber(
                    consumer_id=cid,
                    event_type=event_type,
                    handler=handler,
                    max_attempts=max(1, int(max_attempts)),
                )
            )
            return cid

    def _matching_subscribers(self, event_type: str) -> list[_Subscriber]:
        with self._lock:
            return [s for s in self._subscribers if s.event_type == event_type or s.event_type == "*"]

    def _subscriber_map(self) -> dict[str, _Subscriber]:
        with self._lock:
            return {s.consumer_id: s for s in self._subscribers}

    def enqueue_outbox(
        self,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        source: str = "system",
        dedup_key: str = "",
        schema_version: int = 1,
    ) -> str:
        """Persist an event into the transactional outbox table for reliable async publishing."""
        oid = f"obx_{uuid.uuid4().hex[:12]}"
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO event_outbox(id, event_type, source, dedup_key, payload_json, schema_version, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    oid,
                    event_type,
                    source,
                    (dedup_key or "").strip(),
                    json.dumps(payload or {}, ensure_ascii=False, default=str),
                    int(schema_version),
                    now,
                ),
            )
        return oid

    async def flush_outbox(self, limit: int = 50) -> int:
        """Promote pending outbox rows into durable events and dispatch them."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM event_outbox WHERE flushed_at = 0 ORDER BY created_at ASC LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()

        flushed = 0
        for row in rows:
            payload = json.loads(row["payload_json"] or "{}")
            await self.publish(
                row["event_type"],
                payload,
                source=row["source"],
                dedup_key=row["dedup_key"],
                schema_version=int(row["schema_version"]),
            )
            with self._lock, self._connect() as conn:
                conn.execute(
                    "UPDATE event_outbox SET flushed_at = ? WHERE id = ?",
                    (time.time(), row["id"]),
                )
            flushed += 1
        return flushed

    async def publish(
        self,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        source: str = "system",
        dedup_key: str = "",
        schema_version: int = 1,
        defer_dispatch: bool = False,
    ) -> EventRecord | None:
        """Persist event (skipping duplicates) and create durable per-consumer delivery records."""
        now = time.time()
        eid = f"evt_{uuid.uuid4().hex[:12]}"
        body = payload or {}
        dkey = (dedup_key or "").strip()
        targets = self._matching_subscribers(event_type)

        with self._lock, self._connect() as conn:
            if dkey:
                existing = conn.execute("SELECT 1 FROM events WHERE dedup_key = ?", (dkey,)).fetchone()
                if existing is not None:
                    return None
            conn.execute(
                """
                INSERT INTO events(id, event_type, source, dedup_key, payload_json, schema_version, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (eid, event_type, source, dkey, json.dumps(body, ensure_ascii=False, default=str), int(schema_version), now),
            )
            for sub in targets:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO event_deliveries(
                        event_id, consumer_id, status, attempts, max_attempts, created_at
                    ) VALUES (?, ?, 'pending', 0, ?, ?)
                    """,
                    (eid, sub.consumer_id, sub.max_attempts, now),
                )

        if not targets:
            with self._lock, self._connect() as conn:
                conn.execute(
                    "UPDATE events SET status = 'delivered', delivered_at = ? WHERE id = ?",
                    (time.time(), eid),
                )
            return EventRecord(
                id=eid,
                event_type=event_type,
                source=source,
                dedup_key=dkey,
                payload=body,
                status="delivered",
                created_at=now,
                schema_version=int(schema_version),
            )

        if not defer_dispatch:
            await self.process_pending(event_id=eid)

        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT status FROM events WHERE id = ?", (eid,)).fetchone()
        final_status = str(row["status"]) if row else "pending"
        return EventRecord(
            id=eid,
            event_type=event_type,
            source=source,
            dedup_key=dkey,
            payload=body,
            status=final_status,
            created_at=now,
            schema_version=int(schema_version),
        )

    def recover_stale_claims(self) -> int:
        """Return expired 'claimed' deliveries back to 'retry' (or 'dlq' if max_attempts exhausted)."""
        now = time.time()
        with self._lock, self._connect() as conn:
            cur1 = conn.execute(
                """
                UPDATE event_deliveries
                SET status = 'dlq', last_error = COALESCE(NULLIF(last_error, ''), 'Lease expired at max_attempts')
                WHERE status = 'claimed' AND lease_until > 0 AND lease_until < ? AND attempts >= max_attempts
                """,
                (now,),
            )
            cur2 = conn.execute(
                """
                UPDATE event_deliveries
                SET status = 'retry', lease_until = 0, next_run_at = ?
                WHERE status = 'claimed' AND lease_until > 0 AND lease_until < ? AND attempts < max_attempts
                """,
                (now, now),
            )
            return int(cur1.rowcount + cur2.rowcount)

    def _sync_event_status(self, event_id: str) -> None:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT status, last_error FROM event_deliveries WHERE event_id = ?", (event_id,)
            ).fetchall()
            if not rows:
                return
            statuses = {str(r["status"]) for r in rows}
            if statuses == {"delivered"}:
                conn.execute(
                    "UPDATE events SET status = 'delivered', error = '', delivered_at = ? WHERE id = ?",
                    (time.time(), event_id),
                )
            elif "dlq" in statuses and not (statuses & {"pending", "retry", "claimed"}):
                errs = "; ".join(str(r["last_error"]) for r in rows if r["last_error"])[:500]
                conn.execute(
                    "UPDATE events SET status = 'failed', error = ? WHERE id = ?",
                    (errs, event_id),
                )
            else:
                errs = "; ".join(str(r["last_error"]) for r in rows if r["last_error"])[:500]
                conn.execute(
                    "UPDATE events SET status = 'pending', error = ? WHERE id = ?",
                    (errs, event_id),
                )

    async def process_pending(
        self,
        *,
        limit: int = 50,
        event_id: str | None = None,
        base_backoff_s: float = 1.0,
    ) -> int:
        """Atomically claim ready deliveries and execute matching handlers with retries & DLQ."""
        self.recover_stale_claims()
        now = time.time()
        sub_map = self._subscriber_map()
        claimed_rows: list[sqlite3.Row] = []

        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if event_id:
                rows = conn.execute(
                    """
                    SELECT d.*, e.event_type, e.source, e.dedup_key, e.payload_json, e.schema_version, e.created_at AS evt_created_at
                    FROM event_deliveries d
                    JOIN events e ON e.id = d.event_id
                    WHERE d.event_id = ? AND d.status IN ('pending', 'retry') AND d.next_run_at <= ?
                    ORDER BY d.created_at ASC
                    LIMIT ?
                    """,
                    (event_id, now, max(1, min(limit, 500))),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT d.*, e.event_type, e.source, e.dedup_key, e.payload_json, e.schema_version, e.created_at AS evt_created_at
                    FROM event_deliveries d
                    JOIN events e ON e.id = d.event_id
                    WHERE d.status IN ('pending', 'retry') AND d.next_run_at <= ?
                    ORDER BY d.created_at ASC
                    LIMIT ?
                    """,
                    (now, max(1, min(limit, 500))),
                ).fetchall()

            for r in rows:
                if r["consumer_id"] not in sub_map:
                    continue
                cur = conn.execute(
                    """
                    UPDATE event_deliveries
                    SET status = 'claimed', attempts = attempts + 1, lease_until = ?
                    WHERE event_id = ? AND consumer_id = ? AND status IN ('pending', 'retry')
                    """,
                    (now + self._default_lease_s, r["event_id"], r["consumer_id"]),
                )
                if cur.rowcount == 1:
                    claimed_rows.append(r)
            conn.commit()

        processed = 0
        touched_events: set[str] = set()
        for r in claimed_rows:
            eid = str(r["event_id"])
            cid = str(r["consumer_id"])
            touched_events.add(eid)
            sub = sub_map.get(cid)
            if sub is None:
                continue
            rec = EventRecord(
                id=eid,
                event_type=str(r["event_type"]),
                source=str(r["source"]),
                dedup_key=str(r["dedup_key"] or ""),
                payload=json.loads(r["payload_json"] or "{}"),
                status="claimed",
                created_at=float(r["evt_created_at"]),
                schema_version=int(r["schema_version"]),
            )
            attempts_now = int(r["attempts"]) + 1
            max_att = int(r["max_attempts"])
            try:
                res = sub.handler(rec)
                if inspect.isawaitable(res):
                    await res
                with self._lock, self._connect() as conn:
                    conn.execute(
                        """
                        UPDATE event_deliveries
                        SET status = 'delivered', lease_until = 0, last_error = '', delivered_at = ?
                        WHERE event_id = ? AND consumer_id = ?
                        """,
                        (time.time(), eid, cid),
                    )
                processed += 1
            except Exception as exc:  # noqa: BLE001
                err = str(exc)[:500]
                if attempts_now >= max_att:
                    with self._lock, self._connect() as conn:
                        conn.execute(
                            """
                            UPDATE event_deliveries
                            SET status = 'dlq', lease_until = 0, last_error = ?
                            WHERE event_id = ? AND consumer_id = ?
                            """,
                            (err, eid, cid),
                        )
                else:
                    delay = min(300.0, max(0.01, float(base_backoff_s)) * (2 ** max(0, attempts_now - 1)))
                    with self._lock, self._connect() as conn:
                        conn.execute(
                            """
                            UPDATE event_deliveries
                            SET status = 'retry', lease_until = 0, next_run_at = ?, last_error = ?
                            WHERE event_id = ? AND consumer_id = ?
                            """,
                            (time.time() + delay, err, eid, cid),
                        )

        for eid in touched_events:
            self._sync_event_status(eid)
        return processed

    async def replay_dlq(self, limit: int = 50) -> int:
        """Reset dead-lettered deliveries back to 'pending' and process them."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT event_id, consumer_id FROM event_deliveries WHERE status = 'dlq' LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()
            for r in rows:
                conn.execute(
                    """
                    UPDATE event_deliveries
                    SET status = 'pending', attempts = 0, next_run_at = 0, lease_until = 0, last_error = ''
                    WHERE event_id = ? AND consumer_id = ?
                    """,
                    (r["event_id"], r["consumer_id"]),
                )
        if not rows:
            return 0
        return await self.process_pending(limit=limit)

    def list_dlq(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT d.*, e.event_type, e.source, e.payload_json
                FROM event_deliveries d
                JOIN events e ON e.id = d.event_id
                WHERE d.status = 'dlq'
                ORDER BY d.created_at DESC
                LIMIT ?
                """,
                (max(1, min(limit, 500)),),
            ).fetchall()
        return [
            {
                "event_id": r["event_id"],
                "consumer_id": r["consumer_id"],
                "event_type": r["event_type"],
                "source": r["source"],
                "attempts": int(r["attempts"]),
                "last_error": r["last_error"],
                "payload": json.loads(r["payload_json"] or "{}"),
            }
            for r in rows
        ]

    def get_delivery_states(self, event_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM event_deliveries WHERE event_id = ?", (event_id,)
            ).fetchall()
        return [dict(r) for r in rows]

    def prune_old_events(self, retention_seconds: float = 7 * 86400.0) -> int:
        """Delete delivered events older than retention_seconds."""
        cutoff = time.time() - max(1.0, float(retention_seconds))
        with self._lock, self._connect() as conn:
            old_ids = [
                r["id"]
                for r in conn.execute(
                    "SELECT id FROM events WHERE status = 'delivered' AND created_at < ?",
                    (cutoff,),
                ).fetchall()
            ]
            if not old_ids:
                return 0
            placeholders = ",".join("?" for _ in old_ids)
            conn.execute(f"DELETE FROM event_deliveries WHERE event_id IN ({placeholders})", old_ids)
            cur = conn.execute(f"DELETE FROM events WHERE id IN ({placeholders})", old_ids)
            conn.execute("DELETE FROM event_outbox WHERE flushed_at > 0 AND flushed_at < ?", (cutoff,))
            return int(cur.rowcount)

    def start(self, *, poll_interval_s: float = 5.0) -> None:
        """Start background worker loop for retries, outbox flushing, and recovery."""
        if self._worker_task is not None and not self._worker_task.done():
            return
        self._stop_event = asyncio.Event()
        interval = max(0.2, float(poll_interval_s))

        async def _loop() -> None:
            assert self._stop_event is not None
            while not self._stop_event.is_set():
                try:
                    await self.flush_outbox()
                    await self.process_pending()
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001
                    pass
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
                except asyncio.TimeoutError:
                    continue

        self._worker_task = asyncio.create_task(_loop())

    async def stop(self) -> None:
        """Gracefully stop the background EventBus worker."""
        if self._stop_event is not None:
            self._stop_event.set()
        if self._worker_task is not None:
            self._worker_task.cancel()
            await asyncio.gather(self._worker_task, return_exceptions=True)
            self._worker_task = None

    def list_events(self, event_type: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if event_type:
                rows = conn.execute(
                    "SELECT * FROM events WHERE event_type = ? ORDER BY created_at DESC LIMIT ?",
                    (event_type, max(1, min(limit, 500))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM events ORDER BY created_at DESC LIMIT ?",
                    (max(1, min(limit, 500)),),
                ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            out.append(
                {
                    "id": r["id"],
                    "event_type": r["event_type"],
                    "source": r["source"],
                    "dedup_key": r["dedup_key"],
                    "payload": json.loads(r["payload_json"] or "{}"),
                    "schema_version": int(r["schema_version"]) if "schema_version" in r.keys() else 1,
                    "status": r["status"],
                    "error": r["error"],
                    "created_at": r["created_at"],
                    "delivered_at": r["delivered_at"],
                }
            )
        return out
