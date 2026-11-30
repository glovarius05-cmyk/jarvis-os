"""Execution engine for integration actions with account routing, token refresh, and audit recording."""

from __future__ import annotations

import time
import uuid
from typing import Any

from app.integrations.models import (
    AccountStatus,
    ActionDef,
    ConnectedAccount,
    ExecutionRecord,
    RiskLevel,
)
from app.integrations.oauth import OAuthEngine
from app.integrations.policy import IntegrationPolicy
from app.integrations.providers.base import BaseProvider
from app.integrations.registry import IntegrationRegistry
from app.integrations.storage import IntegrationStorage


class IntegrationExecutor:
    """Coordinates account resolution, credential auto-refresh, execution, and audit logging."""

    def __init__(
        self,
        registry: IntegrationRegistry,
        storage: IntegrationStorage,
        oauth: OAuthEngine,
        policy: IntegrationPolicy,
    ) -> None:
        self._registry = registry
        self._storage = storage
        self._oauth = oauth
        self._policy = policy

    async def execute(
        self,
        action_id: str,
        args: dict[str, Any],
        *,
        account_id: str | None = None,
        session_id: str = "default",
        brain: str = "Brain Default",
        run_mode: str = "full",
        approval_config: dict[str, Any] | None = None,
    ) -> Any:
        t0 = time.perf_counter()
        action = self._registry.get_action(action_id)
        if action is None:
            raise ValueError(f"Инструмент '{action_id}' не найден в реестре интеграций.")

        provider = self._registry.get_provider(action.provider_id)
        if provider is None:
            raise ValueError(f"Провайдер '{action.provider_id}' не зарегистрирован.")

        # 1. Resolve target connected account
        account = self._resolve_account(action.provider_id, account_id)
        if account is None:
            raise RuntimeError(
                f"Сервис '{provider.meta.name}' не подключен. "
                f"Перейдите в Integration Hub (Раздел Connections) для подключения аккаунта."
            )

        if account.status not in (AccountStatus.CONNECTED, AccountStatus.EXPIRED):
            raise RuntimeError(
                f"Аккаунт {account.account_identifier} ({provider.meta.name}) находится в статусе '{account.status.value}'. "
                f"Требуется повторная авторизация (Re-auth)."
            )

        # 2. Retrieve credentials and auto-refresh access token if expired
        credentials = self._storage.get_credentials(account.id)
        if not credentials or not credentials.get("access_token"):
            raise RuntimeError(f"Учетные данные для аккаунта {account.account_identifier} не найдены в хранилище.")

        credentials = await self._ensure_fresh_token(provider, account, credentials)

        # 3. Security Risk & Human Approval Gate
        approved, reason_appr = await self._policy.check_approval(
            action=action,
            args=args,
            account_id=account.id,
            account_identifier=account.account_identifier,
            session_id=session_id,
            brain=brain,
            run_mode=run_mode,
            approval_config=approval_config,
        )
        if not approved:
            duration_ms = (time.perf_counter() - t0) * 1000.0
            self._record_audit(
                action=action,
                account=account,
                session_id=session_id,
                status="denied",
                duration_ms=duration_ms,
                error_message=f"Approval denied: {reason_appr}",
                args=args,
            )
            return f"ОТКЛОНЕНО РУКОВОДИТЕЛЕМ: {reason_appr}"

        # 4. Execute through provider
        exec_status = "success"
        err_msg = ""
        result: Any = None
        try:
            result = await provider.execute_action(action_id, args, account, credentials)
            return result
        except Exception as exc:
            exec_status = "error"
            err_msg = str(exc)
            raise
        finally:
            duration_ms = (time.perf_counter() - t0) * 1000.0
            self._record_audit(
                action=action,
                account=account,
                session_id=session_id,
                status=exec_status,
                duration_ms=duration_ms,
                error_message=err_msg,
                args=args,
            )

    def _resolve_account(self, provider_id: str, account_id: str | None) -> ConnectedAccount | None:
        accounts = self._storage.list_accounts(provider_id=provider_id)
        if not accounts:
            return None
        if account_id:
            for a in accounts:
                if a.id == account_id:
                    return a
            return None
        # Default to the first active connected account
        for a in accounts:
            if a.status == AccountStatus.CONNECTED:
                return a
        return accounts[0]

    async def _ensure_fresh_token(
        self,
        provider: BaseProvider,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> dict[str, Any]:
        """Automatically refresh access token if expiration is within 60 seconds."""
        expires_at = float(credentials.get("expires_at") or 0.0)
        refresh_token = str(credentials.get("refresh_token") or "")
        now = time.time()

        if refresh_token and expires_at > 0 and now >= (expires_at - 60.0):
            try:
                oauth_cfg = provider.get_oauth_config({})
                refreshed = await self._oauth.refresh_access_token(oauth_cfg, refresh_token)
                new_access = str(refreshed.get("access_token") or "")
                new_refresh = str(refreshed.get("refresh_token") or refresh_token)
                new_expires_in = float(refreshed.get("expires_in") or 3600.0)

                if new_access:
                    self._storage.save_credentials(
                        account.id,
                        access_token=new_access,
                        refresh_token=new_refresh,
                        token_type=refreshed.get("token_type", "Bearer"),
                        expires_at=now + new_expires_in,
                        raw_data=refreshed,
                    )
                    credentials["access_token"] = new_access
                    credentials["expires_at"] = now + new_expires_in
            except Exception as exc:
                account.status = AccountStatus.EXPIRED
                account.error_message = f"Token refresh failed: {exc}"
                self._storage.save_account(account)

        return credentials

    def _record_audit(
        self,
        *,
        action: ActionDef,
        account: ConnectedAccount,
        session_id: str,
        status: str,
        duration_ms: float,
        error_message: str,
        args: dict[str, Any],
    ) -> None:
        try:
            # Mask sensitive parameters in audit summary
            safe_args = {k: ("***" if "password" in k.lower() or "secret" in k.lower() else v) for k, v in args.items()}
            rec = ExecutionRecord(
                id=f"exec_{uuid.uuid4().hex[:12]}",
                action_id=action.id,
                provider_id=action.provider_id,
                account_id=account.id,
                session_id=session_id,
                risk_level=action.risk_level,
                status=status,
                created_at=time.time(),
                duration_ms=duration_ms,
                error_message=error_message[:400],
                args_summary=str(safe_args)[:500],
            )
            self._storage.record_execution(rec)
        except Exception:
            pass
