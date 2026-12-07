"""First-party Facebook Pages Integration Provider using Meta Graph API."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from typing import Any

import httpx

from app.integrations.models import (
    ActionDef,
    AuthType,
    ConnectedAccount,
    ProviderMeta,
    RiskLevel,
)
from app.integrations.oauth import OAuthClientConfig, _fetch_meta_json
from app.integrations.providers.base import BaseProvider

FACEBOOK_API_BASE = "https://graph.facebook.com/v20.0"
PAGE_API_BASE = "https://graph.facebook.com/v27.0"
PAGE_SCOPES = frozenset({"pages_show_list", "pages_read_engagement", "pages_manage_posts"})


def pinned_page_id() -> str:
    page = os.getenv("JARVIS_FACEBOOK_PAGE_ID", "").strip()
    if page and not re.fullmatch(r"[1-9][0-9]{5,24}", page):
        raise ValueError("Некорректный ID Страницы Facebook.")
    return page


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
                risk_level=RiskLevel.SENSITIVE,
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
        page = pinned_page_id()
        if page:
            if not config_id:
                raise ValueError("Для подключения Страницы нужна отдельная конфигурация Meta.")
            shared_id = os.getenv("JARVIS_FACEBOOK_SHARED_META_APP_ID", "").strip()
            if cid and cid == shared_id:
                from app.integrations.providers.instagram import InstagramProvider
                if InstagramProvider().get_oauth_config(settings).client_id == cid:
                    csec = os.getenv("JARVIS_INSTAGRAM_UNIFIED_APP_SECRET", "").strip() or csec
        extra_params = {"config_id": config_id} if config_id else {}

        return OAuthClientConfig(
            provider_id="facebook",
            client_id=cid,
            client_secret=csec,
            authorize_url="https://www.facebook.com/v21.0/dialog/oauth",
            token_url=f"{PAGE_API_BASE}/oauth/access_token" if page else "https://graph.facebook.com/v21.0/oauth/access_token",
            use_pkce=False,
            meta_facebook_page=bool(page),
            extra_auth_params=extra_params,
        )

    async def bind_page_token(self, initial_token: str, cfg: OAuthClientConfig) -> tuple[str, float]:
        """Select only the authorised Page and keep the Page token, not the login token."""
        expected = pinned_page_id()
        if not expected or not initial_token or not cfg.client_id or not cfg.client_secret:
            raise ValueError("Авторизация Страницы Facebook не настроена.")
        async with httpx.AsyncClient(transport=self._http_transport, timeout=12) as client:
            result = await client.get(
                f"{PAGE_API_BASE}/me/accounts",
                headers={"Authorization": f"Bearer {initial_token}"},
                params={"fields": "id,access_token,tasks", "limit": 50},
            )
        if result.status_code != 200:
            raise RuntimeError(f"Meta не подтвердила список Страниц: HTTP {result.status_code}.")
        payload = result.json()
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise RuntimeError("Meta вернула неожиданный формат списка Страниц.")
        # /me/accounts may enumerate other administered Pages. Never select or store them.
        matches = [item for item in rows if isinstance(item, dict) and str(item.get("id")) == expected]
        if len(matches) != 1:
            raise RuntimeError(
                f"Meta не подтвердила ID согласованной Страницы в списке "
                f"(получено объектов: {len(rows)}, совпадений: {len(matches)})."
            )
        row = matches[0]
        tasks = row.get("tasks")
        if not isinstance(tasks, list) or not set(tasks) & {
            "CREATE_CONTENT", "MANAGE", "PROFILE_PLUS_CREATE_CONTENT", "PROFILE_PLUS_MANAGE",
        }:
            raise RuntimeError("Meta не подтвердила право на публикации для выбранной Страницы.")
        page_token = row.get("access_token")
        if not isinstance(page_token, str) or not page_token or page_token == initial_token:
            raise RuntimeError("Meta не вернула отдельный токен Страницы.")
        params = {"input_token": page_token, "access_token": f"{cfg.client_id}|{cfg.client_secret}"}
        url = f"{PAGE_API_BASE}/debug_token"
        if self._http_transport is None:
            status, content = await asyncio.to_thread(_fetch_meta_json, url, params)
        else:
            async with httpx.AsyncClient(transport=self._http_transport, timeout=12) as client:
                debug = await client.get(url, params=params)
                status, content = debug.status_code, debug.content
        try:
            data = json.loads(content)["data"]
            scopes = set(data["scopes"])
            expires = [int(data.get(k) or 0) for k in ("expires_at", "data_access_expires_at")]
        except (ValueError, TypeError, KeyError):
            raise RuntimeError("Meta не подтвердила параметры токена Страницы.") from None
        if status != 200 or data.get("is_valid") is not True:
            raise RuntimeError(f"Meta не подтвердила действительность токена Страницы (HTTP {status}).")
        if str(data.get("app_id")) != cfg.client_id:
            raise RuntimeError("Токен Страницы выдан другому приложению Meta.")
        token_type = data.get("type")
        if token_type != "PAGE":
            kind = token_type if token_type in {"USER", "SYSTEM_USER", "APP", "CLIENT"} else "неизвестный"
            raise RuntimeError(f"Meta не подтвердила тип токена Страницы: {kind}.")
        if missing := (PAGE_SCOPES - {"pages_show_list"}) - scopes:
            raise RuntimeError("Токен Страницы не содержит прав: " + ", ".join(sorted(missing)) + ".")
        if extra := scopes - PAGE_SCOPES - {"public_profile"}:
            # Only permission identifiers; Meta response bodies and token values never leave the backend.
            known = {x for x in extra if isinstance(x, str) and re.fullmatch(r"[a-z][a-z_]{1,39}", x)}
            info = ", ".join(sorted(known)[:8])
            if len(extra) != len(known) or len(known) > 8:
                info += (", " if info else "") + "другие"
            raise RuntimeError("Meta вернула несогласованные права: " + info + ".")
        expiry = min((v for v in expires if v > 0), default=0)
        if expiry and expiry <= time.time():
            raise RuntimeError("Токен Страницы уже просрочен.")
        return page_token, float(expiry)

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

        expected = pinned_page_id()
        api_base = PAGE_API_BASE if expected else FACEBOOK_API_BASE
        # /me identifies the token holder; requesting a public Page ID is not equivalent.
        target = "me" if expected else (page_id if page_id and page_id != "me" else "me")

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(
                f"{api_base}/{target}?fields=id,name",
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code == 200:
                data = resp.json()
                if expected and str(data.get("id")) != expected:
                    return False, "Токен не принадлежит согласованной Странице Facebook.", {}
                name = data.get("name", "Facebook Account")
                return True, f"Facebook страница '{name}' активна", {
                    "id": data.get("id"),
                    "name": name,
                    **({"facebook_page_id": expected} if expected else {}),
                }
            return False, f"Ошибка Facebook API (HTTP {resp.status_code})", {}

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

        expected = pinned_page_id()
        api_base = PAGE_API_BASE if expected else FACEBOOK_API_BASE
        if expected:
            if account.metadata.get("facebook_page_id") != expected:
                raise ValueError("Переподключите согласованную Страницу Facebook.")
            if args.get("page_id") and str(args["page_id"]).strip() != expected:
                raise ValueError("Другая Страница Facebook не разрешена.")
            default_page_id = expected
        page_id = str(args.get("page_id") or default_page_id or "me").strip()
        headers = {"Authorization": f"Bearer {token}"}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            if action_id == "facebook_publish_post":
                message = str(args["message"]).strip()
                payload: dict[str, Any] = {"message": message}
                if args.get("link"):
                    payload["link"] = str(args["link"]).strip()

                resp = await client.post(f"{api_base}/{page_id}/feed", headers=headers, json=payload)
                if resp.status_code in (200, 201):
                    data = resp.json()
                    return {
                        "ok": True,
                        "post_id": data.get("id"),
                        "page_id": page_id,
                        "status": "опубликовано",
                    }
                raise RuntimeError(f"Facebook API Error (HTTP {resp.status_code})")

            if action_id == "facebook_get_page_posts":
                limit = int(args.get("limit") or 10)
                resp = await client.get(
                    f"{api_base}/{page_id}/feed?limit={limit}&fields=id,message,created_time,permalink_url",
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
                raise RuntimeError(f"Facebook API Error (HTTP {resp.status_code})")

            if action_id == "facebook_get_page_info":
                resp = await client.get(
                    f"{api_base}/{page_id}?fields=id,name,fan_count,category,website",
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
                raise RuntimeError(f"Facebook API Error (HTTP {resp.status_code})")

            raise NotImplementedError(f"Action {action_id} not implemented for Facebook provider")
