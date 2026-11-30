"""Shared Google OAuth2 and REST API client helpers."""

from __future__ import annotations

import os
from typing import Any

from app.integrations.oauth import OAuthClientConfig

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"


def get_google_client_credentials(settings: dict[str, Any]) -> tuple[str, str]:
    """Resolve Google OAuth client ID and Secret from settings or environment."""
    integ = settings.get("integrations", {}) if isinstance(settings, dict) else {}
    google_cfg = integ.get("google", {}) if isinstance(integ, dict) else {}

    client_id = (
        str(google_cfg.get("client_id") or "").strip()
        or str(settings.get("google_client_id") or "").strip()
        or os.getenv("GOOGLE_CLIENT_ID", "").strip()
    )
    client_secret = (
        str(google_cfg.get("client_secret") or "").strip()
        or str(settings.get("google_client_secret") or "").strip()
        or os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    )
    return client_id, client_secret


def build_google_oauth_config(provider_id: str, settings: dict[str, Any]) -> OAuthClientConfig:
    client_id, client_secret = get_google_client_credentials(settings)
    return OAuthClientConfig(
        provider_id=provider_id,
        authorize_url=GOOGLE_AUTH_URL,
        token_url=GOOGLE_TOKEN_URL,
        revoke_url=GOOGLE_REVOKE_URL,
        client_id=client_id,
        client_secret=client_secret,
        use_pkce=True,
        extra_auth_params={
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
        },
    )
