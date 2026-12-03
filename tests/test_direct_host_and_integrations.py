"""Tests for direct-host production deployment, Integration Engine reliability, and encrypted backup runner."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.hub.approval import ApprovalManager
from app.integrations.executor import IntegrationExecutor
from app.integrations.models import AccountStatus, ActionDef, ConnectedAccount, ProviderMeta, RiskLevel
from app.integrations.oauth import OAuthEngine
from app.integrations.policy import IntegrationPolicy
from app.integrations.providers.base import BaseProvider
from app.integrations.providers.gmail import GmailProvider
from app.integrations.registry import IntegrationRegistry
from app.integrations.storage import IntegrationStorage
from app.runtime.backup import BackupManager
from app.security.secrets import SecretStore


def _seed_gmail_account(
    storage: IntegrationStorage,
    account_id: str,
    email: str,
    *,
    scopes: list[str] | None = None,
) -> ConnectedAccount:
    acc = ConnectedAccount(
        id=account_id,
        provider_id="gmail",
        account_name=email,
        account_identifier=email,
        status=AccountStatus.CONNECTED,
        scopes=scopes
        or [
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/gmail.compose",
            "https://www.googleapis.com/auth/gmail.send",
        ],
        created_at=time.time(),
        updated_at=time.time(),
        last_verified_at=time.time(),
    )
    storage.save_account(acc)
    storage.save_credentials(
        account_id,
        access_token=f"tok_{account_id}",
        refresh_token=f"ref_{account_id}",
        expires_at=time.time() + 3600,
    )
    return acc


def test_direct_host_scripts_and_systemd_units() -> None:
    root = Path(__file__).resolve().parent.parent
    install_sh = (root / "scripts" / "install.sh").read_text(encoding="utf-8")
    run_sh = (root / "run.sh").read_text(encoding="utf-8")
    service_unit = (root / "deploy" / "systemd" / "jarvis.service").read_text(encoding="utf-8")
    backup_unit = (root / "deploy" / "systemd" / "jarvis-backup.service").read_text(encoding="utf-8")
    backup_timer = (root / "deploy" / "systemd" / "jarvis-backup.timer").read_text(encoding="utf-8")

    # Install script must fail loudly (no || true hiding errors) and use npm ci (lockfile)
    assert "|| true" not in install_sh
    assert "npm ci" in install_sh
    assert 'rm -f "$ROOT_DIR/.venv/.installed"' in install_sh

    # run.sh separates install from launch and never hides pip errors
    assert "|| true" not in run_sh
    assert "--no-install" in run_sh
    assert "--install-only" in run_sh

    # systemd unit: unprivileged user, localhost bind, production env, no Composio, journald
    assert "User=jarvis" in service_unit
    assert "Group=jarvis" in service_unit
    assert 'Environment="JARVIS_ENV=production"' in service_unit
    assert 'Environment="JARVIS_HOST=127.0.0.1"' in service_unit
    assert 'Environment="JARVIS_DISABLE_COMPOSIO=1"' in service_unit
    assert "StandardOutput=journal" in service_unit
    assert "Restart=on-failure" in service_unit
    assert "pip install" not in service_unit and "npm " not in service_unit

    assert "--require-encryption" in backup_unit
    assert "OnCalendar=" in backup_timer


@pytest.mark.asyncio
async def test_integration_approval_unavailable_and_multi_account_ambiguity(tmp_path: Path) -> None:
    secrets = SecretStore(tmp_path / "state")
    storage = IntegrationStorage(tmp_path / "state" / "integrations.sqlite3", secrets)
    oauth = OAuthEngine(storage)
    registry = IntegrationRegistry()
    registry.register_provider(GmailProvider())

    _seed_gmail_account(storage, "acc_1", "one@example.com")
    _seed_gmail_account(storage, "acc_2", "two@example.com")

    # 1. ApprovalManager unavailable -> SENSITIVE action (gmail_send_draft) fails closed
    policy_no_appr = IntegrationPolicy(approval_manager=None)
    exec_no_appr = IntegrationExecutor(registry, storage, oauth, policy_no_appr)
    res_denied = await exec_no_appr.execute_structured(
        "gmail_send_draft",
        {"to": "a@b.com", "subject": "Hi", "body": "Test", "draft_id": "d_1"},
        account_id="acc_1",
        run_mode="full",
    )
    assert res_denied.status == "denied"
    assert "ApprovalManager unavailable" in res_denied.error

    # 2. Ambiguous multi-account selection without account_id -> denied
    appr_mgr = ApprovalManager(state_dir=tmp_path / "state")
    policy_with_appr = IntegrationPolicy(approval_manager=appr_mgr)
    exec_multi = IntegrationExecutor(registry, storage, oauth, policy_with_appr)
    res_amb = await exec_multi.execute_structured(
        "gmail_send_draft",
        {"to": "a@b.com", "subject": "Hi", "body": "Test"},
        account_id=None,
        run_mode="full",
    )
    assert res_amb.status == "denied"
    assert "acc_1" in res_amb.error and "acc_2" in res_amb.error


@pytest.mark.asyncio
async def test_integration_pre_and_post_provider_failure_and_idempotency(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []

    class _IdempotentMockProvider(BaseProvider):
        supports_idempotency = True

        @property
        def meta(self) -> ProviderMeta:
            return ProviderMeta(id="gmail", name="Gmail", description="Mock", category="email")

        def get_oauth_config(self, settings: dict[str, Any]):
            return None

        async def test_connection(self, account: ConnectedAccount, credentials: dict[str, Any]):
            return True, "ok"

        def list_actions(self) -> list[ActionDef]:
            return [
                ActionDef(
                    id="gmail_send_draft",
                    provider_id="gmail",
                    name="Send Draft",
                    description="Send",
                    parameters={"type": "object", "required": ["draft_id"]},
                    risk_level=RiskLevel.SENSITIVE,
                    required_scopes=["https://www.googleapis.com/auth/gmail.send"],
                ),
            ]

        async def execute_action(
            self,
            action_id: str,
            args: dict[str, Any],
            account: ConnectedAccount,
            credentials: dict[str, Any],
        ) -> Any:
            calls.append({"action_id": action_id, "args": dict(args)})
            if args.get("draft_id") == "timeout_after_send":
                raise httpx.ReadTimeout("timed out waiting for response")
            return {"sent": True, "idempotency_key": args.get("idempotency_key")}

    secrets = SecretStore(tmp_path / "state")
    storage = IntegrationStorage(tmp_path / "state" / "integrations.sqlite3", secrets)
    oauth = OAuthEngine(storage)
    registry = IntegrationRegistry()
    registry.register_provider(_IdempotentMockProvider())
    _seed_gmail_account(storage, "acc_1", "one@example.com")

    class _AutoApproveMgr:
        async def request_approval(self, **_kwargs: Any) -> tuple[bool, str]:
            return True, "approved"

    executor = IntegrationExecutor(registry, storage, oauth, IntegrationPolicy(_AutoApproveMgr()))  # type: ignore[arg-type]

    # 1. Pre-provider failure (missing required param) -> provider never called
    res_pre = await executor.execute_structured("gmail_send_draft", {}, account_id="acc_1")
    assert res_pre.status == "failed"
    assert len(calls) == 0

    # 2. Uncertain timeout during provider call -> NO automatic retry, reconciliation_required recorded in audit
    res_uncertain = await executor.execute_structured(
        "gmail_send_draft",
        {"draft_id": "timeout_after_send"},
        account_id="acc_1",
    )
    assert res_uncertain.status == "reconciliation_required"
    assert len(calls) == 1
    assert calls[0]["args"].get("idempotency_key") == res_uncertain.operation_id
    audits = storage.list_executions(limit=5)
    assert any(a.id == res_uncertain.operation_id and a.status == "reconciliation_required" for a in audits)

    # 3. Successful call propagates idempotency_key
    res_ok = await executor.execute_structured("gmail_send_draft", {"draft_id": "d_ok"}, account_id="acc_1")
    assert res_ok.status == "success"
    assert res_ok.result["idempotency_key"] == res_ok.operation_id


def test_backup_cron_requires_encryption_and_signals_offhost_error(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parent.parent
    script = root / "scripts" / "backup_cron.py"
    state_dir = tmp_path / "state"
    brains_dir = tmp_path / "brains"
    offhost_dir = tmp_path / "offhost"
    state_dir.mkdir()
    (brains_dir / "Brain Default").mkdir(parents=True)
    (brains_dir / "Brain Default" / "note.md").write_text("# Hello\n", encoding="utf-8")
    offhost_dir.mkdir()

    base_env = dict(os.environ)
    base_env["PYTHONPATH"] = str(root / "backend")
    base_env["JARVIS_STATE_DIR"] = str(state_dir)
    base_env["JARVIS_BRAINS_DIR"] = str(brains_dir)
    base_env.pop("JARVIS_BACKUP_PASSPHRASE", None)

    # 1. Missing passphrase with --require-encryption fails loudly
    p_fail = subprocess.run(
        [sys.executable, str(script), "--require-encryption"],
        env=base_env,
        capture_output=True,
        text=True,
    )
    assert p_fail.returncode == 1
    assert "JARVIS_BACKUP_PASSPHRASE" in p_fail.stderr

    # 2. Failing off-host replication command exits non-zero
    env_offhost_fail = dict(base_env)
    env_offhost_fail["JARVIS_BACKUP_PASSPHRASE"] = "StrongTestPass123!"
    env_offhost_fail["JARVIS_BACKUP_OFFHOST_CMD"] = "exit 2"
    p_off_fail = subprocess.run(
        [sys.executable, str(script), "--require-encryption"],
        env=env_offhost_fail,
        capture_output=True,
        text=True,
    )
    assert p_off_fail.returncode == 1
    assert "StrongTestPass123!" not in p_off_fail.stdout + p_off_fail.stderr

    # 3. Valid passphrase + off-host copy succeeds and restores cleanly
    env_ok = dict(base_env)
    env_ok["JARVIS_BACKUP_PASSPHRASE"] = "StrongTestPass123!"
    env_ok["JARVIS_BACKUP_OFFHOST_CMD"] = f'cp "$JARVIS_BACKUP_FILE" "{offhost_dir}/"'
    p_ok = subprocess.run(
        [sys.executable, str(script), "--require-encryption"],
        env=env_ok,
        capture_output=True,
        text=True,
    )
    assert p_ok.returncode == 0
    out = json.loads(p_ok.stdout.strip())
    assert out["ok"] is True and out["encrypted"] is True and out["offhost_synced"] is True
    assert "StrongTestPass123!" not in p_ok.stdout + p_ok.stderr

    copied = list(offhost_dir.glob("*.tar.gz.enc"))
    assert len(copied) == 1
    restore_mgr = BackupManager(state_dir=tmp_path / "r_state", brains_dir=tmp_path / "r_brains")
    res = restore_mgr.restore_backup(copied[0], passphrase="StrongTestPass123!", dry_run=False)
    assert res["ok"] is True
    assert (tmp_path / "r_brains" / "Brain Default" / "note.md").is_file()
