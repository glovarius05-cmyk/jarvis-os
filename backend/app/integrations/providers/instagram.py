"""First-party Instagram Integration Provider using Instagram Graph API."""

from __future__ import annotations

import os
import re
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

INSTAGRAM_AUTH_URL = "https://www.facebook.com/v21.0/dialog/oauth"
INSTAGRAM_TOKEN_URL = "https://graph.facebook.com/v21.0/oauth/access_token"
INSTAGRAM_GRAPH_BASE = "https://graph.instagram.com"
FACEBOOK_GRAPH_BASE = "https://graph.facebook.com/v21.0"
UNIFIED_GRAPH_BASE = "https://graph.facebook.com/v27.0"
UNIFIED_SCOPES = ["instagram_basic", "instagram_content_publish"]

INSTAGRAM_SCOPES = [
    "instagram_basic",
    "instagram_content_publish",
    "pages_show_list",
    "pages_read_engagement",
]


def _unified_login() -> tuple[str, str]:
    config_id = os.getenv("JARVIS_INSTAGRAM_UNIFIED_CONFIG_ID", "").strip()
    username = os.getenv("JARVIS_INSTAGRAM_UNIFIED_USERNAME", "").strip().casefold()
    if not config_id and not username:
        return "", ""
    if not re.fullmatch(r"[1-9][0-9]{5,24}", config_id) or not re.fullmatch(r"[a-z0-9._]{1,30}", username):
        raise ValueError("Не настроены ID конфигурации и точное имя аккаунта Instagram Unified Login.")
    return config_id, username


def _instagram_http_error(response: httpx.Response) -> str:
    # Meta error bodies can contain request details; never return them to users or logs.
    try:
        body = response.json()
        error = body.get("error") if isinstance(body, dict) else None
        code = error.get("code") if isinstance(error, dict) else None
    except ValueError:
        code = None
    return f"HTTP {response.status_code}" + (f", код Meta #{code}" if type(code) is int else "")


