"""First-party Facebook Pages Integration Provider using Meta Graph API."""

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

FACEBOOK_API_BASE = "https://graph.facebook.com/v20.0"


class FacebookProvider(BaseProvider):
    """Native Facebook Pages integration provider for posting updates, managing feed and reading page analytics."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="facebook",
            name="Facebook",
            description="Публикация постов на бизнес-страницах Facebook, чтение ленты и получение информации через Graph API.",
            category="social",
            auth_type=AuthType.OAUTH2,
            supported_scopes=["pages_show_list", "pages_read_engagement", "pages_manage_posts"],
            default_scopes=["pages_show_list", "pages_read_engagement", "pages_manage_posts"],
            icon="Share2",
            docs_url="https://developers.facebook.com/docs/pages-api",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="facebook_publish_post",
                provider_id="facebook",
                name="Опубликовать пост на странице Facebook",
                description="Опубликовать текстовый пост или новость со ссылкой на бизнес-странице Facebook.",
                parameters={
                    "type": "object",
                    "properties": {
                        "message": {"type": "string", "description": "Текст публикации"},
                        "page_id": {"type": "string", "description": "ID страницы Facebook (если не указано, используется подключенная страница)", "default": ""},
                        "link": {"type": "string", "description": "Веб-ссылка для прикрепления к посту (опционально)", "default": ""},
                    },
                    "required": ["message"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["facebook", "post", "фейсбук", "пост", "страница", "публикация"],
            ),
            ActionDef(
                id="facebook_get_page_posts",
                provider_id="facebook",
                name="Получить посты со страницы Facebook",
                description="Получить список последних опубликованных постов на странице Facebook.",
                parameters={
                    "type": "object",
                    "properties": {
                        "page_id": {"type": "string", "description": "ID страницы Facebook", "default": ""},
                        "limit": {"type": "integer", "description": "Максимальное число постов", "default": 10},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["facebook", "feed", "посты", "лента"],
            ),
            ActionDef(
                id="facebook_get_page_info",
                provider_id="facebook",
                name="Информация о странице Facebook",
                description="Получить информацию о странице: название, подписчики, категория и веб-сайт.",
                parameters={
                    "type": "object",
                    "properties": {
                        "page_id": {"type": "string", "description": "ID страницы Facebook", "default": ""},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["facebook", "page", "страница", "инфо"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        integ = settings.get("integrations", {}) if isinstance(settings, dict) else {}
        fb_cfg = integ.get("facebook", {}) if isinstance(integ, dict) else {}

        cid = (
            str(fb_cfg.get("client_id") or "").strip()
            or (str(settings.get("facebook_client_id") or "").strip() if settings else "")
            or os.getenv("FACEBOOK_CLIENT_ID", "").strip()
        )
        csec = (
            str(fb_cfg.get("client_secret") or "").strip()
            or (str(settings.get("facebook_client_secret") or "").strip() if settings else "")
            or os.getenv("FACEBOOK_CLIENT_SECRET", "").strip()
        )
        config_id = str(fb_cfg.get("config_id") or "").strip() or os.getenv("FACEBOOK_CONFIG_ID", "").strip()
        extra_params = {"config_id": config_id} if config_id else {}

        return OAuthClientConfig(
            provider_id="facebook",
            client_id=cid,
            client_secret=csec,
            authorize_url="https://www.facebook.com/v21.0/dialog/oauth",
            token_url="https://graph.facebook.com/v21.0/oauth/access_token",
            use_pkce=False,
            extra_auth_params=extra_params,
        )

    def _resolve_connection_params(
        self,
        credentials: dict[str, Any],
        settings: dict[str, Any] | None = None,
    ) -> tuple[str, str]:
        tok = str(
            credentials.get("access_token")
            or credentials.get("api_key")
            or (settings.get("facebook_access_token") if settings else None)
            or os.getenv("FACEBOOK_ACCESS_TOKEN", "")
        ).strip()

        page_id = str(
            credentials.get("page_id")
            or (settings.get("facebook_page_id") if settings else None)
            or os.getenv("FACEBOOK_PAGE_ID", "me")
        ).strip()

        return tok, page_id

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        token, page_id = self._resolve_connection_params(credentials)
        if not token:
            return False, "Facebook Access Token не указан", {}

        target = page_id if page_id and page_id != "me" else "me"

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(
                f"{FACEBOOK_API_BASE}/{target}?fields=id,name",
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code == 200:
                data = resp.json()
                name = data.get("name", "Facebook Account")
                return True, f"Facebook страница '{name}' активна", {
                    "id": data.get("id"),
                    "name": name,
                }
            return False, f"Ошибка Facebook API ({resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        token, default_page_id = self._resolve_connection_params(credentials)
        if not token:
            raise ValueError("Facebook Access Token не настроен")

        page_id = str(args.get("page_id") or default_page_id or "me").strip()
        headers = {"Authorization": f"Bearer {token}"}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            if action_id == "facebook_publish_post":
                message = str(args["message"]).strip()
                payload: dict[str, Any] = {"message": message}
                if args.get("link"):
                    payload["link"] = str(args["link"]).strip()

                resp = await client.post(f"{FACEBOOK_API_BASE}/{page_id}/feed", headers=headers, json=payload)
                if resp.status_code in (200, 201):
                    data = resp.json()
                    return {
                        "ok": True,
                        "post_id": data.get("id"),
                        "page_id": page_id,
                        "status": "опубликовано",
                    }
                raise RuntimeError(f"Facebook API Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "facebook_get_page_posts":
                limit = int(args.get("limit") or 10)
                resp = await client.get(
                    f"{FACEBOOK_API_BASE}/{page_id}/feed?limit={limit}&fields=id,message,created_time,permalink_url",
                    headers=headers,
                )
                if resp.status_code == 200:
                    data = resp.json().get("data", [])
                    out = []
                    for p in data:
                        out.append({
                            "id": p.get("id"),
                            "message": p.get("message", ""),
                            "created_time": p.get("created_time"),
                            "url": p.get("permalink_url"),
                        })
                    return {"count": len(out), "posts": out}
                raise RuntimeError(f"Facebook API Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "facebook_get_page_info":
                resp = await client.get(
                    f"{FACEBOOK_API_BASE}/{page_id}?fields=id,name,fan_count,category,website",
                    headers=headers,
                )
                if resp.status_code == 200:
                    d = resp.json()
                    return {
                        "id": d.get("id"),
                        "name": d.get("name"),
                        "followers": d.get("fan_count", 0),
                        "category": d.get("category"),
                        "website": d.get("website"),
                    }
                raise RuntimeError(f"Facebook API Error ({resp.status_code}): {resp.text[:200]}")

            raise NotImplementedError(f"Action {action_id} not implemented for Facebook provider")
