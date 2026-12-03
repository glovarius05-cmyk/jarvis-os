"""Negative and positive tests for PR-02: Unified Security Gateway (L0-L5, fail-closed, ExecutionContext)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.brain.vault import VaultManager
from app.hub.approval import ApprovalManager
from app.hub.gateway import MCPHubGateway
from app.hub.permissions import (
    ExecutionContext,
    PermLevel,
    SecurityLevel,
    mode_to_level,
)
from app.integrations.models import ActionDef, RiskLevel
from app.integrations.policy import IntegrationPolicy
from app.security.secrets import SecretStore


def _make_action(action_id: str, risk: RiskLevel) -> ActionDef:
    return ActionDef(
        id=action_id,
        provider_id="gmail",
        name=action_id,
        description="test action",
        parameters={"type": "object", "properties": {}},
        risk_level=risk,
    )


def test_unknown_run_mode_downgrades_to_readonly() -> None:
    assert mode_to_level("unknown_mode") == PermLevel.READONLY
    assert mode_to_level("bypass") == PermLevel.READONLY
    assert mode_to_level("") == PermLevel.READONLY
    assert mode_to_level(None) == PermLevel.READONLY

    ctx = ExecutionContext.from_params(run_mode="evil_mode", source="rest_api")
    assert ctx.run_mode == "suggest"
    assert ctx.security_level == SecurityLevel.L0_OBSERVE


@pytest.mark.asyncio
async def test_integration_policy_fail_closed_when_approval_manager_missing() -> None:
    policy = IntegrationPolicy(approval_manager=None)
    sensitive = _make_action("gmail_send_draft", RiskLevel.SENSITIVE)

    ok, reason = await policy.check_approval(
        action=sensitive,
        args={"draft_id": "d1"},
        account_id="acc1",
        account_identifier="user@example.com",
        session_id="s1",
        brain="Brain Default",
        run_mode="full",
    )
    assert ok is False
    assert "fail-closed" in reason.lower() or "unavailable" in reason.lower()

    write_act = _make_action("drive_create_folder", RiskLevel.WRITE)
    ok_w, reason_w = await policy.check_approval(
        action=write_act,
        args={"name": "test"},
        account_id="acc1",
        account_identifier="user@example.com",
        session_id="s1",
        brain="Brain Default",
        run_mode="full",
        approval_config={"require_for_write_tools": True},
    )
    assert ok_w is False
    assert "fail-closed" in reason_w.lower() or "unavailable" in reason_w.lower()


@pytest.mark.asyncio
async def test_integration_policy_auto_approve_cannot_bypass_sensitive() -> None:
    approvals = ApprovalManager(default_timeout_s=5.0)
    policy = IntegrationPolicy(approval_manager=approvals)
    sensitive = _make_action("gmail_send_draft", RiskLevel.SENSITIVE)

    # Attempt to bypass SENSITIVE via auto_approve_tools; must still request approval and fail on deny/timeout
    async def _deny_on_notify(payload: dict[str, Any]) -> None:
        if payload.get("type") == "approval_request":
            await approvals.resolve(payload["approval_id"], approved=False)

    approvals.add_notifier(_deny_on_notify)

    ok, reason = await policy.check_approval(
        action=sensitive,
        args={"draft_id": "d1"},
        account_id="acc1",
        account_identifier="user@example.com",
        session_id="s1",
        brain="Brain Default",
        run_mode="full",
        approval_config={"auto_approve_tools": ["gmail_send_draft"]},
    )
    assert ok is False
    assert "отклонено" in reason.lower() or "denied" in reason.lower()


@pytest.mark.asyncio
async def test_integration_policy_denies_unknown_run_mode() -> None:
    approvals = ApprovalManager(default_timeout_s=5.0)
    policy = IntegrationPolicy(approval_manager=approvals)
    write_act = _make_action("drive_create_folder", RiskLevel.WRITE)

    ok, reason = await policy.check_approval(
        action=write_act,
        args={"name": "test"},
        account_id="acc1",
        account_identifier="user@example.com",
        session_id="s1",
        brain="Brain Default",
        run_mode="superadmin_bypass",
    )
    assert ok is False
    assert "L0_OBSERVE" in reason


@pytest.mark.asyncio
async def test_gateway_fail_closed_and_execution_context_permissions(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    brains_dir = tmp_path / "brains"
    vaults = VaultManager(brains_dir)
    vaults.ensure_brain("Brain Default")
    secrets = SecretStore(state_dir)
    hub = MCPHubGateway(
        code_dir=tmp_path,
        state_dir=state_dir,
        port=7777,
        vaults=vaults,
        secrets_store=secrets,
    )
    # No ApprovalManager attached -> destructive action or require_for_full_tools must fail-closed
    # Test unknown run_mode downgrades to L0_OBSERVE and blocks vault_write (SAFE / L2)
    denied_unknown = await hub.call_tool(
        name="vault_write",
        args={"path": "notes/test.md", "content": "hi"},
        brain="Brain Default",
        run_mode="invalid_mode",
        session_id="s1",
    )
    assert denied_unknown.startswith("ERROR: Permission denied")

    # Test ExecutionContext explicit deny list blocks even readonly tools
    ctx_deny = ExecutionContext.from_params(
        identity="user-1",
        session_id="s1",
        brain="Brain Default",
        source="web_chat",
        run_mode="full",
        tool_permissions={"deny": ["vault_list"]},
    )
    denied_ctx = await hub.call_tool(
        name="vault_list",
        args={},
        brain="Brain Default",
        context=ctx_deny,
    )
    assert denied_ctx.startswith("ERROR: Permission denied")

    # Test AuditEntry records operation_id, actor_id, security_level
    recent = hub.audit.recent(limit=5)
    assert len(recent) >= 2
    assert recent[0]["operation_id"] == ctx_deny.operation_id
    assert recent[0]["actor_id"] == "user-1"
    assert "security_level" in recent[0]
