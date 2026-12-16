"""Hard permission enforcement and JSONL audit logging for the MCP Hub.

Why this exists: Prompt instructions alone are not a security boundary. Every tool call
(whether from an API engine in-process or a CLI engine over /hub/mcp) passes through
this gate before execution, applying min(connection_perm, run_mode) in Python code.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
from typing import Any


class SecurityLevel(IntEnum):
    """Granular L0-L5 security levels for Unified Security Gateway."""

    L0_OBSERVE = 0
    L1_DRAFT = 1
    L2_INTERNAL_WRITE = 2
    L3_EXTERNAL_WRITE = 3
    L4_CRITICAL = 4
    L5_ADMINISTRATOR = 5

    @classmethod
    def parse(cls, value: str | None, default: SecurityLevel | None = None) -> SecurityLevel:
        fallback = cls.L0_OBSERVE if default is None else default
        v = (value or "").strip().lower()
        mapping = {
            "l0": cls.L0_OBSERVE,
            "observe": cls.L0_OBSERVE,
            "readonly": cls.L0_OBSERVE,
            "read": cls.L0_OBSERVE,
            "suggest": cls.L0_OBSERVE,
            "l1": cls.L1_DRAFT,
            "draft": cls.L1_DRAFT,
            "l2": cls.L2_INTERNAL_WRITE,
            "internal_write": cls.L2_INTERNAL_WRITE,
            "safe": cls.L2_INTERNAL_WRITE,
            "auto": cls.L2_INTERNAL_WRITE,
            "l3": cls.L3_EXTERNAL_WRITE,
            "external_write": cls.L3_EXTERNAL_WRITE,
            "write": cls.L3_EXTERNAL_WRITE,
            "full": cls.L3_EXTERNAL_WRITE,
            "l4": cls.L4_CRITICAL,
            "critical": cls.L4_CRITICAL,
            "sensitive": cls.L4_CRITICAL,
            "l5": cls.L5_ADMINISTRATOR,
            "admin": cls.L5_ADMINISTRATOR,
            "administrator": cls.L5_ADMINISTRATOR,
        }
        return mapping.get(v, fallback)

    def to_perm_level(self) -> PermLevel:
        if self <= SecurityLevel.L0_OBSERVE:
            return PermLevel.READONLY
        if self <= SecurityLevel.L2_INTERNAL_WRITE:
            return PermLevel.SAFE
        return PermLevel.FULL

    def requires_approval(self) -> bool:
        return self >= SecurityLevel.L4_CRITICAL

    @classmethod
    def from_perm_level(cls, perm: PermLevel) -> SecurityLevel:
        if perm <= PermLevel.READONLY:
            return cls.L0_OBSERVE
        if perm == PermLevel.SAFE:
            return cls.L2_INTERNAL_WRITE
        return cls.L3_EXTERNAL_WRITE


class PermLevel(IntEnum):
    READONLY = 0
    SAFE = 1
    FULL = 2

    @classmethod
    def parse(cls, value: str | None, default: PermLevel | None = None) -> PermLevel:
        fallback = cls.READONLY if default is None else default
        v = (value or "").strip().lower()
        mapping = {
            "readonly": cls.READONLY,
            "read": cls.READONLY,
            "suggest": cls.READONLY,
            "safe": cls.SAFE,
            "auto": cls.SAFE,
            "full": cls.FULL,
        }
        return mapping.get(v, fallback)

    def label(self) -> str:
        return {
            PermLevel.READONLY: "readonly",
            PermLevel.SAFE: "safe",
            PermLevel.FULL: "full",
        }[self]


def checked_chat_mode(mode: str) -> str:
    """Only explicit opt-in can elevate a chat. An optional operator cap also binds CLI MCP."""
    levels = {"suggest": 0, "auto": 1, "full": 2}
    if mode in ("consensus", "debate", "orchestrator"):
        return mode  # text modes have no tool elevation
    normalized = mode if mode in levels else "suggest"
    ceiling = os.getenv("JARVIS_CHAT_MODE_CEILING", "full").strip().lower()
    if levels[normalized] > levels.get(ceiling, 0):
        raise ValueError("Этот режим отключён на сервере. Выберите Suggest.")
    return normalized


def mode_to_level(run_mode: str | None) -> PermLevel:
    """Convert run mode ('suggest' | 'auto' | 'full' | l0..l5) to maximum allowed PermLevel.

    Unknown or missing modes safely downgrade to READONLY (never FULL).
    """
    return PermLevel.parse(run_mode, default=PermLevel.READONLY)


@dataclass(frozen=True)
class ExecutionContext:
    """Unified security and execution context passed across all channels, runtime, and tools."""

    identity: str = "owner"
    session_id: str = "default"
    brain: str = "Brain Default"
    source: str = "system"
    run_mode: str = "auto"
    security_level: SecurityLevel = SecurityLevel.L2_INTERNAL_WRITE
    tool_permissions: dict[str, Any] = field(default_factory=dict)
    account_context: dict[str, Any] = field(default_factory=dict)
    operation_id: str = field(default_factory=lambda: f"op_{uuid.uuid4().hex[:12]}")

    @classmethod
    def from_params(
        cls,
        *,
        identity: str = "owner",
        session_id: str = "default",
        brain: str = "Brain Default",
        source: str = "system",
        run_mode: str | None = "auto",
        tool_permissions: dict[str, Any] | None = None,
        account_context: dict[str, Any] | None = None,
        operation_id: str | None = None,
    ) -> ExecutionContext:
        sec_lvl = SecurityLevel.parse(run_mode, default=SecurityLevel.L0_OBSERVE)
        raw_mode = (run_mode or "").strip().lower()
        # Normalize unknown modes safely to read-only ('suggest')
        known_modes = {
            "suggest", "readonly", "read", "observe", "l0",
            "l1", "draft",
            "auto", "safe", "internal_write", "l2",
            "full", "write", "external_write", "l3",
            "critical", "sensitive", "l4",
            "admin", "administrator", "l5",
            "consensus", "debate",
        }
        norm_mode = raw_mode if raw_mode in known_modes else "suggest"
        if norm_mode in {"consensus", "debate"}:
            sec_lvl = SecurityLevel.L0_OBSERVE
        return cls(
            identity=identity or "owner",
            session_id=session_id or "default",
            brain=brain or "Brain Default",
            source=source or "system",
            run_mode=norm_mode,
            security_level=sec_lvl,
            tool_permissions=dict(tool_permissions or {}),
            account_context=dict(account_context or {}),
            operation_id=operation_id or f"op_{uuid.uuid4().hex[:12]}",
        )


def evaluate_security_gate(
    *,
    tool_name: str,
    required: str | PermLevel | SecurityLevel,
    connection_perm: str | PermLevel,
    context: ExecutionContext,
) -> tuple[bool, str, SecurityLevel]:
    """Evaluate L0-L5 security policy + per-context tool permissions."""
    perms = context.tool_permissions or {}
    deny_list = set(perms.get("deny") or [])
    if tool_name in deny_list:
        return False, f"Permission denied: tool '{tool_name}' is explicitly denied in ExecutionContext.", SecurityLevel.L0_OBSERVE

    allow_list = perms.get("allow")
    if isinstance(allow_list, (list, tuple, set)) and len(allow_list) > 0 and tool_name not in allow_list:
        return False, f"Permission denied: tool '{tool_name}' is not in ExecutionContext allowlist.", SecurityLevel.L0_OBSERVE

    if isinstance(required, SecurityLevel):
        req_sec = required
        req_perm = required.to_perm_level()
    else:
        req_perm = required if isinstance(required, PermLevel) else PermLevel.parse(required, PermLevel.FULL)
        req_sec = SecurityLevel.from_perm_level(req_perm)

    eff_sec = min(context.security_level, SecurityLevel.from_perm_level(
        connection_perm if isinstance(connection_perm, PermLevel) else PermLevel.parse(connection_perm, PermLevel.READONLY)
    ))
    max_level_override = perms.get("max_level")
    if max_level_override is not None:
        eff_sec = min(eff_sec, SecurityLevel.parse(str(max_level_override), default=SecurityLevel.L0_OBSERVE))

    if req_sec <= eff_sec:
        return True, f"allowed ({req_sec.name} <= {eff_sec.name})", eff_sec

    return (
        False,
        (
            f"Permission denied by MCP Hub: tool requires '{req_perm.label()}' ({req_sec.name}), "
            f"but effective level is '{eff_sec.to_perm_level().label()}' ({eff_sec.name}) "
            f"(tool={tool_name}, source={context.source}, run_mode={context.run_mode}, conn_perm={connection_perm})."
        ),
        eff_sec,
    )


def effective_level(connection_perm: str | PermLevel, run_mode: str | PermLevel) -> PermLevel:
    """Apply the stricter of connection permission and current run mode."""
    c_lvl = connection_perm if isinstance(connection_perm, PermLevel) else PermLevel.parse(connection_perm, PermLevel.READONLY)
    r_lvl = run_mode if isinstance(run_mode, PermLevel) else mode_to_level(run_mode)
    return PermLevel(min(int(c_lvl), int(r_lvl)))


def is_tool_allowed(
    *,
    required: str | PermLevel,
    connection_perm: str | PermLevel,
    run_mode: str | PermLevel,
) -> tuple[bool, str]:
    req = required if isinstance(required, PermLevel) else PermLevel.parse(required, PermLevel.FULL)
    eff = effective_level(connection_perm, run_mode)
    if req <= eff:
        return True, f"allowed ({req.label()} <= {eff.label()})"
    return (
        False,
        (
            f"Permission denied by MCP Hub: tool requires '{req.label()}', "
            f"but effective level is '{eff.label()}' (run_mode={run_mode}, conn_perm={connection_perm})."
        ),
    )


@dataclass(frozen=True)
class AuditEntry:
    ts: float
    brain: str
    session_id: str
    run_mode: str
    tool: str
    source: str
    allowed: bool
    reason: str
    duration_ms: float = 0.0
    operation_id: str = ""
    actor_id: str = ""
    security_level: str = ""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "ts": round(self.ts, 3),
            "brain": self.brain,
            "session_id": self.session_id,
            "run_mode": self.run_mode,
            "tool": self.tool,
            "source": self.source,
            "allowed": self.allowed,
            "reason": self.reason,
            "duration_ms": round(self.duration_ms, 2),
        }
        if self.operation_id:
            out["operation_id"] = self.operation_id
        if self.actor_id:
            out["actor_id"] = self.actor_id
        if self.security_level:
            out["security_level"] = self.security_level
        return out


class AuditLogger:
    """Append-only JSONL audit log for every tool invocation."""

    def __init__(self, state_dir: Path) -> None:
        self._path = state_dir / "mcp_audit.jsonl"
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self._path

    def record(self, entry: AuditEntry) -> None:
        line = json.dumps(entry.to_dict(), ensure_ascii=False) + "\n"
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as fh:
                fh.write(line)

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        if not self._path.exists():
            return []
        with self._lock:
            lines = self._path.read_text(encoding="utf-8", errors="replace").splitlines()
        out: list[dict[str, Any]] = []
        for raw in reversed(lines[-max(1, min(limit, 500)) :]):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    out.append(parsed)
            except json.JSONDecodeError:
                continue
        return out
