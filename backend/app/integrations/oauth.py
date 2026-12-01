"""OAuth 2.0 authorization code flow engine with PKCE, state verification, and token lifecycle management."""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx

from app.integrations.models import OAuthSession
from app.integrations.storage import IntegrationStorage

OAUTH_SESSION_TTL_SECONDS = 900  # 15 minutes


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
    ) -> None:
        self.provider_id = provider_id
        self.authorize_url = authorize_url
        self.token_url = token_url
        self.revoke_url = revoke_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.use_pkce = use_pkce
        self.extra_auth_params = extra_auth_params or {}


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

        use_basic_auth = config.provider_id in ("notion", "twitter") and bool(config.client_secret)
        auth_tuple = (config.client_id, config.client_secret) if use_basic_auth else None

        async with httpx.AsyncClient(timeout=15.0, transport=self._http_transport) as client:
            resp = await client.post(config.token_url, data=data, headers=headers, auth=auth_tuple)
            if resp.status_code >= 400:
                err_text = resp.text[:400]
                raise RuntimeError(
                    f"OAuth token exchange failed with HTTP {resp.status_code} from {config.token_url}: {err_text}"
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
            raise ValueError("Cannot refresh credentials without a valid refresh_token.")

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

        use_basic_auth = config.provider_id in ("notion", "twitter") and bool(config.client_secret)
        auth_tuple = (config.client_id, config.client_secret) if use_basic_auth else None

        async with httpx.AsyncClient(timeout=15.0, transport=self._http_transport) as client:
            resp = await client.post(config.token_url, data=data, headers=headers, auth=auth_tuple)
            if resp.status_code >= 400:
                raise RuntimeError(
                    f"OAuth refresh failed with HTTP {resp.status_code}: {resp.text[:300]}"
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
