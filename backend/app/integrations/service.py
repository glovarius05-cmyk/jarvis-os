"""High-level Integration Service orchestrating storage, OAuth, registry, policy, and executor."""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

from app.config import SettingsStore
from app.hub.approval import ApprovalManager
from app.hub.gateway import MCPHubGateway
from app.integrations.discovery import IntegrationDiscovery
from app.integrations.executor import IntegrationExecutor
from app.integrations.models import (
    AccountStatus,
    ConnectedAccount,
)
from app.integrations.oauth import OAuthEngine
from app.integrations.policy import IntegrationPolicy
from app.integrations.providers.airtable import AirtableProvider
from app.integrations.providers.bepaid import BePaidProvider
from app.integrations.providers.clickup import ClickUpProvider
from app.integrations.providers.discord import DiscordProvider
from app.integrations.providers.enterprise_1c import Enterprise1CProvider
from app.integrations.providers.facebook import FacebookProvider
from app.integrations.providers.gmail import GMAIL_PRESETS, GmailProvider
from app.integrations.providers.google_calendar import CALENDAR_PRESETS, GoogleCalendarProvider
from app.integrations.providers.google_drive import GoogleDriveProvider
from app.integrations.providers.google_sheets import GoogleSheetsProvider
from app.integrations.providers.hubspot import HubSpotProvider
from app.integrations.providers.instagram import InstagramProvider
from app.integrations.providers.linkedin import LinkedInProvider
from app.integrations.providers.notion import NotionProvider
from app.integrations.providers.reddit import RedditProvider
from app.integrations.providers.signal import SignalProvider
from app.integrations.providers.slack import SlackProvider
from app.integrations.providers.spotify import SpotifyProvider
from app.integrations.providers.stripe import StripeProvider
from app.integrations.providers.telegram import TelegramProvider
from app.integrations.providers.threads import ThreadsProvider
from app.integrations.providers.twitter import TwitterProvider
from app.integrations.providers.viber import ViberProvider
from app.integrations.providers.whatsapp import WhatsAppProvider
from app.integrations.providers.youtube import YouTubeProvider
from app.integrations.providers.zoom import ZoomProvider
from app.integrations.registry import IntegrationRegistry
from app.integrations.storage import IntegrationStorage
from app.integrations.triggers import TriggerEngine
from app.security.secrets import SecretStore

_CONSENT_PRESETS = {"gmail": GMAIL_PRESETS, "google_calendar": CALENDAR_PRESETS}


def _consent_scopes(provider_id: str, scopes: list[str]) -> list[str]:
    presets = _CONSENT_PRESETS.get(provider_id)
    if not presets:
        return scopes
    for allowed in presets.values():
        if len(scopes) == len(allowed) and set(scopes) == set(allowed):
            return allowed.copy()
    raise ValueError("Выберите один из доступных уровней доступа Google и повторите вход.")


