"""OAuth 2.0 authorization code flow engine with PKCE, state verification, and token lifecycle management."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import secrets
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

import httpx

from app.integrations.models import OAuthSession
from app.integrations.storage import IntegrationStorage

OAUTH_SESSION_TTL_SECONDS = 900  # 15 minutes


_META_IG_UNIFIED_TOKEN_URL = "https://graph.facebook.com/v27.0/oauth/access_token"


class _NoTokenRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _fetch_meta_ig_token(params: dict[str, str]) -> tuple[int, bytes]:
    return _fetch_meta_json(_META_IG_UNIFIED_TOKEN_URL, params)


def _fetch_meta_json(url: str, params: dict[str, str]) -> tuple[int, bytes]:
    # urllib avoids the httpx client logger, which can print the entire request URL.
    # Do not propagate network exceptions containing request details.
    request = Request(f"{url}?{urlencode(params)}",
                      headers={"Accept": "application/json"}, method="GET")
    try:
        with build_opener(_NoTokenRedirects()).open(request, timeout=15) as resp:
            return resp.status, resp.read(64 * 1024)
    except HTTPError as exc:
        with exc:
            return exc.code, exc.read(64 * 1024)
    except (URLError, TimeoutError, OSError):
        raise RuntimeError("Не удалось связаться с Meta для проверки авторизации.") from None


class OAuthRefreshError(RuntimeError):
    """Classified OAuth token refresh error without exposing secrets or raw payloads."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind  # "invalid_grant" | "invalid_client" | "temporary"
        self.message = message


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE (code_verifier, code_challenge)."""
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def generate_state_token() -> str:
    """Generate cryptographically secure one-time state token."""
    return secrets.token_urlsafe(32)


class OAuthClientConfig:
    """OAuth provider endpoint configuration."""

    def __init__(
        self,
        *,
        provider_id: str,
        authorize_url: str,
        token_url: str,
        revoke_url: str = "",
        client_id: str = "",
        client_secret: str = "",
        use_pkce: bool = True,
        extra_auth_params: dict[str, str] | None = None,
        meta_instagram_unified: bool = False,
        meta_facebook_page: bool = False,
    ) -> None:
        self.provider_id = provider_id
        self.authorize_url = authorize_url
        self.token_url = token_url
        self.revoke_url = revoke_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.use_pkce = use_pkce
        self.extra_auth_params = extra_auth_params or {}
        self.meta_instagram_unified = meta_instagram_unified
        self.meta_facebook_page = meta_facebook_page


class OAuthEngine:
    """Handles OAuth 2.0 flow initiation, callback verification, token exchange, and refresh."""

    def __init__(
        self,
        storage: IntegrationStorage,
        *,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._storage = storage
        self._http_transport = http_transport

    def build_authorization_url(
        self,
        config: OAuthClientConfig,
        *,
        redirect_uri: str,
        scopes: list[str],
        account_name: str = "",
    ) -> tuple[str, str]:
        """Creates an active OAuthSession and returns (authorization_url, state)."""
        if not config.client_id:
            raise ValueError(f"OAuth Client ID is not configured for provider '{config.provider_id}'.")

        state = generate_state_token()
        verifier = ""
        challenge = ""
        if config.use_pkce:
            verifier, challenge = generate_pkce_pair()

        now = time.time()
        session = OAuthSession(
            state=state,
            provider_id=config.provider_id,
            code_verifier=verifier,
            redirect_uri=redirect_uri,
            requested_scopes=scopes,
            account_name=account_name,
            created_at=now,
            expires_at=now + OAUTH_SESSION_TTL_SECONDS,
        )
        self._storage.create_oauth_session(session)

        params: dict[str, str] = {
            "response_type": "code",
            "client_id": config.client_id,
            "redirect_uri": redirect_uri,
            "state": state,
            **config.extra_auth_params,
        }
        if scopes and "config_id" not in config.extra_auth_params:
            params["scope"] = " ".join(scopes)
        if config.use_pkce and challenge:
            params["code_challenge"] = challenge
            params["code_challenge_method"] = "S256"

        auth_url = f"{config.authorize_url}?{urlencode(params)}"
        return auth_url, state

    async def exchange_code(
        self,
        config: OAuthClientConfig,
        *,
        code: str,
        state: str,
    ) -> tuple[dict[str, Any], OAuthSession]:
        """Validates state, consumes the one-time session, and performs server-side token exchange."""
        session = self._storage.consume_oauth_session(state)
        if session is None:
            raise ValueError("Invalid, expired, or previously consumed OAuth state token.")

        if session.provider_id != config.provider_id:
            raise ValueError(f"State provider mismatch: expected {config.provider_id}, got {session.provider_id}")

        if config.meta_facebook_page:
            if (config.provider_id != "facebook" or config.token_url != _META_IG_UNIFIED_TOKEN_URL
                    or not config.client_id or not config.client_secret):
                raise RuntimeError("Не настроен OAuth-клиент для Страницы Facebook.")
            params = {
                "client_id": config.client_id, "client_secret": config.client_secret,
                "code": code, "redirect_uri": session.redirect_uri,
            }
            if self._http_transport is None:
                status, content = await asyncio.to_thread(_fetch_meta_json, config.token_url, params)
            else:
                async with httpx.AsyncClient(timeout=15, transport=self._http_transport) as client:
                    resp = await client.get(config.token_url, params=params)
                    status, content = resp.status_code, resp.content
            try:
                token_data = json.loads(content)
            except (ValueError, UnicodeError):
                token_data = {}
            if status != 200 or not isinstance(token_data, dict) or not token_data.get("access_token"):
                error = token_data.get("error") if isinstance(token_data, dict) else None
                codes = [error.get(k) for k in ("code", "error_subcode")] if isinstance(error, dict) else []
                label = ", ".join(str(c) for c in codes if type(c) is int)
                raise RuntimeError(f"Meta отклонила OAuth Facebook: HTTP {status}; код {label or 'не указан'}.")
            return token_data, session

        if config.meta_instagram_unified:
            if (config.provider_id != "instagram" or config.token_url != _META_IG_UNIFIED_TOKEN_URL
                    or not config.client_id or not config.client_secret):
                raise RuntimeError("Не настроен OAuth-клиент для Instagram Unified Login.")
            # Bind the exchange to the exact redirect from the original authorization.
            params = {"client_id": config.client_id, "client_secret": config.client_secret,
                      "code": code, "redirect_uri": session.redirect_uri}
            if self._http_transport is None:
                status, content = await asyncio.to_thread(_fetch_meta_ig_token, params)
            else:
                async with httpx.AsyncClient(timeout=15, transport=self._http_transport) as client:
                    resp = await client.get(_META_IG_UNIFIED_TOKEN_URL, params=params)
                    status, content = resp.status_code, resp.content
            try:
                payload = json.loads(content)
            except (ValueError, UnicodeError):
                payload = {}
            if status != 200 or not isinstance(payload, dict) or not payload.get("access_token"):
                error = payload.get("error") if isinstance(payload, dict) else None
                codes = [error.get(k) for k in ("code", "error_subcode")] if isinstance(error, dict) else []
                numeric = ", ".join(str(c) for c in codes if type(c) is int)
                label = f" (код Meta: {numeric})" if numeric else ""
                raise RuntimeError(f"Meta отклонила обмен кода Instagram: HTTP {status}{label}.")
            return payload, session

        data: dict[str, str] = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": session.redirect_uri,
            "client_id": config.client_id,
        }
        if config.client_secret:
            data["client_secret"] = config.client_secret
        if session.code_verifier:
            data["code_verifier"] = session.code_verifier

        headers = {
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        }

        use_basic_auth = config.provider_id in ("notion", "twitter", "zoom") and bool(config.client_secret)
        auth_tuple = (config.client_id, config.client_secret) if use_basic_auth else None

        async with httpx.AsyncClient(timeout=15.0, transport=self._http_transport) as client:
            resp = await client.post(config.token_url, data=data, headers=headers, auth=auth_tuple)
            if resp.status_code >= 400:
                raise RuntimeError(
                    f"OAuth token exchange failed with HTTP {resp.status_code} from {config.token_url}."
                )
            token_data = resp.json()

        return token_data, session

    async def refresh_access_token(
        self,
        config: OAuthClientConfig,
        refresh_token: str,
    ) -> dict[str, Any]:
        """Exchange refresh_token for a fresh access_token."""
        if not refresh_token:
            raise OAuthRefreshError("invalid_grant", "Отсутствует refresh token. Переподключите аккаунт в Integration Hub.")
        if not config.client_id:
            raise OAuthRefreshError(
                "invalid_client",
                f"OAuth Client ID не настроен для провайдера '{config.provider_id}'. Проверьте настройки OAuth-клиента.",
            )

        data: dict[str, str] = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": config.client_id,
        }
        if config.client_secret:
            data["client_secret"] = config.client_secret

        headers = {
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        }

        use_basic_auth = config.provider_id in ("notion", "twitter", "zoom") and bool(config.client_secret)
        auth_tuple = (config.client_id, config.client_secret) if use_basic_auth else None

        try:
            async with httpx.AsyncClient(timeout=15.0, transport=self._http_transport) as client:
                resp = await client.post(config.token_url, data=data, headers=headers, auth=auth_tuple)
        except (httpx.TimeoutException, httpx.NetworkError, TimeoutError, ConnectionError) as exc:
            raise OAuthRefreshError(
                "temporary",
                f"Временный сбой сети при обновлении OAuth-токена ({type(exc).__name__}). Повторите запрос позже.",
            ) from exc

        if resp.status_code >= 400:
            try:
                payload = resp.json()
                if not isinstance(payload, dict):
                    payload = {}
            except Exception:  # noqa: BLE001
                payload = {}
            err_code = str(payload.get("error") or payload.get("reason") or "").strip().lower()
            err_desc = str(payload.get("error_description") or "").strip().lower()

            if "invalid_grant" in err_code or "expired_token" in err_code:
                raise OAuthRefreshError(
                    "invalid_grant",
                    "Срок действия refresh token истёк или доступ отозван (invalid_grant). Переподключите аккаунт в Integration Hub.",
                )
            if "invalid_client" in err_code or "unauthorized_client" in err_code or (
                resp.status_code == 401 and "client" in err_desc
            ):
                raise OAuthRefreshError(
                    "invalid_client",
                    "Ошибка OAuth-клиента (invalid_client). Проверьте Client ID / Client Secret в настройках или переподключите аккаунт.",
                )
            if resp.status_code in (429, 500, 502, 503, 504):
                raise OAuthRefreshError(
                    "temporary",
                    f"Временный сбой провайдера при обновлении токена (HTTP {resp.status_code}). Повторите запрос позже.",
                )
            raise OAuthRefreshError(
                "invalid_grant" if resp.status_code in (400, 401) else "temporary",
                f"Ошибка обновления OAuth-токена (HTTP {resp.status_code}). Переподключите аккаунт в Integration Hub.",
            )

        return resp.json()

    async def revoke_token(
        self,
        config: OAuthClientConfig,
        token: str,
    ) -> bool:
        """Call provider revoke URL if supported."""
        if not config.revoke_url or not token:
            return True

        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }
        data = {"token": token}
        try:
            async with httpx.AsyncClient(timeout=10.0, transport=self._http_transport) as client:
                res = await client.post(config.revoke_url, data=data, headers=headers)
                return res.status_code < 400
        except Exception:
            return False
