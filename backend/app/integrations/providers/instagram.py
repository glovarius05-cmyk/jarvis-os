"""First-party Instagram Integration Provider using Instagram Graph API."""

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

INSTAGRAM_AUTH_URL = "https://api.instagram.com/oauth/authorize"
INSTAGRAM_TOKEN_URL = "https://api.instagram.com/oauth/access_token"
INSTAGRAM_GRAPH_BASE = "https://graph.instagram.com"

INSTAGRAM_SCOPES = [
    "user_profile",
    "user_media",
]


class InstagramProvider(BaseProvider):
    """Native Instagram integration provider for posts, media feeds and profile data."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="instagram",
            name="Instagram",
            description="Просмотр профиля, получение медиа-ленты и публикация фото в Instagram.",
            category="social",
            auth_type=AuthType.OAUTH2,
            supported_scopes=INSTAGRAM_SCOPES,
            default_scopes=INSTAGRAM_SCOPES,
            icon="Camera",
            docs_url="https://developers.facebook.com/docs/instagram-basic-display-api",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="instagram_get_user_profile",
                provider_id="instagram",
                name="Профиль Instagram",
                description="Получить имя пользователя, тип аккаунта и количество медиа в Instagram.",
                parameters={
                    "type": "object",
                    "properties": {},
                },
                risk_level=RiskLevel.READ,
                tags=["instagram", "profile", "инстаграм", "профиль"],
            ),
            ActionDef(
                id="instagram_get_media",
                provider_id="instagram",
                name="Медиа-лента Instagram",
                description="Получить последние опубликованные посты, изображения и подписи из профиля Instagram.",
                parameters={
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "Количество постов для загрузки", "default": 10},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["instagram", "media", "posts", "посты", "лента"],
            ),
            ActionDef(
                id="instagram_publish_photo",
                provider_id="instagram",
                name="Опубликовать фото в Instagram",
                description="Опубликовать фотографию по прямому URL с текстовой подписью в ленту Instagram.",
                parameters={
                    "type": "object",
                    "properties": {
                        "image_url": {"type": "string", "description": "Прямой публичный URL изображения (JPG/PNG)"},
                        "caption": {"type": "string", "description": "Подпись и хэштеги к публикации", "default": ""},
                    },
                    "required": ["image_url"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["instagram", "publish", "photo", "опубликовать", "фото"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        integ = settings.get("integrations", {}) if isinstance(settings, dict) else {}
        ig_cfg = integ.get("instagram", {}) if isinstance(integ, dict) else {}

        client_id = str(ig_cfg.get("client_id") or "").strip() or os.getenv("INSTAGRAM_CLIENT_ID", "").strip()
        client_secret = str(ig_cfg.get("client_secret") or "").strip() or os.getenv("INSTAGRAM_CLIENT_SECRET", "").strip()

        return OAuthClientConfig(
            provider_id="instagram",
            authorize_url=INSTAGRAM_AUTH_URL,
            token_url=INSTAGRAM_TOKEN_URL,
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
                f"{INSTAGRAM_GRAPH_BASE}/me",
                params={"fields": "id,username,account_type", "access_token": access_token},
            )
            if resp.status_code == 200:
                data = resp.json()
                username = data.get("username", "")
                return True, f"Instagram подключен (@{username})", {"username": username, "account_type": data.get("account_type")}
            return False, f"Ошибка Instagram API (HTTP {resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        access_token = credentials.get("access_token", "")
        async with httpx.AsyncClient(transport=self._http_transport, timeout=20.0) as client:
            if action_id == "instagram_get_user_profile":
                resp = await client.get(
                    f"{INSTAGRAM_GRAPH_BASE}/me",
                    params={"fields": "id,username,account_type,media_count", "access_token": access_token},
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Ошибка получения профиля Instagram: {resp.text}")
                return resp.json()

            if action_id == "instagram_get_media":
                limit = int(args.get("limit", 10))
                resp = await client.get(
                    f"{INSTAGRAM_GRAPH_BASE}/me/media",
                    params={
                        "fields": "id,caption,media_type,media_url,permalink,timestamp",
                        "limit": limit,
                        "access_token": access_token,
                    },
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Не удалось получить ленту Instagram: {resp.text}")
                data = resp.json()
                return {"media": data.get("data", []), "count": len(data.get("data", []))}

            if action_id == "instagram_publish_photo":
                img_url = str(args.get("image_url", "")).strip()
                caption = str(args.get("caption", "")).strip()
                if not img_url:
                    raise ValueError("Параметр 'image_url' обязателен")

                # Step 1: Create media container
                c_resp = await client.post(
                    f"{INSTAGRAM_GRAPH_BASE}/me/media",
                    params={
                        "image_url": img_url,
                        "caption": caption,
                        "access_token": access_token,
                    },
                )
                if c_resp.status_code != 200:
                    raise RuntimeError(f"Не удалось создать медиа-контейнер Instagram: {c_resp.text}")
                container_id = c_resp.json().get("id")

                # Step 2: Publish media container
                p_resp = await client.post(
                    f"{INSTAGRAM_GRAPH_BASE}/me/media_publish",
                    params={
                        "creation_id": container_id,
                        "access_token": access_token,
                    },
                )
                if p_resp.status_code != 200:
                    raise RuntimeError(f"Не удалось опубликовать пост в Instagram: {p_resp.text}")
                post_id = p_resp.json().get("id")
                return {"success": True, "post_id": post_id, "image_url": img_url}

            raise ValueError(f"Неизвестное действие Instagram: {action_id}")
