"""Token and cost usage ledger split by provider, model, day, and user vs background work."""

from __future__ import annotations

import sqlite3
import threading
import time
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


def estimate_cost_usd(provider: str, model: str, input_tokens: int, output_tokens: int) -> float:
    if provider in {"local-llama", "codex-cli", "antigravity-cli"} or ":free" in (model or "").lower():
        return 0.0
    in_rate, out_rate = _DEFAULT_PRICING.get(provider, (0.50, 1.50))
    return round((input_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate, 6)


class UsageStore:
    """SQLite ledger tracking tokens and estimated cost across chat and background jobs."""

    def __init__(self, state_dir: Path) -> None:
        self._db_path = state_dir / "usage.sqlite3"
        self._lock = threading.RLock()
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
                    cost_usd REAL NOT NULL DEFAULT 0.0
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_usage_day ON usage_events(day DESC)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS budget_limits (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    daily_limit_usd REAL,
                    monthly_limit_usd REAL,
                    updated_at REAL NOT NULL DEFAULT 0
                )
                """
            )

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
    ) -> None:
        now = time.time()
        day = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        tin = max(0, int(input_tokens or 0))
        tout = max(0, int(output_tokens or 0))
        cost = (
            float(cost_usd)
            if cost_usd is not None
            else estimate_cost_usd(provider, model, tin, tout)
        )
        category = "user" if source in {"chat", "telegram", "voice", "cli"} else "background"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO usage_events(ts, day, brain, source, category, provider, model, input_tokens, output_tokens, cost_usd)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, day, brain, source, category, provider, model, tin, tout, cost),
            )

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
    ) -> dict[str, float | None]:
        """Persist daily and/or monthly AI spend limits in USD (None disables a limit)."""
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO budget_limits(id, daily_limit_usd, monthly_limit_usd, updated_at)
                VALUES (1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    daily_limit_usd = excluded.daily_limit_usd,
                    monthly_limit_usd = excluded.monthly_limit_usd,
                    updated_at = excluded.updated_at
                """,
                (daily_limit_usd, monthly_limit_usd, now),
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

    def check_budget(self, estimated_cost_usd: float = 0.0, brain: str | None = None) -> tuple[bool, str]:
        """Return (allowed, reason) against configured daily and monthly USD limits."""
        limits = self.get_budget_limits()
        daily_lim = limits.get("daily_limit_usd")
        monthly_lim = limits.get("monthly_limit_usd")
        if daily_lim is None and monthly_lim is None:
            return True, "ok"

        spend = self.get_spend(brain=brain)
        est = max(0.0, float(estimated_cost_usd or 0.0))
        if daily_lim is not None and (spend["daily_usd"] + est) > float(daily_lim):
            return False, f"Daily AI budget limit exceeded (${spend['daily_usd']:.4f} + ${est:.4f} > ${float(daily_lim):.4f})"
        if monthly_lim is not None and (spend["monthly_usd"] + est) > float(monthly_lim):
            return False, f"Monthly AI budget limit exceeded (${spend['monthly_usd']:.4f} + ${est:.4f} > ${float(monthly_lim):.4f})"
        return True, "ok"
