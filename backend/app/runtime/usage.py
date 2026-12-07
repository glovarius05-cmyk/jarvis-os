"""AI Budget Controller & Token/Cost Usage Ledger with concurrency-safe reservations and pricing."""

from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

# Conservative default USD per 1M tokens (input, output). Local Llama & :free models are $0.
_DEFAULT_PRICING: dict[str, tuple[float, float]] = {
    "local-llama": (0.0, 0.0),
    "codex-cli": (0.0, 0.0),
    "antigravity-cli": (0.0, 0.0),
    "gemini-api": (0.15, 0.60),
    "openrouter": (0.50, 1.50),
}


def estimate_cost_usd(
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    *,
    pricing_override: tuple[float, float] | None = None,
) -> float:
    if provider in {"local-llama", "ollama-mac", "codex-cli", "antigravity-cli"} or ":free" in (model or "").lower():
        return 0.0
    in_rate, out_rate = pricing_override if pricing_override is not None else _DEFAULT_PRICING.get(provider, (0.50, 1.50))
    return round((input_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate, 6)


class UsageStore:
    """SQLite ledger & concurrency-safe budget controller across chat, voice, telegram, and background jobs."""

    def __init__(self, state_dir: Path) -> None:
        self._db_path = state_dir / "usage.sqlite3"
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
                CREATE TABLE IF NOT EXISTS usage_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    day TEXT NOT NULL,
                    brain TEXT NOT NULL,
                    source TEXT NOT NULL,
                    category TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    cost_usd REAL NOT NULL DEFAULT 0.0,
                    task_id TEXT NOT NULL DEFAULT '',
                    agent_id TEXT NOT NULL DEFAULT '',
                    is_estimated INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            for ddl in (
                "ALTER TABLE usage_events ADD COLUMN task_id TEXT NOT NULL DEFAULT ''",
                "ALTER TABLE usage_events ADD COLUMN agent_id TEXT NOT NULL DEFAULT ''",
                "ALTER TABLE usage_events ADD COLUMN is_estimated INTEGER NOT NULL DEFAULT 0",
            ):
                try:
                    conn.execute(ddl)
                except sqlite3.OperationalError:
                    pass
            conn.execute("CREATE INDEX IF NOT EXISTS idx_usage_day ON usage_events(day DESC)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS budget_limits (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    daily_limit_usd REAL,
                    monthly_limit_usd REAL,
                    per_task_limit_usd REAL,
                    per_agent_limit_usd REAL,
                    max_tool_iterations INTEGER,
                    max_task_duration_s REAL,
                    alert_threshold_pct REAL NOT NULL DEFAULT 80.0,
                    updated_at REAL NOT NULL DEFAULT 0
                )
                """
            )
            for ddl in (
                "ALTER TABLE budget_limits ADD COLUMN per_task_limit_usd REAL",
                "ALTER TABLE budget_limits ADD COLUMN per_agent_limit_usd REAL",
                "ALTER TABLE budget_limits ADD COLUMN max_tool_iterations INTEGER",
                "ALTER TABLE budget_limits ADD COLUMN max_task_duration_s REAL",
                "ALTER TABLE budget_limits ADD COLUMN alert_threshold_pct REAL NOT NULL DEFAULT 80.0",
            ):
                try:
                    conn.execute(ddl)
                except sqlite3.OperationalError:
                    pass
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS budget_reservations (
                    id TEXT PRIMARY KEY,
                    ts REAL NOT NULL,
                    day TEXT NOT NULL,
                    brain TEXT NOT NULL,
                    task_id TEXT NOT NULL DEFAULT '',
                    agent_id TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'chat',
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    reserved_usd REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    expires_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_res_active ON budget_reservations(status, expires_at)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS provider_pricing (
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    input_per_1m REAL NOT NULL,
                    output_per_1m REAL NOT NULL,
                    PRIMARY KEY (provider, model)
                )
                """
            )

    def set_pricing(self, provider: str, model: str, input_per_1m: float, output_per_1m: float) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO provider_pricing(provider, model, input_per_1m, output_per_1m)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(provider, model) DO UPDATE SET
                    input_per_1m = excluded.input_per_1m,
                    output_per_1m = excluded.output_per_1m
                """,
                (provider, model or "*", float(input_per_1m), float(output_per_1m)),
            )

    def get_pricing(self, provider: str, model: str = "") -> tuple[float, float]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT input_per_1m, output_per_1m FROM provider_pricing WHERE provider = ? AND model = ?",
                (provider, model or "*"),
            ).fetchone()
            if row is None and model:
                row = conn.execute(
                    "SELECT input_per_1m, output_per_1m FROM provider_pricing WHERE provider = ? AND model = '*'",
                    (provider,),
                ).fetchone()
        if row is not None:
            return float(row["input_per_1m"]), float(row["output_per_1m"])
        return _DEFAULT_PRICING.get(provider, (0.50, 1.50))

    def record(
        self,
        *,
        brain: str,
        source: str,
        provider: str,
        model: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: float | None = None,
        task_id: str = "",
        agent_id: str = "",
        is_estimated: bool | None = None,
    ) -> None:
        now = time.time()
        day = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        tin = max(0, int(input_tokens or 0))
        tout = max(0, int(output_tokens or 0))
        estimated_flag = bool(is_estimated) if is_estimated is not None else (cost_usd is None and (tin > 0 or tout > 0))
        pricing = self.get_pricing(provider, model)
        cost = (
            float(cost_usd)
            if cost_usd is not None
            else estimate_cost_usd(provider, model, tin, tout, pricing_override=pricing)
        )
        category = "user" if source in {"chat", "telegram", "voice", "cli"} else "background"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO usage_events(
                    ts, day, brain, source, category, provider, model,
                    input_tokens, output_tokens, cost_usd, task_id, agent_id, is_estimated
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, day, brain, source, category, provider, model, tin, tout, cost, task_id, agent_id, 1 if estimated_flag else 0),
            )

    def list_history(self, *, limit: int = 50, brain: str | None = None) -> list[dict[str, Any]]:
        lim = max(1, min(int(limit), 500))
        with self._lock, self._connect() as conn:
            if brain:
                rows = conn.execute(
                    "SELECT * FROM usage_events WHERE brain = ? ORDER BY ts DESC LIMIT ?",
                    (brain, lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM usage_events ORDER BY ts DESC LIMIT ?",
                    (lim,),
                ).fetchall()
        return [
            {
                "id": r["id"],
                "ts": r["ts"],
                "day": r["day"],
                "brain": r["brain"],
                "source": r["source"],
                "category": r["category"],
                "provider": r["provider"],
                "model": r["model"],
                "input_tokens": int(r["input_tokens"]),
                "output_tokens": int(r["output_tokens"]),
                "cost_usd": float(r["cost_usd"]),
                "task_id": r["task_id"],
                "agent_id": r["agent_id"],
                "is_estimated": bool(r["is_estimated"]),
            }
            for r in rows
        ]

    def summary(self, *, days: int = 30, brain: str | None = None) -> dict[str, Any]:
        cutoff = time.time() - max(1, days) * 86400.0
        where = "WHERE ts >= ?" + (" AND brain = ?" if brain else "")
        params: list[Any] = [cutoff] + ([brain] if brain else [])

        with self._lock, self._connect() as conn:
            totals_row = conn.execute(
                f"""
                SELECT COUNT(*) AS calls,
                       COALESCE(SUM(input_tokens), 0) AS input_tokens,
                       COALESCE(SUM(output_tokens), 0) AS output_tokens,
                       COALESCE(SUM(cost_usd), 0.0) AS cost_usd
                FROM usage_events {where}
                """,
                params,
            ).fetchone()

            by_category = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT category, COUNT(*) AS calls,
                           COALESCE(SUM(input_tokens), 0) AS input_tokens,
                           COALESCE(SUM(output_tokens), 0) AS output_tokens,
                           COALESCE(SUM(cost_usd), 0.0) AS cost_usd
                    FROM usage_events {where}
                    GROUP BY category
                    """,
                    params,
                ).fetchall()
            ]

            by_provider = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT provider, model, COUNT(*) AS calls,
                           COALESCE(SUM(input_tokens), 0) AS input_tokens,
                           COALESCE(SUM(output_tokens), 0) AS output_tokens,
                           COALESCE(SUM(cost_usd), 0.0) AS cost_usd
                    FROM usage_events {where}
                    GROUP BY provider, model
                    ORDER BY calls DESC
                    """,
                    params,
                ).fetchall()
            ]

        return {
            "days": days,
            "totals": dict(totals_row) if totals_row else {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0},
            "by_category": by_category,
            "by_provider": by_provider,
        }

    def set_budget_limits(
        self,
        *,
        daily_limit_usd: float | None = None,
        monthly_limit_usd: float | None = None,
        per_task_limit_usd: float | None = None,
        per_agent_limit_usd: float | None = None,
        max_tool_iterations: int | None = None,
        max_task_duration_s: float | None = None,
        alert_threshold_pct: float = 80.0,
    ) -> dict[str, Any]:
        """Persist daily, monthly, per-task, per-agent USD limits and execution bounds."""
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO budget_limits(
                    id, daily_limit_usd, monthly_limit_usd, per_task_limit_usd,
                    per_agent_limit_usd, max_tool_iterations, max_task_duration_s,
                    alert_threshold_pct, updated_at
                )
                VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    daily_limit_usd = excluded.daily_limit_usd,
                    monthly_limit_usd = excluded.monthly_limit_usd,
                    per_task_limit_usd = excluded.per_task_limit_usd,
                    per_agent_limit_usd = excluded.per_agent_limit_usd,
                    max_tool_iterations = excluded.max_tool_iterations,
                    max_task_duration_s = excluded.max_task_duration_s,
                    alert_threshold_pct = excluded.alert_threshold_pct,
                    updated_at = excluded.updated_at
                """,
                (
                    daily_limit_usd,
                    monthly_limit_usd,
                    per_task_limit_usd,
                    per_agent_limit_usd,
                    max_tool_iterations,
                    max_task_duration_s,
                    float(alert_threshold_pct),
                    now,
                ),
            )
        return self.get_budget_limits()

    def get_budget_limits(self) -> dict[str, float | None]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT daily_limit_usd, monthly_limit_usd FROM budget_limits WHERE id = 1").fetchone()
        if row is None:
            return {"daily_limit_usd": None, "monthly_limit_usd": None}
        return {
            "daily_limit_usd": row["daily_limit_usd"],
            "monthly_limit_usd": row["monthly_limit_usd"],
        }

    def get_extended_budget_limits(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM budget_limits WHERE id = 1").fetchone()
        if row is None:
            return {
                "daily_limit_usd": None,
                "monthly_limit_usd": None,
                "per_task_limit_usd": None,
                "per_agent_limit_usd": None,
                "max_tool_iterations": None,
                "max_task_duration_s": None,
                "alert_threshold_pct": 80.0,
            }
        return {
            "daily_limit_usd": row["daily_limit_usd"],
            "monthly_limit_usd": row["monthly_limit_usd"],
            "per_task_limit_usd": row["per_task_limit_usd"],
            "per_agent_limit_usd": row["per_agent_limit_usd"],
            "max_tool_iterations": row["max_tool_iterations"],
            "max_task_duration_s": row["max_task_duration_s"],
            "alert_threshold_pct": float(row["alert_threshold_pct"] if row["alert_threshold_pct"] is not None else 80.0),
        }

    def get_spend(self, brain: str | None = None) -> dict[str, float]:
        now = time.time()
        today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        month_prefix = datetime.fromtimestamp(now).strftime("%Y-%m-")
        with self._lock, self._connect() as conn:
            if brain:
                d_row = conn.execute(
                    "SELECT COALESCE(SUM(cost_usd), 0.0) AS c FROM usage_events WHERE day = ? AND brain = ?",
                    (today, brain),
                ).fetchone()
                m_row = conn.execute(
                    "SELECT COALESCE(SUM(cost_usd), 0.0) AS c FROM usage_events WHERE day LIKE ? AND brain = ?",
                    (f"{month_prefix}%", brain),
                ).fetchone()
            else:
                d_row = conn.execute(
                    "SELECT COALESCE(SUM(cost_usd), 0.0) AS c FROM usage_events WHERE day = ?",
                    (today,),
                ).fetchone()
                m_row = conn.execute(
                    "SELECT COALESCE(SUM(cost_usd), 0.0) AS c FROM usage_events WHERE day LIKE ?",
                    (f"{month_prefix}%",),
                ).fetchone()
        return {
            "daily_usd": round(float(d_row["c"] if d_row else 0.0), 6),
            "monthly_usd": round(float(m_row["c"] if m_row else 0.0), 6),
        }

    def check_budget(
        self,
        estimated_cost_usd: float = 0.0,
        brain: str | None = None,
        *,
        task_id: str = "",
        agent_id: str = "",
    ) -> tuple[bool, str]:
        """Return (allowed, reason) against daily, monthly, per-task, and per-agent USD limits."""
        limits = self.get_extended_budget_limits()
        daily_lim = limits.get("daily_limit_usd")
        monthly_lim = limits.get("monthly_limit_usd")
        task_lim = limits.get("per_task_limit_usd")
        agent_lim = limits.get("per_agent_limit_usd")
        if all(x is None for x in (daily_lim, monthly_lim, task_lim, agent_lim)):
            return True, "ok"

        now = time.time()
        today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        month_prefix = datetime.fromtimestamp(now).strftime("%Y-%m-")
        est = max(0.0, float(estimated_cost_usd or 0.0))

        with self._lock, self._connect() as conn:
            res_daily = float(
                conn.execute(
                    "SELECT COALESCE(SUM(reserved_usd), 0.0) AS c FROM budget_reservations WHERE status = 'active' AND expires_at > ? AND day = ?",
                    (now, today),
                ).fetchone()["c"]
            )
            res_monthly = float(
                conn.execute(
                    "SELECT COALESCE(SUM(reserved_usd), 0.0) AS c FROM budget_reservations WHERE status = 'active' AND expires_at > ? AND day LIKE ?",
                    (now, f"{month_prefix}%"),
                ).fetchone()["c"]
            )

            spend = self.get_spend(brain=brain)
            if daily_lim is not None and (spend["daily_usd"] + res_daily + est) > float(daily_lim):
                return False, f"Daily AI budget limit exceeded (${spend['daily_usd'] + res_daily:.4f} + ${est:.4f} > ${float(daily_lim):.4f})"
            if monthly_lim is not None and (spend["monthly_usd"] + res_monthly + est) > float(monthly_lim):
                return False, f"Monthly AI budget limit exceeded (${spend['monthly_usd'] + res_monthly:.4f} + ${est:.4f} > ${float(monthly_lim):.4f})"

            if task_lim is not None and task_id:
                t_spent = float(
                    conn.execute(
                        "SELECT COALESCE(SUM(cost_usd), 0.0) AS c FROM usage_events WHERE task_id = ?",
                        (task_id,),
                    ).fetchone()["c"]
                )
                t_res = float(
                    conn.execute(
                        "SELECT COALESCE(SUM(reserved_usd), 0.0) AS c FROM budget_reservations WHERE status = 'active' AND expires_at > ? AND task_id = ?",
                        (now, task_id),
                    ).fetchone()["c"]
                )
                if (t_spent + t_res + est) > float(task_lim):
                    return False, f"Per-task AI budget limit exceeded (${t_spent + t_res:.4f} + ${est:.4f} > ${float(task_lim):.4f})"

            if agent_lim is not None and agent_id:
                a_spent = float(
                    conn.execute(
                        "SELECT COALESCE(SUM(cost_usd), 0.0) AS c FROM usage_events WHERE agent_id = ? AND day = ?",
                        (agent_id, today),
                    ).fetchone()["c"]
                )
                a_res = float(
                    conn.execute(
                        "SELECT COALESCE(SUM(reserved_usd), 0.0) AS c FROM budget_reservations WHERE status = 'active' AND expires_at > ? AND agent_id = ? AND day = ?",
                        (now, agent_id, today),
                    ).fetchone()["c"]
                )
                if (a_spent + a_res + est) > float(agent_lim):
                    return False, f"Per-agent AI budget limit exceeded (${a_spent + a_res:.4f} + ${est:.4f} > ${float(agent_lim):.4f})"

        return True, "ok"

    def reserve_budget(
        self,
        *,
        estimated_cost_usd: float,
        brain: str,
        provider: str,
        model: str,
        source: str = "chat",
        task_id: str = "",
        agent_id: str = "",
        ttl_s: float = 300.0,
    ) -> tuple[bool, str, str]:
        """Atomically check budget limits and reserve estimated USD under SQLite BEGIN IMMEDIATE lock."""
        now = time.time()
        today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        rid = f"res_{uuid.uuid4().hex[:12]}"
        est = max(0.0, float(estimated_cost_usd or 0.0))

        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            # Prune expired active reservations first
            conn.execute(
                "UPDATE budget_reservations SET status = 'expired' WHERE status = 'active' AND expires_at <= ?",
                (now,),
            )
            allowed, reason = self.check_budget(est, brain=None, task_id=task_id, agent_id=agent_id)
            if not allowed:
                conn.commit()
                return False, reason, ""
            conn.execute(
                """
                INSERT INTO budget_reservations(
                    id, ts, day, brain, task_id, agent_id, source, provider, model, reserved_usd, status, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
                """,
                (rid, now, today, brain, task_id, agent_id, source, provider, model, est, now + max(10.0, float(ttl_s))),
            )
            conn.commit()
        return True, "ok", rid

    def reconcile_reservation(
        self,
        reservation_id: str,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        actual_cost_usd: float | None = None,
        is_estimated: bool = False,
    ) -> None:
        """Close an active reservation and record actual (or estimated) cost in usage_events."""
        if not reservation_id:
            return
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM budget_reservations WHERE id = ?", (reservation_id,)
            ).fetchone()
            if row is None or row["status"] != "active":
                return
            conn.execute(
                "UPDATE budget_reservations SET status = 'reconciled' WHERE id = ?",
                (reservation_id,),
            )
        self.record(
            brain=row["brain"],
            source=row["source"],
            provider=row["provider"],
            model=row["model"],
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=actual_cost_usd,
            task_id=row["task_id"],
            agent_id=row["agent_id"],
            is_estimated=is_estimated,
        )

    def release_reservation(self, reservation_id: str) -> None:
        """Release an unused reservation without recording spend."""
        if not reservation_id:
            return
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE budget_reservations SET status = 'released' WHERE id = ? AND status = 'active'",
                (reservation_id,),
            )

    def get_alerts(self, brain: str | None = None) -> list[dict[str, Any]]:
        limits = self.get_extended_budget_limits()
        spend = self.get_spend(brain=brain)
        threshold = float(limits.get("alert_threshold_pct") or 80.0) / 100.0
        alerts: list[dict[str, Any]] = []
        for scope, lim_key, spent_key in (
            ("daily", "daily_limit_usd", "daily_usd"),
            ("monthly", "monthly_limit_usd", "monthly_usd"),
        ):
            lim = limits.get(lim_key)
            if lim is not None and float(lim) > 0:
                ratio = spend[spent_key] / float(lim)
                if ratio >= threshold:
                    alerts.append(
                        {
                            "scope": scope,
                            "spent_usd": spend[spent_key],
                            "limit_usd": float(lim),
                            "utilization_pct": round(ratio * 100.0, 1),
                        }
                    )
        return alerts
