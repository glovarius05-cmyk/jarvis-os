"""First-party Threads Integration Provider using official Threads API."""

from __future__ import annotations

import os
from typing import Any

import httpx

from app.integrations.models import (
    ActionDef,
    AuthType,
    ConnectedAccount,
    ProviderMeta,
    RiskLevel,
)
from app.integrations.oauth import OAuthClientConfig
from app.integrations.providers.base import BaseProvider

THREADS_AUTH_URL = "https://threads.net/oauth/authorize"
THREADS_TOKEN_URL = "https://graph.threads.net/oauth/access_token"
THREADS_API_BASE = "https://graph.threads.net/v1.0"

THREADS_SCOPES = [
    "threads_basic",
    "threads_content_publish",
]


class ThreadsProvider(BaseProvider):
    """Native Threads integration provider for micro-blogging and posts."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="threads",
            name="Threads",
            description="Публикация текстовых обновлений и чтение профиля в социальной сети Threads.",
            category="social",
            auth_type=AuthType.OAUTH2,
            supported_scopes=THREADS_SCOPES,
            default_scopes=THREADS_SCOPES,
            icon="MessageSquare",
            docs_url="https://developers.facebook.com/docs/threads",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="threads_get_user_profile",
                provider_id="threads",
                name="Профиль Threads",
                description="Получить информацию о пользователе и имени профиля в Threads.",
                parameters={
                    "type": "object",
                    "properties": {},
                },
                risk_level=RiskLevel.READ,
                tags=["threads", "profile", "тредс", "профиль"],
            ),
            ActionDef(
                id="threads_post_thread",
                provider_id="threads",
                name="Опубликовать пост в Threads",
                description="Опубликовать текстовое сообщение (до 500 символов) в ленту Threads.",
                parameters={
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "Текст публикации в Threads"},
                    },
                    "required": ["text"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["threads", "post", "publish", "тредс", "опубликовать"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        integ = settings.get("integrations", {}) if isinstance(settings, dict) else {}
        th_cfg = integ.get("threads", {}) if isinstance(integ, dict) else {}

        client_id = str(th_cfg.get("client_id") or "").strip() or os.getenv("THREADS_CLIENT_ID", "").strip()
        client_secret = str(th_cfg.get("client_secret") or "").strip() or os.getenv("THREADS_CLIENT_SECRET", "").strip()

        return OAuthClientConfig(
            provider_id="threads",
            authorize_url=THREADS_AUTH_URL,
            token_url=THREADS_TOKEN_URL,
            client_id=client_id,
            client_secret=client_secret,
            use_pkce=False,
        )

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        access_token = credentials.get("access_token", "")
        if not access_token:
            return False, "Access token missing", {}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(
                f"{THREADS_API_BASE}/me",
                params={"fields": "id,username,threads_profile_picture_url", "access_token": access_token},
            )
            if resp.status_code == 200:
                data = resp.json()
                username = data.get("username", "")
                return True, f"Threads подключен (@{username})", {"username": username}
            return False, f"Ошибка Threads API (HTTP {resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        access_token = credentials.get("access_token", "")
        async with httpx.AsyncClient(transport=self._http_transport, timeout=20.0) as client:
            if action_id == "threads_get_user_profile":
                resp = await client.get(
                    f"{THREADS_API_BASE}/me",
                    params={"fields": "id,username,threads_profile_picture_url", "access_token": access_token},
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Ошибка получения профиля Threads: {resp.text}")
                return resp.json()

            if action_id == "threads_post_thread":
                text = str(args.get("text", "")).strip()
                if not text:
                    raise ValueError("Параметр 'text' обязателен для публикации в Threads")

                # Step 1: Create container
                c_resp = await client.post(
                    f"{THREADS_API_BASE}/me/threads",
                    params={
                        "media_type": "TEXT",
                        "text": text,
                        "access_token": access_token,
                    },
                )
                if c_resp.status_code != 200:
                    raise RuntimeError(f"Не удалось создать контейнер Threads: {c_resp.text}")
                creation_id = c_resp.json().get("id")

                # Step 2: Publish
                p_resp = await client.post(
                    f"{THREADS_API_BASE}/me/threads_publish",
                    params={
                        "creation_id": creation_id,
                        "access_token": access_token,
                    },
                )
                if p_resp.status_code != 200:
                    raise RuntimeError(f"Не удалось опубликовать пост в Threads: {p_resp.text}")
                post_id = p_resp.json().get("id")
                return {"success": True, "post_id": post_id, "text": text}

            raise ValueError(f"Неизвестное действие Threads: {action_id}")
