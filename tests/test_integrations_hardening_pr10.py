"""Contract & hardening tests for PR-10: single-flight refresh, account disambiguation, structured outcomes, REST API."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import SettingsStore
from app.container import AppContainer
from app.hub.approval import ApprovalManager
from app.integrations.models import AccountStatus, ConnectedAccount, RiskLevel
from app.integrations.service import IntegrationService
from app.main import create_app
from app.security.secrets import SecretStore


def test_all_registered_providers_contract(tmp_path: Path) -> None:
    svc = IntegrationService(
        state_dir=tmp_path / "state",
        secrets=SecretStore(tmp_path / "state"),
        settings=SettingsStore(tmp_path / "state", SecretStore(tmp_path / "state")),
        approvals=ApprovalManager(default_timeout_s=5.0),
    )
    providers = svc.registry.list_providers()
    assert len(providers) >= 20
    for p in providers:
        meta = p.meta
        assert meta.id
        assert meta.name
        assert meta.maturity in {"verified", "beta", "experimental", "unavailable"}
        actions = p.list_actions()
        assert len(actions) > 0
        for act in actions:
            assert act.provider_id == meta.id
            assert isinstance(act.parameters, dict)
            assert isinstance(act.risk_level, RiskLevel)


@pytest.mark.asyncio
async def test_single_flight_token_refresh(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    secrets = SecretStore(state_dir)
    svc = IntegrationService(
        state_dir=state_dir,
        secrets=secrets,
        settings=SettingsStore(state_dir, secrets),
        approvals=ApprovalManager(default_timeout_s=5.0),
    )
    acc = ConnectedAccount(
        id="acc_sf_1",
        provider_id="gmail",
        account_identifier="sf@example.com",
        status=AccountStatus.CONNECTED,
    )
    svc.storage.save_account(acc)
    svc.storage.save_credentials(
        acc.id,
        access_token="old_tok",
        refresh_token="ref_tok",
        expires_at=time.time() - 10.0,  # expired
    )

    refresh_calls = 0

    async def _fake_refresh(oauth_cfg: Any, refresh_token: str) -> dict[str, Any]:
        nonlocal refresh_calls
        refresh_calls += 1
        await asyncio.sleep(0.05)
        return {"access_token": "new_tok", "refresh_token": "ref_tok_2", "expires_in": 3600}

    svc.oauth.refresh_access_token = _fake_refresh  # type: ignore[method-assign]
    provider = svc.registry.get_provider("gmail")
    assert provider is not None
    creds = svc.storage.get_credentials(acc.id)
    assert creds is not None

    results = await asyncio.gather(
        *[svc.executor._ensure_fresh_token(provider, acc, dict(creds)) for _ in range(5)]
    )
    assert refresh_calls == 1
    assert all(r["access_token"] == "new_tok" for r in results)


@pytest.mark.asyncio
async def test_ambiguous_account_disambiguation_and_reconciliation_outcome(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    secrets = SecretStore(state_dir)
    approvals = ApprovalManager(default_timeout_s=5.0)
    svc = IntegrationService(
        state_dir=state_dir,
        secrets=secrets,
        settings=SettingsStore(state_dir, secrets),
        approvals=approvals,
    )

    for idx in (1, 2):
        acc = ConnectedAccount(
            id=f"acc_g_{idx}",
            provider_id="gmail",
            account_identifier=f"user{idx}@example.com",
            status=AccountStatus.CONNECTED,
        )
        svc.storage.save_account(acc)
        svc.storage.save_credentials(acc.id, access_token=f"tok_{idx}", expires_at=time.time() + 3600)

    # Ambiguous SENSITIVE/WRITE without account_id must be denied
    valid_args = {"to": "bob@example.com", "subject": "Hi", "body": "Hello"}
    res_ambig = await svc.execute_action_structured(
        "gmail_send_draft",
        valid_args,
        run_mode="full",
    )
    assert res_ambig.ok is False
    assert res_ambig.status == "denied"
    assert "account_id" in res_ambig.error

    # Explicit account_id + TimeoutError on SENSITIVE -> reconciliation_required (no blind retry)
    async def _approve_all(ev: dict[str, Any]) -> None:
        if ev.get("type") == "approval_request":
            await approvals.resolve(ev["approval_id"], approved=True)

    approvals.add_notifier(_approve_all)
    provider = svc.registry.get_provider("gmail")
    assert provider is not None
    write_attempts = 0

    async def _timeout_exec(*args: Any, **kwargs: Any) -> Any:
        nonlocal write_attempts
        write_attempts += 1
        raise TimeoutError("Upstream socket timeout")

    provider.execute_action = _timeout_exec  # type: ignore[method-assign]
    res_rec = await svc.execute_action_structured(
        "gmail_send_draft",
        valid_args,
        account_id="acc_g_1",
        run_mode="full",
    )
    assert res_rec.ok is False
    assert res_rec.status == "reconciliation_required"
    assert write_attempts == 1


def test_rest_execute_tool_reports_denied_as_not_ok(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    acc = ConnectedAccount(
        id="acc_rest_1",
        provider_id="gmail",
        account_identifier="rest@example.com",
        status=AccountStatus.CONNECTED,
    )
    ctr.integrations.storage.save_account(acc)
    ctr.integrations.storage.save_credentials(acc.id, access_token="tok", expires_at=time.time() + 3600)

    # Auto-deny approval
    async def _deny(ev: dict[str, Any]) -> None:
        if ev.get("type") == "approval_request":
            await ctr.approvals.resolve(ev["approval_id"], approved=False)

    ctr.approvals.add_notifier(_deny)

    app = create_app(ctr, enable_scheduler=False)
    with TestClient(app) as client:
        resp = client.post(
            "/api/integrations/tools/execute",
            json={
                "action_id": "gmail_send_draft",
                "arguments": {"to": "bob@example.com", "subject": "Hi", "body": "Hello"},
                "account_id": "acc_rest_1",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is False
        assert body["status"] == "denied"
