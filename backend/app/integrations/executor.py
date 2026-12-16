"""Execution engine for integration actions with single-flight refresh, account disambiguation, retries, and structured results."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any

import httpx

from app.hub.permissions import ExecutionContext
from app.integrations.models import (
    AccountStatus,
    ActionDef,
    ConnectedAccount,
    ExecutionRecord,
    IntegrationExecutionResult,
    RiskLevel,
)
from app.integrations.oauth import OAuthEngine, OAuthRefreshError
from app.integrations.policy import IntegrationPolicy
from app.integrations.providers.base import BaseProvider
from app.integrations.providers.whatsapp import WhatsAppProvider
from app.integrations.registry import IntegrationRegistry
from app.integrations.storage import IntegrationStorage
from app.integrations.whatsapp_contacts import resolve_recipient
from app.security.redaction import redact_payload, redact_text

DEFAULT_PROVIDER_TIMEOUT_S = 30.0


class IntegrationExecutor:
    """Coordinates account resolution, single-flight token refresh, validation, execution, and audit logging."""

    def __init__(
        self,
        registry: IntegrationRegistry,
        storage: IntegrationStorage,
        oauth: OAuthEngine,
        policy: IntegrationPolicy,
        settings: Any = None,
    ) -> None:
        self._registry = registry
        self._storage = storage
        self._oauth = oauth
        self._policy = policy
        self._settings = settings
        self._refresh_locks: dict[str, asyncio.Lock] = {}

    def _get_refresh_lock(self, account_id: str) -> asyncio.Lock:
        lock = self._refresh_locks.get(account_id)
        if lock is None:
            lock = asyncio.Lock()
            self._refresh_locks[account_id] = lock
        return lock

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
        context: ExecutionContext | None = None,
    ) -> Any:
        """Backward-compatible execution entrypoint returning raw result on success or raising/returning denial."""
        res = await self.execute_structured(
            action_id=action_id,
            args=args,
            account_id=account_id,
            session_id=session_id,
            brain=brain,
            run_mode=run_mode,
            approval_config=approval_config,
            context=context,
        )
        if res.status == "success":
            return res.result
        if res.status == "denied":
            return f"ОТКЛОНЕНО РУКОВОДИТЕЛЕМ: {res.error}"
        if res.status == "reconciliation_required":
            return {
                "status": "reconciliation_required",
                "operation_id": res.operation_id,
                "error": res.error,
            }
        raise RuntimeError(res.error)

    async def execute_structured(
        self,
        action_id: str,
        args: dict[str, Any],
        *,
        account_id: str | None = None,
        session_id: str = "default",
        brain: str = "Brain Default",
        run_mode: str = "full",
        approval_config: dict[str, Any] | None = None,
        context: ExecutionContext | None = None,
        timeout_s: float = DEFAULT_PROVIDER_TIMEOUT_S,
        retry_reads: bool = True,
    ) -> IntegrationExecutionResult:
        """Execute an integration action and always return a structured IntegrationExecutionResult."""
        t0 = time.perf_counter()
        op_id = context.operation_id if context else f"op_{uuid.uuid4().hex[:12]}"
        action = self._registry.get_action(action_id)
        if action is None:
            raise ValueError(f"Инструмент '{action_id}' не найден в реестре интеграций.")

        provider = self._registry.get_provider(action.provider_id)
        if provider is None:
            raise ValueError(f"Провайдер '{action.provider_id}' не зарегистрирован.")

        effective_risk = self._policy.determine_risk(action, args)

        # 0. Schema validation (required fields)
        schema_err = self._validate_args_schema(action, args)
        if schema_err:
            return IntegrationExecutionResult(
                status="failed",
                action_id=action_id,
                provider_id=action.provider_id,
                operation_id=op_id,
                error=schema_err,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        if action_id == "whatsapp_send_message":
            try:
                args = resolve_recipient(args, self._storage)
            except ValueError as exc:
                return IntegrationExecutionResult(
                    status="failed", action_id=action_id, provider_id=action.provider_id,
                    operation_id=op_id, error=str(exc), duration_ms=(time.perf_counter() - t0) * 1000.0,
                )

        # 1. Resolve target connected account (require explicit selection on ambiguous critical actions)
        account, acct_err = self._resolve_account_strict(action.provider_id, account_id, effective_risk)
        if account is None:
            if acct_err == "ambiguous":
                accounts = self._storage.list_accounts(provider_id=action.provider_id)
                choices = ", ".join(f"{a.id} ({a.account_identifier})" for a in accounts)
                return IntegrationExecutionResult(
                    status="denied",
                    action_id=action_id,
                    provider_id=action.provider_id,
                    operation_id=op_id,
                    error=f"Неоднозначный выбор аккаунта для '{action_id}': подключено несколько аккаунтов ({choices}). Укажите account_id явно.",
                    duration_ms=(time.perf_counter() - t0) * 1000.0,
                )
            raise RuntimeError(
                f"Сервис '{provider.meta.name}' не подключен. "
                f"Перейдите в Integration Hub (Раздел Connections) для подключения аккаунта."
            )

        if account.status not in (AccountStatus.CONNECTED, AccountStatus.EXPIRED):
            raise RuntimeError(
                f"Аккаунт {account.account_identifier} ({provider.meta.name}) находится в статусе '{account.status.value}'. "
                f"Требуется повторная авторизация (Re-auth)."
            )

        # Scope validation when account has explicit granted scopes
        if action.required_scopes and account.scopes:
            missing = [s for s in action.required_scopes if s not in set(account.scopes)]
            if missing:
                return IntegrationExecutionResult(
                    status="denied",
                    action_id=action_id,
                    provider_id=action.provider_id,
                    account_id=account.id,
                    operation_id=op_id,
                    error=f"Недостаточно OAuth scopes для '{action_id}': требуются {missing}.",
                    duration_ms=(time.perf_counter() - t0) * 1000.0,
                )

        # 2. Retrieve credentials and single-flight auto-refresh access token if expired
        credentials = self._storage.get_credentials(account.id)
        if not credentials or not credentials.get("access_token"):
            raise RuntimeError(f"Учетные данные для аккаунта {account.account_identifier} не найдены в хранилище.")

        credentials = await self._ensure_fresh_token(provider, account, credentials)

        if action_id == "whatsapp_send_message" and isinstance(provider, WhatsAppProvider):
            args = provider.prepare_text_recipient(args, account, credentials)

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
            context=context,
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
                operation_id=op_id,
            )
            return IntegrationExecutionResult(
                status="denied",
                action_id=action_id,
                provider_id=action.provider_id,
                account_id=account.id,
                operation_id=op_id,
                error=reason_appr,
                duration_ms=duration_ms,
            )

        # 4. Execute through provider with timeout, safe READ retries, and ambiguous-outcome reconciliation
        exec_args = dict(args)
        if getattr(provider, "supports_idempotency", False) and not exec_args.get("idempotency_key"):
            exec_args["idempotency_key"] = op_id

        max_attempts = 2 if effective_risk == RiskLevel.READ and retry_reads else 1
        last_exc: Exception | None = None
        for attempt in range(max_attempts):
            try:
                result = await asyncio.wait_for(
                    provider.execute_action(action_id, exec_args, account, credentials),
                    timeout=max(0.1, float(timeout_s)),
                )
                duration_ms = (time.perf_counter() - t0) * 1000.0
                self._record_audit(
                    action=action,
                    account=account,
                    session_id=session_id,
                    status="success",
                    duration_ms=duration_ms,
                    error_message="",
                    args=exec_args,
                    operation_id=op_id,
                )
                return IntegrationExecutionResult(
                    status="success",
                    action_id=action_id,
                    provider_id=action.provider_id,
                    account_id=account.id,
                    operation_id=op_id,
                    result=result,
                    duration_ms=duration_ms,
                )
            except (TimeoutError, asyncio.TimeoutError, ConnectionError, httpx.TimeoutException, httpx.NetworkError) as exc:
                last_exc = exc
                if effective_risk == RiskLevel.READ and attempt + 1 < max_attempts:
                    await asyncio.sleep(0.05)
                    continue
                duration_ms = (time.perf_counter() - t0) * 1000.0
                if effective_risk in (RiskLevel.WRITE, RiskLevel.SENSITIVE):
                    err_msg = f"Ambiguous outcome ({type(exc).__name__}): {exc}"
                    self._record_audit(
                        action=action,
                        account=account,
                        session_id=session_id,
                        status="reconciliation_required",
                        duration_ms=duration_ms,
                        error_message=err_msg,
                        args=exec_args,
                        operation_id=op_id,
                    )
                    return IntegrationExecutionResult(
                        status="reconciliation_required",
                        action_id=action_id,
                        provider_id=action.provider_id,
                        account_id=account.id,
                        operation_id=op_id,
                        error=err_msg,
                        duration_ms=duration_ms,
                    )
                self._record_audit(
                    action=action,
                    account=account,
                    session_id=session_id,
                    status="error",
                    duration_ms=duration_ms,
                    error_message=str(exc),
                    args=exec_args,
                    operation_id=op_id,
                )
                return IntegrationExecutionResult(
                    status="failed",
                    action_id=action_id,
                    provider_id=action.provider_id,
                    account_id=account.id,
                    operation_id=op_id,
                    error=str(exc),
                    duration_ms=duration_ms,
                )
            except Exception as exc:  # noqa: BLE001
                duration_ms = (time.perf_counter() - t0) * 1000.0
                self._record_audit(
                    action=action,
                    account=account,
                    session_id=session_id,
                    status="error",
                    duration_ms=duration_ms,
                    error_message=str(exc),
                    args=exec_args,
                    operation_id=op_id,
                )
                return IntegrationExecutionResult(
                    status="failed",
                    action_id=action_id,
                    provider_id=action.provider_id,
                    account_id=account.id,
                    operation_id=op_id,
                    error=str(exc),
                    duration_ms=duration_ms,
                )

        duration_ms = (time.perf_counter() - t0) * 1000.0
        return IntegrationExecutionResult(
            status="failed",
            action_id=action_id,
            provider_id=action.provider_id,
            account_id=account.id,
            operation_id=op_id,
            error=str(last_exc or "Unknown execution failure"),
            duration_ms=duration_ms,
        )

    @staticmethod
    def _validate_args_schema(action: ActionDef, args: dict[str, Any]) -> str | None:
        if not isinstance(args, dict):
            return "Arguments must be a JSON object."
        schema = action.parameters if isinstance(action.parameters, dict) else {}
        required = schema.get("required") or []
        for field_name in required:
            if field_name not in args or args.get(field_name) in (None, ""):
                return f"Missing required parameter '{field_name}' for action '{action.id}'."
        return None

    def _resolve_account(self, provider_id: str, account_id: str | None) -> ConnectedAccount | None:
        acct, _ = self._resolve_account_strict(provider_id, account_id, RiskLevel.READ)
        return acct

    def _resolve_account_strict(
        self,
        provider_id: str,
        account_id: str | None,
        risk_level: RiskLevel,
    ) -> tuple[ConnectedAccount | None, str]:
        accounts = self._storage.list_accounts(provider_id=provider_id)
        if not accounts:
            return None, "missing"
        if account_id:
            for a in accounts:
                if a.id == account_id:
                    return a, ""
            return None, "not_found"
        active = [a for a in accounts if a.status in (AccountStatus.CONNECTED, AccountStatus.EXPIRED)]
        if len(active) > 1 and risk_level in (RiskLevel.WRITE, RiskLevel.SENSITIVE):
            return None, "ambiguous"
        for a in accounts:
            if a.status == AccountStatus.CONNECTED:
                return a, ""
        return accounts[0], ""

    async def background_oauth_access_token(
        self, provider_id: str, account_id: str, allowed_scopes: frozenset[str],
    ) -> str:
        """Use the same encrypted store and refresh lock as ordinary integrations."""
        account = self._storage.get_account(account_id)
        provider = self._registry.get_provider(provider_id)
        if (
            provider is None or account is None or account.provider_id != provider_id
            or account.status not in (AccountStatus.CONNECTED, AccountStatus.EXPIRED)
        ):
            raise ValueError("background_oauth_account_unavailable")
        if not allowed_scopes.intersection(account.scopes):
            raise ValueError("background_oauth_read_scope_missing")
        credentials = self._storage.get_credentials(account_id)
        if not credentials or not credentials.get("access_token"):
            raise ValueError("background_oauth_credentials_missing")
        fresh = await self._ensure_fresh_token(provider, account, credentials)
        return str(fresh["access_token"])

    async def _ensure_fresh_token(
        self,
        provider: BaseProvider,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> dict[str, Any]:
        """Single-flight token refresh per account_id if expiration is within 60 seconds."""
        expires_at = float(credentials.get("expires_at") or 0.0)
        refresh_token = str(credentials.get("refresh_token") or "")
        now = time.time()

        if expires_at > 0 and now >= (expires_at - 60.0) and not refresh_token:
            if now >= expires_at:
                account.status = AccountStatus.REAUTH_REQUIRED
                account.error_message = "Срок действия access token истёк, refresh token отсутствует. Переподключите аккаунт."
                self._storage.save_account(account)
                raise RuntimeError(account.error_message)
            return credentials

        if not (refresh_token and expires_at > 0 and now >= (expires_at - 60.0)):
            return credentials

        async with self._get_refresh_lock(account.id):
            # Re-read credentials after acquiring lock in case another coroutine already refreshed
            latest = self._storage.get_credentials(account.id) or credentials
            latest_exp = float(latest.get("expires_at") or 0.0)
            latest_ref = str(latest.get("refresh_token") or refresh_token)
            now = time.time()
            if latest_exp > 0 and now < (latest_exp - 60.0):
                return latest

            current_settings = self._settings.load() if self._settings is not None else {}
            oauth_cfg = provider.get_oauth_config(current_settings)

            try:
                refreshed = await self._oauth.refresh_access_token(oauth_cfg, latest_ref)
                new_access = str(refreshed.get("access_token") or "")
                new_refresh = str(refreshed.get("refresh_token") or "").strip() or latest_ref
                new_expires_in = float(refreshed.get("expires_in") or 3600.0)

                if not new_access:
                    raise OAuthRefreshError(
                        "temporary",
                        "Провайдер не вернул новый access token при обновлении. Повторите запрос позже.",
                    )

                self._storage.save_credentials(
                    account.id,
                    access_token=new_access,
                    refresh_token=new_refresh,
                    token_type=refreshed.get("token_type", "Bearer"),
                    expires_at=now + new_expires_in,
                    raw_data=refreshed,
                )
                latest["access_token"] = new_access
                latest["refresh_token"] = new_refresh
                latest["expires_at"] = now + new_expires_in

                account.status = AccountStatus.CONNECTED
                account.error_message = ""
                account.last_verified_at = now
                account.updated_at = now
                if oauth_cfg.client_id:
                    account.metadata = dict(account.metadata or {})
                    account.metadata["oauth_client_id"] = oauth_cfg.client_id
                self._storage.save_account(account)
                return latest
            except OAuthRefreshError as exc:
                msg = exc.message
                if exc.kind == "invalid_client":
                    prev_client_id = str((account.metadata or {}).get("oauth_client_id") or "")
                    if prev_client_id and oauth_cfg.client_id and prev_client_id != oauth_cfg.client_id:
                        msg = (
                            "OAuth-клиент изменился (токен был выдан другому Client ID). "
                            "Переподключите аккаунт в Integration Hub."
                        )
                if exc.kind in ("invalid_grant", "invalid_client"):
                    account.status = AccountStatus.REAUTH_REQUIRED
                    account.error_message = redact_text(msg)
                    account.updated_at = time.time()
                    self._storage.save_account(account)
                # Temporary errors must NOT reset account status or erase tokens,
                # and expired tokens must NEVER be sent to provider APIs.
                raise RuntimeError(redact_text(msg)) from exc
            except Exception as exc:  # noqa: BLE001
                logging.getLogger(__name__).warning(
                    "Unexpected OAuth refresh failure for %s (%s): %s",
                    account.provider_id,
                    account.id,
                    redact_text(str(exc)),
                )
                raise RuntimeError("Временный сбой при обновлении OAuth-токена. Повторите запрос позже.") from exc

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
        operation_id: str = "",
    ) -> None:
        try:
            if action.id in ("sheets_append_values", "sheets_get_values") and session_id.startswith("voice-row:"):
                # Audit the operation, not the owner's cells, workbook URL or remote error body.
                safe_args = {"rows": len(args.get("values", [])), "mode": "voice-row"}
                error_message = "" if status == "success" else status
            else:
                safe_args = redact_payload(args)
            rec = ExecutionRecord(
                id=operation_id or f"exec_{uuid.uuid4().hex[:12]}",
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
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).warning("Failed to record integration audit: %s", exc)
