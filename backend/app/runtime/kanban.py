"""Autonomous Kanban task queue and dispatcher backed by SQLite.

Lifecycle:
  triage/ready -> (atomic claim + lease) -> running -> specifier -> worker -> acceptance -> done | review | blocked
- Uses `aux_engine` (e.g. local Llama / free OpenRouter) so 24/7 work never drains main subscription plans.
- Detects `[[NEEDS_INPUT]]` strictly at the start of a line to avoid false blocks.
- Auto-orchestration is OFF by default per brain until explicitly enabled on the Tasks page.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.engines.base import EngineProtocol, EngineRequest
from app.engines.router import EngineRouter
from app.hub.gateway import MCPHubGateway
from app.runtime.inbox import InboxStore
from app.runtime.workflows import WorkflowRunner

if TYPE_CHECKING:
    from app.brain.vault import VaultManager

VALID_STATUSES = frozenset({"triage", "ready", "running", "paused", "review", "blocked", "done", "cancelled"})
LEASE_SECONDS = 120.0
_NEEDS_INPUT_LINE_RE = re.compile(r"^\s*(?:[-*>]+\s*)?\[\[NEEDS_INPUT\]\]\s*(.*)$", re.MULTILINE)
_JSON_OBJ_RE = re.compile(r"\{[\s\S]*\}")


class ManualTaskError(ValueError):
    """A hand-managed card cannot be run by a model."""


@dataclass(frozen=True)
class KanbanTask:
    id: str
    brain: str
    title: str
    description: str
    spec: str
    status: str
    mode: str
    route: str
    owner_chat: str
    result: str
    block_reason: str
    qa_log: list[dict[str, str]]
    attempts: int
    created_at: float
    updated_at: float
    lease_owner: str = ""
    fencing_token: int = 0
    next_run_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "brain": self.brain,
            "title": self.title,
            "description": self.description,
            "spec": self.spec,
            "status": self.status,
            "mode": self.mode,
            "route": self.route,
            "owner_chat": self.owner_chat,
            "result": self.result,
            "block_reason": self.block_reason,
            "qa_log": list(self.qa_log),
            "attempts": self.attempts,
            "lease_owner": self.lease_owner,
            "fencing_token": self.fencing_token,
            "next_run_at": self.next_run_at,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def extract_needs_input(text: str) -> str | None:
    """Match [[NEEDS_INPUT]] ONLY at line start (ignoring inline mentions in prose)."""
    m = _NEEDS_INPUT_LINE_RE.search(text or "")
    if not m:
        return None
    tail = (m.group(1) or "").strip()
    return tail or "Clarification required from owner."


class KanbanRuntime:
    """SQLite-backed task queue with atomic claims, AI specifier, worker, and read-only acceptance."""

    def __init__(
        self,
        *,
        state_dir: Path,
        router: EngineRouter,
        hub: MCPHubGateway,
        workflows: WorkflowRunner,
        inbox: InboxStore,
        vaults: VaultManager | None = None,
        engine_override: EngineProtocol | None = None,
    ) -> None:
        self._db_path = state_dir / "kanban.sqlite3"
        self._cfg_path = state_dir / "kanban_config.json"
        self._router = router
        self._hub = hub
        self._workflows = workflows
        self._inbox = inbox
        self._vaults = vaults
        self._engine_override = engine_override
        self._lock = threading.RLock()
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
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    brain TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    spec TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'ready',
                    mode TEXT NOT NULL DEFAULT 'auto',
                    route TEXT NOT NULL DEFAULT 'auto',
                    owner_chat TEXT NOT NULL DEFAULT '',
                    result TEXT NOT NULL DEFAULT '',
                    block_reason TEXT NOT NULL DEFAULT '',
                    qa_log_json TEXT NOT NULL DEFAULT '[]',
                    lease_until REAL NOT NULL DEFAULT 0,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    priority INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 3,
                    heartbeat_at REAL NOT NULL DEFAULT 0,
                    checkpoint_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            for col_ddl in (
                "ALTER TABLE tasks ADD COLUMN priority INTEGER NOT NULL DEFAULT 0",
                "ALTER TABLE tasks ADD COLUMN max_attempts INTEGER NOT NULL DEFAULT 3",
                "ALTER TABLE tasks ADD COLUMN heartbeat_at REAL NOT NULL DEFAULT 0",
                "ALTER TABLE tasks ADD COLUMN checkpoint_json TEXT NOT NULL DEFAULT '{}'",
                "ALTER TABLE tasks ADD COLUMN lease_owner TEXT NOT NULL DEFAULT ''",
                "ALTER TABLE tasks ADD COLUMN fencing_token INTEGER NOT NULL DEFAULT 0",
                "ALTER TABLE tasks ADD COLUMN next_run_at REAL NOT NULL DEFAULT 0",
            ):
                try:
                    conn.execute(col_ddl)
                except sqlite3.OperationalError:
                    pass
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS execution_ledger (
                    operation_id TEXT PRIMARY KEY,
                    idempotency_key TEXT UNIQUE NOT NULL,
                    task_id TEXT NOT NULL DEFAULT '',
                    action_name TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    result_json TEXT NOT NULL DEFAULT '',
                    error TEXT NOT NULL DEFAULT '',
                    fencing_token INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_ledger_task ON execution_ledger(task_id, created_at DESC)"
            )

    def _load_auto_cfg(self) -> dict[str, bool]:
        if not self._cfg_path.exists():
            return {}
        try:
            data = json.loads(self._cfg_path.read_text(encoding="utf-8"))
            return {str(k): bool(v) for k, v in data.items()} if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def is_auto_enabled(self, brain: str) -> bool:
        with self._lock:
            return self._load_auto_cfg().get(brain, False)

    def set_auto_enabled(self, brain: str, enabled: bool) -> bool:
        with self._lock:
            cfg = self._load_auto_cfg()
            cfg[brain] = bool(enabled)
            tmp = self._cfg_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, self._cfg_path)
            return cfg[brain]

    def create_task(
        self,
        *,
        brain: str,
        title: str,
        description: str = "",
        mode: str = "auto",
        route: str = "auto",
        owner_chat: str = "",
    ) -> KanbanTask:
        if route.strip() == "personal-manual":
            raise ManualTaskError("Ручная карточка создаётся только из подтверждённой заметки.")
        task, _ = self._insert_task(brain, title, description, mode, route, owner_chat)
        return task

    def create_manual_task(
        self, *, brain: str, title: str, description: str, source_key: str
    ) -> tuple[KanbanTask, bool]:
        """One local, human-managed review card per confirmed source. Never schedule AI."""
        if not source_key:
            raise ValueError("Manual tasks require an idempotency key")
        return self._insert_task(brain, title, description, "suggest", "personal-manual", "", source_key)

    def _insert_task(
        self, brain: str, title: str, description: str, mode: str, route: str, owner_chat: str,
        source_key: str = "",
    ) -> tuple[KanbanTask, bool]:
        clean_title = (title or "").strip()
        if not clean_title:
            raise ValueError("Task title is required")
        norm_mode = mode if mode in {"suggest", "auto", "full"} else "auto"
        # The immutable ID namespace survives status changes, pause/resume and restarts.
        if source_key:
            fingerprint = hashlib.sha256(json.dumps([brain, source_key]).encode()).hexdigest()
            tid, status = "t_note_" + fingerprint[:24], "review"
        else:
            tid, status = f"t_{uuid.uuid4().hex[:10]}", "ready"
        now = time.time()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO tasks(id, brain, title, description, status, mode, route, owner_chat, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """ + (" ON CONFLICT(id) DO NOTHING" if source_key else ""),
                (tid, brain, clean_title, description.strip(), status, norm_mode, route.strip() or "auto",
                 owner_chat.strip(), now, now),
            )
            duplicate = cur.rowcount == 0
        task = self.get_task(tid)
        assert task is not None
        return task, duplicate

    def get_task(self, task_id: str) -> KanbanTask | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            return self._row_to_task(row) if row else None

    def list_tasks(self, brain: str | None = None, limit: int = 100) -> list[KanbanTask]:
        with self._lock, self._connect() as conn:
            if brain:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE brain = ? ORDER BY updated_at DESC LIMIT ?",
                    (brain, max(1, min(limit, 200))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY updated_at DESC LIMIT ?",
                    (max(1, min(limit, 200)),),
                ).fetchall()
            return [self._row_to_task(r) for r in rows]

    def answer_task(self, task_id: str, answer: str) -> KanbanTask:
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found")
        if task.status != "blocked":
            raise ValueError(f"Task '{task_id}' is not blocked (status={task.status})")
        qa = list(task.qa_log)
        qa.append({"question": task.block_reason, "answer": answer.strip()})
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE tasks SET status='ready', block_reason='', qa_log_json=?, updated_at=?
                WHERE id = ?
                """,
                (json.dumps(qa, ensure_ascii=False), time.time(), task_id),
            )
        return self.get_task(task_id)  # type: ignore[return-value]

    def accept_task(self, task_id: str) -> KanbanTask:
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found")
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE tasks SET status='done', block_reason='', updated_at=? WHERE id = ?",
                (time.time(), task_id),
            )
        updated = self.get_task(task_id)
        if updated is not None and (updated.result or "").strip():
            self._save_task_to_vault(updated)
        return updated  # type: ignore[return-value]

    def cancel_task(self, task_id: str, reason: str = "") -> KanbanTask:
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found")
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE tasks SET status='cancelled', block_reason=?, updated_at=? WHERE id = ?",
                (reason.strip(), time.time(), task_id),
            )
        return self.get_task(task_id)  # type: ignore[return-value]

    def claim_next(
        self,
        brain: str,
        *,
        worker_id: str = "worker-local",
        lease_seconds: float = LEASE_SECONDS,
    ) -> KanbanTask | None:
        """Atomically claim one ready task (or expired running lease) with lease owner & fencing token."""
        now = time.time()
        lease_dur = max(0.05, float(lease_seconds))
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            # Move expired running tasks that exceeded max_attempts to blocked (dead-letter)
            conn.execute(
                """
                UPDATE tasks
                SET status = 'blocked',
                    block_reason = 'Max attempts exceeded (dead-letter)',
                    lease_until = 0,
                    lease_owner = '',
                    updated_at = ?
                WHERE brain = ?
                  AND status = 'running'
                  AND lease_until > 0
                  AND lease_until < ?
                  AND attempts >= max_attempts
                """,
                (now, brain, now),
            )
            row = conn.execute(
                """
                SELECT id FROM tasks
                WHERE brain = ? AND id NOT GLOB 't_note_*' AND route <> 'personal-manual'
                  AND (
                    (status = 'ready' AND next_run_at <= ?)
                    OR (status = 'running' AND lease_until > 0 AND lease_until < ? AND attempts < max_attempts)
                  )
                ORDER BY priority DESC, created_at ASC
                LIMIT 1
                """,
                (brain, now, now),
            ).fetchone()
            if row is None:
                conn.commit()
                return None
            tid = str(row["id"])
            conn.execute(
                """
                UPDATE tasks
                SET status = 'running',
                    lease_until = ?,
                    lease_owner = ?,
                    fencing_token = fencing_token + 1,
                    heartbeat_at = ?,
                    attempts = attempts + 1,
                    updated_at = ?
                WHERE id = ?
                """,
                (now + lease_dur, worker_id, now, now, tid),
            )
            conn.commit()
        return self.get_task(tid)

    def heartbeat(
        self,
        task_id: str,
        extend_seconds: float = LEASE_SECONDS,
        *,
        fencing_token: int | None = None,
    ) -> bool:
        """Extend lease and update heartbeat timestamp if task is still running under this fencing token."""
        now = time.time()
        ext = max(0.05, float(extend_seconds))
        with self._lock, self._connect() as conn:
            if fencing_token is not None:
                cur = conn.execute(
                    """
                    UPDATE tasks
                    SET lease_until = ?, heartbeat_at = ?, updated_at = ?
                    WHERE id = ? AND status = 'running' AND fencing_token = ?
                    """,
                    (now + ext, now, now, task_id, int(fencing_token)),
                )
            else:
                cur = conn.execute(
                    """
                    UPDATE tasks
                    SET lease_until = ?, heartbeat_at = ?, updated_at = ?
                    WHERE id = ? AND status = 'running'
                    """,
                    (now + ext, now, now, task_id),
                )
            return cur.rowcount > 0

    def schedule_retry(
        self,
        task_id: str,
        *,
        reason: str = "",
        base_backoff_s: float = 2.0,
        fencing_token: int | None = None,
    ) -> KanbanTask | None:
        """Retry a task with exponential backoff, or move to dead-letter ('blocked') when max_attempts reached."""
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found")
        if fencing_token is not None and task.fencing_token != fencing_token:
            return None

        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT attempts, max_attempts FROM tasks WHERE id = ?", (task_id,)).fetchone()
            attempts = int(row["attempts"]) if row else task.attempts
            max_attempts = int(row["max_attempts"]) if row else 3
            if attempts >= max_attempts:
                conn.execute(
                    """
                    UPDATE tasks
                    SET status = 'blocked',
                        block_reason = ?,
                        lease_until = 0,
                        lease_owner = '',
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (f"Max attempts exceeded (dead-letter): {reason}".strip(), now, task_id),
                )
            else:
                delay = min(300.0, max(0.05, float(base_backoff_s)) * (2 ** max(0, attempts - 1)))
                conn.execute(
                    """
                    UPDATE tasks
                    SET status = 'ready',
                        block_reason = ?,
                        lease_until = 0,
                        lease_owner = '',
                        next_run_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (reason.strip(), now + delay, now, task_id),
                )
        return self.get_task(task_id)

    def pause_task(self, task_id: str) -> KanbanTask:
        """Pause a ready or running task so it is not claimed until resumed."""
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE tasks SET status = 'paused', lease_until = 0, updated_at = ? WHERE id = ?",
                (now, task_id),
            )
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found")
        self._emit_ws_update(task_id, "paused")
        return task

    def resume_task(self, task_id: str) -> KanbanTask:
        """Resume a paused task back to ready."""
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE tasks SET status = 'ready', updated_at = ? WHERE id = ? AND status = 'paused'",
                (now, task_id),
            )
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found")
        self._emit_ws_update(task_id, "ready")
        return task

    def save_checkpoint(self, task_id: str, checkpoint: dict[str, Any], *, fencing_token: int | None = None) -> bool:
        """Persist intermediate execution checkpoint for crash/restart recovery."""
        now = time.time()
        with self._lock, self._connect() as conn:
            if fencing_token is not None:
                cur = conn.execute(
                    "UPDATE tasks SET checkpoint_json = ?, updated_at = ? WHERE id = ? AND fencing_token = ?",
                    (json.dumps(checkpoint, ensure_ascii=False), now, task_id, int(fencing_token)),
                )
                return cur.rowcount > 0
            cur = conn.execute(
                "UPDATE tasks SET checkpoint_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(checkpoint, ensure_ascii=False), now, task_id),
            )
            return cur.rowcount > 0

    def get_checkpoint(self, task_id: str) -> dict[str, Any]:
        """Load persisted execution checkpoint for a task."""
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT checkpoint_json FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            return {}
        try:
            data = json.loads(str(row["checkpoint_json"] or "{}"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    # ---- Execution Ledger (idempotency & reconciliation) ----

    def get_operation(self, idempotency_key: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM execution_ledger WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
        if row is None:
            return None
        return {
            "operation_id": row["operation_id"],
            "idempotency_key": row["idempotency_key"],
            "task_id": row["task_id"],
            "action_name": row["action_name"],
            "status": row["status"],
            "result": json.loads(row["result_json"]) if row["result_json"] else None,
            "error": row["error"],
            "fencing_token": int(row["fencing_token"]),
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
        }

    def begin_operation(
        self,
        *,
        idempotency_key: str,
        action_name: str,
        operation_id: str = "",
        task_id: str = "",
        fencing_token: int = 0,
    ) -> tuple[bool, dict[str, Any]]:
        """Register an external operation idempotently. Returns (should_execute, ledger_record)."""
        now = time.time()
        op_id = operation_id or f"op_{uuid.uuid4().hex[:12]}"
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM execution_ledger WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
            if existing is not None:
                status = str(existing["status"])
                conn.commit()
                rec = {
                    "operation_id": existing["operation_id"],
                    "idempotency_key": existing["idempotency_key"],
                    "task_id": existing["task_id"],
                    "action_name": existing["action_name"],
                    "status": status,
                    "result": json.loads(existing["result_json"]) if existing["result_json"] else None,
                    "error": existing["error"],
                    "fencing_token": int(existing["fencing_token"]),
                }
                if status in {"succeeded", "reconciliation_required"}:
                    return False, rec
                # Previous attempt failed deterministically or crashed before completion -> allow retry under new token
                conn.execute(
                    "UPDATE execution_ledger SET status = 'pending', fencing_token = ?, error = '', updated_at = ? WHERE idempotency_key = ?",
                    (int(fencing_token), now, idempotency_key),
                )
                conn.commit()
                rec["status"] = "pending"
                return True, rec

            conn.execute(
                """
                INSERT INTO execution_ledger(
                    operation_id, idempotency_key, task_id, action_name, status, fencing_token, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'pending', ?, ?, ?)
                """,
                (op_id, idempotency_key, task_id, action_name, int(fencing_token), now, now),
            )
            conn.commit()
        return True, {
            "operation_id": op_id,
            "idempotency_key": idempotency_key,
            "task_id": task_id,
            "action_name": action_name,
            "status": "pending",
            "result": None,
            "error": "",
            "fencing_token": int(fencing_token),
        }

    def complete_operation(self, idempotency_key: str, result: Any) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE execution_ledger SET status = 'succeeded', result_json = ?, error = '', updated_at = ? WHERE idempotency_key = ?",
                (json.dumps(result, ensure_ascii=False, default=str), time.time(), idempotency_key),
            )

    def mark_operation_reconciliation_required(self, idempotency_key: str, error: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE execution_ledger SET status = 'reconciliation_required', error = ?, updated_at = ? WHERE idempotency_key = ?",
                (error[:1000], time.time(), idempotency_key),
            )

    def fail_operation(self, idempotency_key: str, error: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE execution_ledger SET status = 'failed', error = ?, updated_at = ? WHERE idempotency_key = ?",
                (error[:1000], time.time(), idempotency_key),
            )

    async def execute_with_ledger(
        self,
        *,
        idempotency_key: str,
        action_name: str,
        fn: Any,
        operation_id: str = "",
        task_id: str = "",
        fencing_token: int = 0,
        ambiguous_exceptions: tuple[type[BaseException], ...] = (TimeoutError, asyncio.TimeoutError, ConnectionError),
    ) -> dict[str, Any]:
        """Execute an external operation once per idempotency_key, entering reconciliation_required on ambiguous outcomes."""
        should_exec, rec = self.begin_operation(
            idempotency_key=idempotency_key,
            action_name=action_name,
            operation_id=operation_id,
            task_id=task_id,
            fencing_token=fencing_token,
        )
        if not should_exec:
            return rec
        try:
            res = fn()
            if asyncio.iscoroutine(res):
                res = await res
            self.complete_operation(idempotency_key, res)
            return {**rec, "status": "succeeded", "result": res}
        except ambiguous_exceptions as exc:
            self.mark_operation_reconciliation_required(idempotency_key, str(exc))
            return {**rec, "status": "reconciliation_required", "error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            self.fail_operation(idempotency_key, str(exc))
            raise

    def _emit_ws_update(self, task_id: str, status: str) -> None:
        pub = getattr(self._inbox, "_ws_publisher", None)
        if pub is not None:
            try:
                pub({"type": "kanban_updated", "task_id": task_id, "status": status})
            except Exception:  # noqa: BLE001
                pass

    async def _run_aux(
        self,
        *,
        brain: str,
        system_prompt: str,
        prompt: str,
        run_mode: str,
        session_id: str,
        override_provider: str = "",
        override_model: str = "",
    ) -> str:
        async def _invoke_role(role: str) -> str:
            provider, model = self._router.resolve_target(
                override_provider=override_provider,
                override_model=override_model,
                role=role,
            )
            engine = self._engine_override or self._router.build_engine(provider, brain=brain, run_mode=run_mode)
            tools = await self._hub.discover_schemas(brain=brain, run_mode=run_mode)
            executor = self._hub.make_executor(brain=brain, run_mode=run_mode, session_id=session_id)

            req = EngineRequest(
                session_id=session_id,
                brain=brain,
                system_prompt=system_prompt,
                messages=[{"role": "user", "content": prompt}],
                provider=provider,
                model=model,
                tools=tools,
                tool_executor=executor,
            )
            parts: list[str] = []
            final = ""
            async for ev in engine.stream(req):
                if ev.type == "text":
                    parts.append(ev.content)
                elif ev.type == "error":
                    raise RuntimeError(ev.content)
                elif ev.type == "final":
                    final = ev.content
            return (final or "".join(parts)).strip()

        try:
            return await _invoke_role("aux")
        except Exception as exc:  # noqa: BLE001
            # Fallback to main brain if aux (e.g. local-llama) is offline/unreachable
            msg = str(exc).lower()
            if self._engine_override is None and any(
                k in msg for k in ("connection", "connecterror", "refused", "unreachable", "timed out", "not running")
            ):
                return await _invoke_role("main")
            raise

    async def execute_task(
        self,
        task_id: str,
        *,
        worker_id: str = "worker-local",
        heartbeat_interval_s: float = 15.0,
    ) -> KanbanTask:
        """Run a task through Specifier -> Worker (or Workflow) -> Acceptance -> Inbox delivery with heartbeat & checkpoints."""
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found")

        if task.id.startswith("t_note_") or task.route == "personal-manual":
            raise ManualTaskError("Эту задачу выполняет человек. Запуск через ИИ недоступен.")

        now = time.time()
        with self._lock, self._connect() as conn:
            if task.status == "running" and task.fencing_token > 0:
                token = task.fencing_token
                conn.execute(
                    "UPDATE tasks SET lease_until=?, heartbeat_at=?, updated_at=? WHERE id=? AND fencing_token=?",
                    (now + LEASE_SECONDS, now, now, task_id, token),
                )
            else:
                conn.execute(
                    """
                    UPDATE tasks
                    SET status='running',
                        lease_until=?,
                        lease_owner=?,
                        fencing_token = fencing_token + 1,
                        heartbeat_at=?,
                        updated_at=?
                    WHERE id=?
                    """,
                    (now + LEASE_SECONDS, worker_id, now, now, task_id),
                )
        task = self.get_task(task_id)
        assert task is not None
        token = task.fencing_token
        self._emit_ws_update(task_id, "running")

        lease_lost = False
        stop_hb = asyncio.Event()

        async def _heartbeat_loop() -> None:
            nonlocal lease_lost
            interval = max(0.05, float(heartbeat_interval_s))
            while not stop_hb.is_set():
                try:
                    await asyncio.wait_for(stop_hb.wait(), timeout=interval)
                    break
                except asyncio.TimeoutError:
                    if not self.heartbeat(task_id, extend_seconds=LEASE_SECONDS, fencing_token=token):
                        lease_lost = True
                        break

        hb_task = asyncio.create_task(_heartbeat_loop())
        try:
            ckpt = self.get_checkpoint(task_id)

            # 1. Specifier stage (read-only) if no spec yet
            spec = task.spec
            if not spec:
                spec = await self._run_aux(
                    brain=task.brain,
                    system_prompt="You are a concise task specifier. Output 2-4 bullet acceptance criteria.",
                    prompt=f"Title: {task.title}\nDescription: {task.description}",
                    run_mode="suggest",
                    session_id=f"kanban:spec:{task.id}",
                )
                with self._lock, self._connect() as conn:
                    conn.execute(
                        "UPDATE tasks SET spec=?, updated_at=? WHERE id=? AND fencing_token=?",
                        (spec, time.time(), task.id, token),
                    )
                self.save_checkpoint(task.id, {"stage": "worker", "spec_done": True}, fencing_token=token)

            if lease_lost:
                raise RuntimeError("Task lease lost or cancelled during specifier stage")

            # 2. Worker stage (skip if already checkpointed for acceptance)
            qa_context = ""
            if task.qa_log:
                qa_lines = [f"Q: {x['question']}\nA: {x['answer']}" for x in task.qa_log]
                qa_context = "\n\nOwner clarifications:\n" + "\n".join(qa_lines)

            if ckpt.get("stage") == "acceptance" and isinstance(ckpt.get("worker_out"), str):
                worker_out = str(ckpt["worker_out"])
            elif task.route.startswith("wf:"):
                wf_slug = task.route[3:].strip()
                wf_run = await self._workflows.run(
                    brain=task.brain,
                    workflow_slug=wf_slug,
                    input_text=f"{task.title}\n{task.description}{qa_context}",
                    run_mode=task.mode,
                )
                worker_out = wf_run.final_output
            else:
                worker_prompt = (
                    f"Goal: {task.title}\nDescription: {task.description}\n\n"
                    f"Acceptance criteria:\n{spec}{qa_context}\n\n"
                    "If you genuinely cannot proceed without an answer from the owner, "
                    "start a line with `[[NEEDS_INPUT]] <your concise question>`."
                )
                worker_out = await self._run_aux(
                    brain=task.brain,
                    system_prompt="You are Jarvis autonomous Kanban worker. Execute the goal accurately and concisely.",
                    prompt=worker_prompt,
                    run_mode=task.mode,
                    session_id=f"kanban:work:{task.id}",
                )

            if lease_lost:
                raise RuntimeError("Task lease lost or cancelled during worker stage")

            # 3. Check for [[NEEDS_INPUT]] before checkpointing worker_out for acceptance
            question = extract_needs_input(worker_out)
            if question is not None:
                self.save_checkpoint(task.id, {"stage": "worker", "spec_done": True}, fencing_token=token)
                with self._lock, self._connect() as conn:
                    cur = conn.execute(
                        "UPDATE tasks SET status='blocked', block_reason=?, result=?, lease_until=0, lease_owner='', updated_at=? WHERE id=? AND fencing_token=?",
                        (question, worker_out, time.time(), task.id, token),
                    )
                if cur.rowcount > 0:
                    await self._inbox.deliver(
                        brain=task.brain,
                        source="kanban",
                        title=f"Needs input: {task.title}",
                        body=f"Task `{task.id}` paused and needs your answer:\n\n{question}",
                        owner_chat=task.owner_chat,
                    )
                return self.get_task(task.id)  # type: ignore[return-value]

            self.save_checkpoint(
                task.id,
                {"stage": "acceptance", "spec_done": True, "worker_out": worker_out},
                fencing_token=token,
            )

            # 4. Read-only acceptance check
            verdict_raw = await self._run_aux(
                brain=task.brain,
                system_prompt='You are a strict read-only QA verifier. Reply ONLY with JSON: {"pass": true|false, "reason": "..."}',
                prompt=f"Goal: {task.title}\nCriteria:\n{spec}\n\nWorker output:\n{worker_out}",
                run_mode="suggest",
                session_id=f"kanban:qa:{task.id}",
            )
            passed, reason = self._parse_acceptance(verdict_raw)
            final_status = "done" if passed else "review"
            block_reason = "" if passed else (reason or "Acceptance check failed")

            with self._lock, self._connect() as conn:
                cur = conn.execute(
                    "UPDATE tasks SET status=?, result=?, block_reason=?, lease_until=0, lease_owner='', updated_at=? WHERE id=? AND fencing_token=? AND status='running'",
                    (final_status, worker_out, block_reason, time.time(), task.id, token),
                )
            if cur.rowcount == 0:
                # Fencing token mismatch or task was cancelled/paused externally; do not overwrite!
                return self.get_task(task.id)  # type: ignore[return-value]

            self.save_checkpoint(task.id, {"stage": "completed", "final_status": final_status}, fencing_token=token)

            saved_rel_path = ""
            if passed and worker_out.strip():
                updated_task = self.get_task(task.id)
                if updated_task is not None:
                    saved_rel_path = self._save_task_to_vault(updated_task)

            summary_body = worker_out if passed else f"Needs review ({block_reason}):\n\n{worker_out}"
            if saved_rel_path:
                summary_body = f"{summary_body}\n\n---\nSaved to Second Brain: `{saved_rel_path}`"
            await self._inbox.deliver(
                brain=task.brain,
                source="kanban",
                title=f"{'Done' if passed else 'Review'}: {task.title}",
                body=summary_body,
                owner_chat=task.owner_chat,
            )
            self._emit_ws_update(task.id, final_status)
            return self.get_task(task.id)  # type: ignore[return-value]
        except asyncio.CancelledError:
            with self._lock, self._connect() as conn:
                conn.execute(
                    "UPDATE tasks SET status='cancelled', block_reason='Cancelled', lease_until=0, lease_owner='', updated_at=? WHERE id=? AND fencing_token=?",
                    (time.time(), task.id, token),
                )
            raise
        except Exception as exc:  # noqa: BLE001
            with self._lock, self._connect() as conn:
                cur = conn.execute(
                    "UPDATE tasks SET status='blocked', block_reason=?, lease_until=0, lease_owner='', updated_at=? WHERE id=? AND fencing_token=? AND status='running'",
                    (str(exc), time.time(), task.id, token),
                )
            if cur.rowcount > 0:
                await self._inbox.deliver(
                    brain=task.brain,
                    source="kanban",
                    title=f"Failed: {task.title}",
                    body=f"Task `{task.id}` encountered an error: {exc}",
                    owner_chat=task.owner_chat,
                )
            return self.get_task(task.id)  # type: ignore[return-value]
        finally:
            stop_hb.set()
            hb_task.cancel()
            try:
                await hb_task
            except BaseException:
                pass

    async def tick(self, brains: list[str]) -> list[str]:
        """Claim and execute at most one ready task per auto-enabled brain."""
        executed: list[str] = []
        for b in brains:
            if not self.is_auto_enabled(b):
                continue
            claimed = self.claim_next(b)
            if claimed is not None:
                await self.execute_task(claimed.id)
                executed.append(claimed.id)
        return executed

    @staticmethod
    def _task_vault_rel_path(task: KanbanTask) -> str:
        """Build a deterministic wiki/tasks/<id>-<slug>.md path inside the brain."""
        raw_slug = re.sub(r"[^\w\s-]", "", task.title.lower(), flags=re.UNICODE)
        slug = re.sub(r"[\s_-]+", "-", raw_slug).strip("-")[:60]
        filename = f"{task.id}-{slug}.md" if slug else f"{task.id}.md"
        return f"wiki/tasks/{filename}"

    def _save_task_to_vault(self, task: KanbanTask) -> str:
        """Persist a completed Kanban task report into Second Brain (`wiki/tasks/`)."""
        if self._vaults is None or not (task.result or "").strip():
            return ""
        rel_path = self._task_vault_rel_path(task)
        try:
            completed_iso = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(task.updated_at or time.time()))
            lines = [
                f"# {task.title}",
                "",
                f"- **Task ID:** `{task.id}`",
                f"- **Status:** `{task.status}`",
                f"- **Completed:** {completed_iso}",
            ]
            if task.description.strip():
                lines.extend(["", "## Description", "", task.description.strip()])
            lines.extend(["", "## Result", "", task.result.strip(), ""])
            self._vaults.write_text(task.brain, rel_path, "\n".join(lines))
            return rel_path
        except Exception:  # noqa: BLE001
            return ""

    def sync_done_tasks_to_vault(self, brain: str | None = None) -> list[str]:
        """Backfill already-completed Kanban tasks that are not yet saved in `wiki/tasks/`."""
        if self._vaults is None:
            return []
        saved: list[str] = []
        for task in self.list_tasks(brain=brain, limit=200):
            if task.status != "done" or not (task.result or "").strip():
                continue
            rel_path = self._task_vault_rel_path(task)
            try:
                root = self._vaults.brain_path(task.brain)
                tasks_dir = root / "wiki" / "tasks"
                already_exists = tasks_dir.exists() and any(tasks_dir.glob(f"{task.id}*.md"))
                if already_exists:
                    continue
            except Exception:  # noqa: BLE001
                continue
            written = self._save_task_to_vault(task)
            if written:
                saved.append(written)
        return saved

    @staticmethod
    def _parse_acceptance(raw: str) -> tuple[bool, str]:
        m = _JSON_OBJ_RE.search(raw or "")
        if not m:
            return True, ""
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict) and "pass" in obj:
                return bool(obj["pass"]), str(obj.get("reason") or "")
        except json.JSONDecodeError:
            pass
        return True, ""

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> KanbanTask:
        try:
            qa = json.loads(row["qa_log_json"] or "[]")
        except json.JSONDecodeError:
            qa = []
        return KanbanTask(
            id=row["id"],
            brain=row["brain"],
            title=row["title"],
            description=row["description"],
            spec=row["spec"],
            status=row["status"],
            mode=row["mode"],
            route=row["route"],
            owner_chat=row["owner_chat"],
            result=row["result"],
            block_reason=row["block_reason"],
            qa_log=qa if isinstance(qa, list) else [],
            attempts=int(row["attempts"]),
            lease_owner=str(row["lease_owner"] if "lease_owner" in row.keys() else ""),
            fencing_token=int(row["fencing_token"] if "fencing_token" in row.keys() else 0),
            next_run_at=float(row["next_run_at"] if "next_run_at" in row.keys() else 0.0),
            created_at=float(row["created_at"]),
            updated_at=float(row["updated_at"]),
        )
