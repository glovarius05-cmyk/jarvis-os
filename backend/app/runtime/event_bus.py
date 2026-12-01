"""Persisted Event Bus with deduplication, routing, and delivery tracking."""

from __future__ import annotations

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

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "event_type": self.event_type,
            "source": self.source,
            "dedup_key": self.dedup_key,
            "payload": dict(self.payload),
            "status": self.status,
            "created_at": self.created_at,
        }


class EventBus:
    """SQLite-persisted event bus for decoupled subsystem communication."""

    def __init__(self, state_dir: Path) -> None:
        self._db_path = state_dir / "events.sqlite3"
        self._lock = threading.RLock()
        self._handlers: dict[str, list[Callable[[EventRecord], Any]]] = {}
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10.0, check_same_thread=False)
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
                    status TEXT NOT NULL DEFAULT 'pending',
                    error TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    delivered_at REAL NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_events_dedup ON events(dedup_key) WHERE dedup_key IS NOT NULL AND dedup_key != ''")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_type ON events(event_type, created_at DESC)")

    def subscribe(self, event_type: str, handler: Callable[[EventRecord], Any]) -> None:
        with self._lock:
            self._handlers.setdefault(event_type, []).append(handler)

    async def publish(
        self,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        source: str = "system",
        dedup_key: str = "",
    ) -> EventRecord | None:
        """Persist event (skipping duplicates) and dispatch to matching subscribers."""
        now = time.time()
        eid = f"evt_{uuid.uuid4().hex[:12]}"
        body = payload or {}
        dkey = (dedup_key or "").strip()

        with self._lock, self._connect() as conn:
            if dkey:
                existing = conn.execute("SELECT 1 FROM events WHERE dedup_key = ?", (dkey,)).fetchone()
                if existing is not None:
                    return None
            conn.execute(
                """
                INSERT INTO events(id, event_type, source, dedup_key, payload_json, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'pending', ?)
                """,
                (eid, event_type, source, dkey, json.dumps(body, ensure_ascii=False), now),
            )

        rec = EventRecord(
            id=eid,
            event_type=event_type,
            source=source,
            dedup_key=dkey,
            payload=body,
            status="pending",
            created_at=now,
        )

        with self._lock:
            targets = list(self._handlers.get(event_type, [])) + list(self._handlers.get("*", []))

        errors: list[str] = []
        for handler in targets:
            try:
                res = handler(rec)
                if inspect.isawaitable(res):
                    await res
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))

        final_status = "failed" if errors else "delivered"
        err_text = "; ".join(errors)[:500]
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE events SET status = ?, error = ?, delivered_at = ? WHERE id = ?",
                (final_status, err_text, time.time(), eid),
            )

        return EventRecord(
            id=eid,
            event_type=event_type,
            source=source,
            dedup_key=dkey,
            payload=body,
            status=final_status,
            created_at=now,
        )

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
                    (max(1, min(limit, 500))),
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
                    "status": r["status"],
                    "error": r["error"],
                    "created_at": r["created_at"],
                    "delivered_at": r["delivered_at"],
                }
            )
        return out