class InstagramProvider(BaseProvider):
    """Native Instagram integration provider for posts, media feeds and profile data."""

    @property
    def meta(self) -> ProviderMeta:
        unified_id, _ = _unified_login()
        scopes = UNIFIED_SCOPES if unified_id else INSTAGRAM_SCOPES
        return ProviderMeta(
            id="instagram",
            name="Instagram",
            description="Просмотр профиля, получение медиа-ленты и публикация фото в Instagram.",
            category="social",
            auth_type=AuthType.OAUTH2,
            supported_scopes=scopes,
            default_scopes=scopes,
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
                risk_level=RiskLevel.SENSITIVE,
                tags=["instagram", "publish", "photo", "опубликовать", "фото"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        integ = settings.get("integrations", {}) if isinstance(settings, dict) else {}
        ig_cfg = integ.get("instagram", {}) if isinstance(integ, dict) else {}

        client_id = str(ig_cfg.get("client_id") or "").strip() or os.getenv("INSTAGRAM_CLIENT_ID", "").strip()
        client_secret = str(ig_cfg.get("client_secret") or "").strip() or os.getenv("INSTAGRAM_CLIENT_SECRET", "").strip()
        config_id = str(ig_cfg.get("config_id") or "").strip() or os.getenv("INSTAGRAM_CONFIG_ID", "").strip()

        unified_id, _ = _unified_login()
        if unified_id:
            # Keep this deployment-specific app secret in a protected systemd environment file,
            # not the dashboard's nested provider settings.
            client_secret = os.getenv("JARVIS_INSTAGRAM_UNIFIED_APP_SECRET", "").strip() or client_secret
        extra_params: dict[str, str] = {}
        if unified_id:
            extra_params = {
                "config_id": unified_id, "override_default_response_type": "true",
                "display": "popup", "prompt": "login",
            }
        elif config_id:
            extra_params["config_id"] = config_id

        return OAuthClientConfig(
            provider_id="instagram",
            authorize_url="https://www.facebook.com/dialog/oauth" if unified_id else INSTAGRAM_AUTH_URL,
            token_url=f"{UNIFIED_GRAPH_BASE}/oauth/access_token" if unified_id else INSTAGRAM_TOKEN_URL,
            client_id=client_id,
            client_secret=client_secret,
            use_pkce=False,
            extra_auth_params=extra_params,
            meta_instagram_unified=bool(unified_id),
        )

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        access_token = credentials.get("access_token", "")
        if not access_token:
            return False, "Access token missing", {}

        unified_id, expected = _unified_login()
        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            if unified_id:
                response = await client.get(
                    f"{UNIFIED_GRAPH_BASE}/me/assigned_instagram_accounts",
                    params={"fields": "id,username"},
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                if response.status_code != 200:
                    return False, f"Instagram Unified Login: {_instagram_http_error(response)}", {}
                try:
                    body = response.json()
                except ValueError:
                    return False, "Meta не вернула список назначенных аккаунтов Instagram.", {}
                accounts = body.get("data") if isinstance(body, dict) else None
                if not isinstance(accounts, list) or len(accounts) != 1 or not isinstance(accounts[0], dict):
                    return False, "Предоставьте доступ ровно к одному профессиональному аккаунту Instagram.", {}
                obj = accounts[0]
                username = str(obj.get("username") or "")
                ig_id = str(obj.get("id") or "")
                if username.casefold() != expected or not re.fullmatch(r"[1-9][0-9]{5,24}", ig_id):
                    return False, f"Meta не подтвердила доступ к ожидаемому аккаунту @{expected}.", {}
                return True, f"Instagram подключен (@{username})", {
                    "username": username, "ig_user_id": ig_id, "instagram_login": "unified",
                    "instagram_config_id": unified_id,
                }

            # 1. Try Facebook Graph API (Unified Login / Business Login)
            fb_resp = await client.get(
                f"{FACEBOOK_GRAPH_BASE}/me/accounts",
                params={
                    "fields": "id,name,instagram_business_account{id,username,media_count}",
                    "access_token": access_token,
                },
            )
            if fb_resp.status_code == 200:
                pages = fb_resp.json().get("data", [])
                for page in pages:
                    ig_biz = page.get("instagram_business_account")
                    if isinstance(ig_biz, dict) and ig_biz.get("id"):
                        username = ig_biz.get("username") or page.get("name") or "instagram_business"
                        return (
                            True,
                            f"Instagram подключен (@{username})",
                            {
                                "username": username,
                                "ig_user_id": ig_biz["id"],
                                "page_id": page.get("id"),
                                "account_type": "BUSINESS",
                            },
                        )

            # 2. Fallback to Instagram Graph API /me (direct IG token or test mock)
            resp = await client.get(
                f"{INSTAGRAM_GRAPH_BASE}/me",
                params={"fields": "id,username,account_type", "access_token": access_token},
            )
            if resp.status_code == 200:
                data = resp.json()
                username = data.get("username", "")
                if username:
                    return True, f"Instagram подключен (@{username})", {"username": username, "account_type": data.get("account_type")}

            # 3. Fallback to Facebook /me if user authorized without a linked Page yet
            me_resp = await client.get(
                f"{FACEBOOK_GRAPH_BASE}/me",
                params={"fields": "id,name", "access_token": access_token},
            )
            if me_resp.status_code == 200:
                me_data = me_resp.json()
                name = me_data.get("name") or me_data.get("id") or "meta_user"
                return (
                    True,
                    f"Meta / Instagram подключен ({name}). Если аккаунт Instagram еще не связан со Страницей Facebook, привяжите его в настройках Instagram.",
                    {"username": name, "fb_user_id": me_data.get("id"), "account_type": "META"},
                )

            return False, f"Ошибка Instagram API (HTTP {resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        access_token = credentials.get("access_token", "")
        meta = account.metadata or {}
        ig_user_id = meta.get("ig_user_id")
        config_id, expected = _unified_login()
        unified = meta.get("instagram_login") == "unified"
        if config_id and (not unified or meta.get("instagram_config_id") != config_id
                          or str(meta.get("username") or "").casefold() != expected):
            raise ValueError("Переподключите ожидаемый аккаунт через Instagram Unified Login.")
        if unified and not re.fullmatch(r"[1-9][0-9]{5,24}", str(ig_user_id or "")):
            raise ValueError("Не подтверждён идентификатор аккаунта Instagram.")
        if unified:
            base_node = f"{UNIFIED_GRAPH_BASE}/{ig_user_id}"
            headers = {"Authorization": f"Bearer {access_token}"}
            auth_params = {}
        else:
            base_node = f"{FACEBOOK_GRAPH_BASE}/{ig_user_id}" if ig_user_id else f"{INSTAGRAM_GRAPH_BASE}/me"
            headers = {}
            auth_params = {"access_token": access_token}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=20.0) as client:
            if action_id == "instagram_get_user_profile":
                fields = "id,username,media_count" if ig_user_id else "id,username,account_type,media_count"
                resp = await client.get(
                    base_node,
                    params={"fields": fields, **auth_params},
                    headers=headers,
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Ошибка получения профиля Instagram: {_instagram_http_error(resp)}")
                return resp.json()

            if action_id == "instagram_get_media":
                limit = int(args.get("limit", 10))
                resp = await client.get(
                    f"{base_node}/media",
                    params={
                        "fields": "id,caption,media_type,media_url,permalink,timestamp",
                        "limit": limit,
                        **auth_params,
                    },
                    headers=headers,
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Не удалось получить ленту Instagram: {_instagram_http_error(resp)}")
                data = resp.json()
                return {"media": data.get("data", []), "count": len(data.get("data", []))}

            if action_id == "instagram_publish_photo":
                img_url = str(args.get("image_url", "")).strip()
                caption = str(args.get("caption", "")).strip()
                if not img_url:
                    raise ValueError("Параметр 'image_url' обязателен")

                # Step 1: Create media container
                c_resp = await client.post(
                    f"{base_node}/media",
                    params=auth_params if unified else {
                        "image_url": img_url, "caption": caption, **auth_params,
                    },
                    data={"image_url": img_url, "caption": caption} if unified else None,
                    headers=headers,
                )
                if c_resp.status_code != 200:
                    raise RuntimeError(f"Не удалось создать медиа-контейнер Instagram: {_instagram_http_error(c_resp)}")
                container_id = c_resp.json().get("id")
                if not container_id:
                    raise RuntimeError("Meta не вернула идентификатор медиа-контейнера Instagram.")

                # Step 2: Publish media container
                p_resp = await client.post(
                    f"{base_node}/media_publish",
                    params=auth_params if unified else {"creation_id": container_id, **auth_params},
                    data={"creation_id": container_id} if unified else None,
                    headers=headers,
                )
                if p_resp.status_code != 200:
                    raise RuntimeError(f"Не удалось опубликовать пост в Instagram: {_instagram_http_error(p_resp)}")
                post_id = p_resp.json().get("id")
                return {"success": True, "post_id": post_id, "image_url": img_url}

            raise ValueError(f"Неизвестное действие Instagram: {action_id}")