class IntegrationService:
    """Central entry point for the Jarvis Integration Engine."""

    def __init__(
        self,
        *,
        state_dir: Path,
        secrets: SecretStore,
        settings: SettingsStore | None = None,
        approvals: ApprovalManager | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._state_dir = state_dir
        self._secrets = secrets
        self._settings = settings
        self._http_transport = http_transport

        self.storage = IntegrationStorage(state_dir / "integrations.sqlite3", secrets)
        self.oauth = OAuthEngine(self.storage, http_transport=http_transport)
        self.policy = IntegrationPolicy(approvals)
        self.registry = IntegrationRegistry()

        # Register first-party built-in providers
        self.registry.register_provider(GmailProvider(http_transport=http_transport))
        self.registry.register_provider(GoogleCalendarProvider(http_transport=http_transport))
        self.registry.register_provider(GoogleDriveProvider(http_transport=http_transport))
        self.registry.register_provider(GoogleSheetsProvider(http_transport=http_transport))
        self.registry.register_provider(SlackProvider(http_transport=http_transport))
        self.registry.register_provider(ZoomProvider(http_transport=http_transport))
        self.registry.register_provider(NotionProvider(http_transport=http_transport))
        self.registry.register_provider(TelegramProvider(http_transport=http_transport))
        self.registry.register_provider(DiscordProvider(http_transport=http_transport))
        self.registry.register_provider(TwitterProvider(http_transport=http_transport))
        self.registry.register_provider(SpotifyProvider(http_transport=http_transport))
        self.registry.register_provider(YouTubeProvider(http_transport=http_transport))
        self.registry.register_provider(InstagramProvider(http_transport=http_transport))
        self.registry.register_provider(ThreadsProvider(http_transport=http_transport))
        self.registry.register_provider(Enterprise1CProvider(http_transport=http_transport))
        self.registry.register_provider(ClickUpProvider(http_transport=http_transport))
        self.registry.register_provider(HubSpotProvider(http_transport=http_transport))
        self.registry.register_provider(AirtableProvider(http_transport=http_transport))
        self.registry.register_provider(StripeProvider(http_transport=http_transport))
        self.registry.register_provider(BePaidProvider(state_dir, secrets, http_transport=http_transport))
        self.registry.register_provider(WhatsAppProvider(http_transport=http_transport))
        self.registry.register_provider(ViberProvider(http_transport=http_transport))
        self.registry.register_provider(SignalProvider(http_transport=http_transport))
        self.registry.register_provider(LinkedInProvider(http_transport=http_transport))
        self.registry.register_provider(FacebookProvider(http_transport=http_transport))
        self.registry.register_provider(RedditProvider(http_transport=http_transport))

        self.executor = IntegrationExecutor(
            registry=self.registry,
            storage=self.storage,
            oauth=self.oauth,
            policy=self.policy,
            settings=self._settings,
        )
        self.discovery = IntegrationDiscovery(
            registry=self.registry,
            storage=self.storage,
            executor=self.executor,
        )
        self.triggers = TriggerEngine(
            storage=self.storage,
            executor=self.executor,
            registry=self.registry,
        )

    def set_approval_manager(self, approvals: ApprovalManager) -> None:
        self.policy.set_approval_manager(approvals)

    def register_with_hub(self, hub: MCPHubGateway) -> None:
        """Register discovery and concrete tools with MCPHubGateway."""
        def _get_integration_tools(_brain: str = "") -> list[Any]:
            return self.discovery.build_hub_tools()

        hub.register_tool_provider(_get_integration_tools)

    def get_catalog(self) -> list[dict[str, Any]]:
        accounts = self.storage.list_accounts()
        connected_pids = {a.provider_id for a in accounts if a.status == AccountStatus.CONNECTED}
        catalog = self.registry.get_catalog(connected_pids)
        for entry in catalog:
            if presets := _CONSENT_PRESETS.get(entry["id"]):
                entry["oauth_scope_presets"] = {key: value.copy() for key, value in presets.items()}
        return catalog

    def list_accounts(self, provider_id: str | None = None) -> list[dict[str, Any]]:
        accs = self.storage.list_accounts(provider_id=provider_id)
        return [a.to_public_dict() for a in accs]

    def get_account(self, account_id: str) -> dict[str, Any] | None:
        acc = self.storage.get_account(account_id)
        return acc.to_public_dict() if acc else None

    def start_oauth(
        self,
        provider_id: str,
        *,
        redirect_uri: str,
        account_name: str = "",
        custom_scopes: list[str] | None = None,
    ) -> dict[str, Any]:
        """Initiate OAuth 2.0 flow and return authorization URL."""
        provider = self.registry.get_provider(provider_id)
        if not provider:
            raise ValueError(f"Provider '{provider_id}' is not registered.")

        current_settings = self._settings.load() if self._settings else {}
        oauth_cfg = provider.get_oauth_config(current_settings)

        scopes = _consent_scopes(provider_id, custom_scopes or provider.meta.default_scopes)
        auth_url, state = self.oauth.build_authorization_url(
            oauth_cfg,
            redirect_uri=redirect_uri,
            scopes=scopes,
            account_name=account_name,
        )
        return {
            "ok": True,
            "provider_id": provider_id,
            "auth_url": auth_url,
            "state": state,
        }

    async def handle_oauth_callback(
        self,
        provider_id: str,
        *,
        code: str,
        state: str,
    ) -> dict[str, Any]:
        """Complete authorization code exchange and register active account."""
        provider = self.registry.get_provider(provider_id)
        if not provider:
            raise ValueError(f"Provider '{provider_id}' is not registered.")

        current_settings = self._settings.load() if self._settings else {}
        oauth_cfg = provider.get_oauth_config(current_settings)

        token_data, session = await self.oauth.exchange_code(
            oauth_cfg,
            code=code,
            state=state,
        )

        access_token = str(token_data.get("access_token") or "")
        refresh_token = str(token_data.get("refresh_token") or "")
        token_type = str(token_data.get("token_type") or "Bearer")
        expires_in = float(token_data.get("expires_in") or 3600.0)
        granted_scope = str(token_data.get("scope") or " ".join(session.requested_scopes)).split()
        if provider_id in _CONSENT_PRESETS:
            requested = _consent_scopes(provider_id, session.requested_scopes)
            # Google may return OpenID Connect identity aliases. They do not grant data access.
            granted = set(granted_scope) - {"openid"}
            if "email" in granted:
                granted.remove("email")
                granted.add("https://www.googleapis.com/auth/userinfo.email")
            if ("scope" in token_data and not token_data["scope"]) or granted != set(requested):
                raise ValueError("Google вернул другой набор прав. Перепроверьте разрешения и подключитесь снова.")
            granted_scope = requested

        now = time.time()
        expires_at = now + expires_in
        if isinstance(provider, FacebookProvider) and oauth_cfg.meta_facebook_page:
            access_token, expires_at = await provider.bind_page_token(access_token, oauth_cfg)
            refresh_token = ""
            # Never persist the parent login token or other asset credentials.
            token_data = {"token_type": "Bearer"}

        temp_account_id = f"acc_{provider_id}_{uuid.uuid4().hex[:8]}"

        # Instantiate temporary credentials dict to run whoami test
        creds = {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": token_type,
            "expires_at": expires_at,
        }
        temp_acc = ConnectedAccount(
            id=temp_account_id,
            provider_id=provider_id,
            account_identifier="pending_verification",
            account_name=session.account_name,
            status=AccountStatus.PENDING,
            scopes=granted_scope,
            created_at=now,
            updated_at=now,
        )

        ok, msg, metadata = await provider.test_connection(temp_acc, creds)
        if not ok:
            raise RuntimeError(f"Сбой проверки подключения после авторизации: {msg}")

        # Resolve verified user identifier (email, user id, bot username, or team name)
        bot_username = metadata.get("bot_username")
        if bot_username and not str(bot_username).startswith("@"):
            bot_username = f"@{bot_username}"

        ig_username = metadata.get("username")
        if ig_username and not str(ig_username).startswith("@") and " " not in str(ig_username):
            ig_username = f"@{ig_username}"

        account_identifier = (
            metadata.get("email")
            or bot_username
            or ig_username
            or metadata.get("name")
            or metadata.get("verified_name")
            or metadata.get("user")
            or metadata.get("team")
            or metadata.get("channel_title")
            or f"{provider_id}_user"
        )

        # Check if an account with this identifier already exists (update or create)
        existing_accounts = self.storage.list_accounts(provider_id=provider_id)
        target_account = None
        for ea in existing_accounts:
            if ea.account_identifier.lower() == account_identifier.lower():
                target_account = ea
                break

        if oauth_cfg.client_id:
            metadata = dict(metadata or {})
            metadata["oauth_client_id"] = oauth_cfg.client_id

        final_id = target_account.id if target_account else temp_account_id
        final_acc = ConnectedAccount(
            id=final_id,
            provider_id=provider_id,
            account_identifier=account_identifier,
            account_name=session.account_name or (target_account.account_name if target_account else ""),
            status=AccountStatus.CONNECTED,
            scopes=granted_scope,
            created_at=target_account.created_at if target_account else now,
            updated_at=now,
            last_verified_at=now,
            error_message="",
            metadata=metadata,
        )

        self.storage.save_account(final_acc)
        self.storage.save_credentials(
            final_id,
            access_token=access_token,
            refresh_token=refresh_token,
            token_type=token_type,
            expires_at=expires_at,
            raw_data=token_data,
        )

        return {
            "ok": True,
            "message": f"Аккаунт {account_identifier} ({provider.meta.name}) успешно подключен!",
            "account": final_acc.to_public_dict(),
        }

    async def connect_api_key(
        self,
        provider_id: str,
        *,
        api_key: str = "",
        account_name: str = "",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Connect an API-key / Bot-token based integration provider and verify it."""
        provider = self.registry.get_provider(provider_id)
        if not provider:
            raise ValueError(f"Provider '{provider_id}' is not registered.")

        if provider_id == "bepaid":
            extra = {key: str((extra or {}).get(key) or "").strip()
                     for key in ("shop_id", "public_key", "erip_service_no")}
            if len(extra["public_key"]) > 8192:
                raise ValueError("Публичный ключ bePaid слишком длинный.")

        token = api_key.strip()
        if not token and provider_id == "telegram":
            current_settings = self._settings.load() if self._settings else {}
            token = str(current_settings.get("telegram_bot_token") or os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()

        if not token:
            raise ValueError(f"Укажите API-ключ или токен для {provider.meta.name}.")

        now = time.time()
        temp_account_id = f"acc_{provider_id}_{uuid.uuid4().hex[:8]}"
        creds: dict[str, Any] = {
            "access_token": token,
            "api_key": token,
            **(extra or {}),
        }
        temp_acc = ConnectedAccount(
            id=temp_account_id,
            provider_id=provider_id,
            account_identifier="pending_verification",
            account_name=account_name.strip(),
            status=AccountStatus.PENDING,
            scopes=[],
            created_at=now,
            updated_at=now,
        )

        ok, msg, metadata = await provider.test_connection(temp_acc, creds)
        if not ok:
            raise ValueError(f"Проверка токена не пройдена: {msg}")

        bot_username = metadata.get("bot_username")
        if bot_username and not str(bot_username).startswith("@"):
            bot_username = f"@{bot_username}"

        account_identifier = (
            metadata.get("email")
            or bot_username
            or metadata.get("verified_name")
            or metadata.get("name")
            or metadata.get("user")
            or metadata.get("team")
            or metadata.get("channel_title")
            or account_name.strip()
            or f"{provider_id}_account"
        )

        existing_accounts = self.storage.list_accounts(provider_id=provider_id)
        target_account = None
        for ea in existing_accounts:
            if ea.account_identifier.lower() == account_identifier.lower():
                target_account = ea
                break

        final_id = target_account.id if target_account else temp_account_id
        final_acc = ConnectedAccount(
            id=final_id,
            provider_id=provider_id,
            account_identifier=account_identifier,
            account_name=account_name.strip() or (target_account.account_name if target_account else ""),
            status=AccountStatus.CONNECTED,
            scopes=[],
            created_at=target_account.created_at if target_account else now,
            updated_at=now,
            last_verified_at=now,
            error_message="",
            metadata=metadata,
        )

        self.storage.save_account(final_acc)
        self.storage.save_credentials(
            final_id,
            access_token=token,
            refresh_token="",
            token_type="Bearer",
            expires_at=0.0,
            raw_data=extra or {},
        )

        return {
            "ok": True,
            "message": msg or f"Аккаунт {account_identifier} ({provider.meta.name}) успешно подключен!",
            "account": final_acc.to_public_dict(),
        }

    async def test_account(self, account_id: str) -> dict[str, Any]:
        """Manually trigger connection test / verification."""
        acc = self.storage.get_account(account_id)
        if not acc:
            raise ValueError(f"Account '{account_id}' not found.")

        provider = self.registry.get_provider(acc.provider_id)
        if not provider:
            raise ValueError(f"Provider '{acc.provider_id}' not found.")

        creds = self.storage.get_credentials(account_id)
        if not creds:
            acc.status = AccountStatus.ERROR
            acc.error_message = "Credentials missing"
            self.storage.save_account(acc)
            return {"ok": False, "message": "Credentials missing", "status": acc.status.value}

        creds = await self.executor._ensure_fresh_token(provider, acc, creds)
        ok, msg, updated_meta = await provider.test_connection(acc, creds)

        now = time.time()
        acc.last_verified_at = now
        acc.updated_at = now
        if ok:
            acc.status = AccountStatus.CONNECTED
            acc.error_message = ""
            if updated_meta:
                acc.metadata.update(updated_meta)
        else:
            acc.status = AccountStatus.ERROR
            acc.error_message = msg

        self.storage.save_account(acc)
        return {
            "ok": ok,
            "message": msg,
            "status": acc.status.value,
            "last_verified_at": round(acc.last_verified_at, 3),
        }

    async def disconnect_account(self, account_id: str) -> dict[str, Any]:
        """Revoke tokens with provider API and remove account from local storage."""
        acc = self.storage.get_account(account_id)
        if not acc:
            raise ValueError(f"Account '{account_id}' not found.")

        provider = self.registry.get_provider(acc.provider_id)
        creds = self.storage.get_credentials(account_id)

        # Attempt token revocation if supported
        if provider and creds:
            try:
                current_settings = self._settings.load() if self._settings else {}
                oauth_cfg = provider.get_oauth_config(current_settings)
                token_to_revoke = creds.get("refresh_token") or creds.get("access_token")
                if token_to_revoke:
                    await self.oauth.revoke_token(oauth_cfg, token_to_revoke)
            except Exception:
                pass

        deleted = self.storage.delete_account(account_id)
        return {
            "ok": deleted,
            "message": f"Аккаунт {acc.account_identifier} успешно отключен и удален.",
            "account_id": account_id,
        }

    def list_tools(self, provider_id: str | None = None) -> list[dict[str, Any]]:
        actions = self.registry.list_actions(provider_id=provider_id)
        return [a.to_dict() for a in actions]

    def search_tools(self, query: str, category: str = "") -> dict[str, Any]:
        return self.discovery.search_tools(query, category=category)

    async def execute_action_structured(
        self,
        action_id: str,
        arguments: dict[str, Any],
        *,
        account_id: str | None = None,
        session_id: str = "default",
        brain: str = "Brain Default",
        run_mode: str = "full",
        retry_reads: bool = True,
    ):
        approval_cfg = self._settings.load().get("approval", {}) if self._settings else {}
        return await self.executor.execute_structured(
            action_id=action_id,
            args=arguments,
            account_id=account_id,
            session_id=session_id,
            brain=brain,
            run_mode=run_mode,
            approval_config=approval_cfg,
            retry_reads=retry_reads,
        )

    async def execute_action(
        self,
        action_id: str,
        arguments: dict[str, Any],
        *,
        account_id: str | None = None,
        session_id: str = "default",
        brain: str = "Brain Default",
        run_mode: str = "full",
    ) -> Any:
        approval_cfg = self._settings.load().get("approval", {}) if self._settings else {}
        return await self.executor.execute(
            action_id=action_id,
            args=arguments,
            account_id=account_id,
            session_id=session_id,
            brain=brain,
            run_mode=run_mode,
            approval_config=approval_cfg,
        )

    def list_executions(self, limit: int = 50) -> list[dict[str, Any]]:
        records = self.storage.list_executions(limit=limit)
        return [r.to_dict() for r in records]
