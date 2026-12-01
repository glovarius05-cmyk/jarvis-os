"""First-party LinkedIn Integration Provider using official LinkedIn REST API v2."""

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

LINKEDIN_API_BASE = "https://api.linkedin.com/v2"


class LinkedInProvider(BaseProvider):
    """Native LinkedIn integration provider for social posts, company updates, and profile data."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="linkedin",
            name="LinkedIn",
            description="Публикация профессиональных постов, чтение профиля и получение ленты публикаций через LinkedIn API.",
            category="social",
            auth_type=AuthType.OAUTH2,
            supported_scopes=["openid", "profile", "email", "w_member_social"],
            default_scopes=["openid", "profile", "email", "w_member_social"],
            icon="Share2",
            docs_url="https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/share-on-linkedin",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="linkedin_create_post",
                provider_id="linkedin",
                name="Опубликовать пост в LinkedIn",
                description="Опубликовать текстовый пост или новость в профиле пользователя или на странице компании в LinkedIn.",
                parameters={
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "Текст публикации"},
                        "visibility": {
                            "type": "string",
                            "description": "Видимость публикации: 'PUBLIC' (для всех) или 'CONNECTIONS' (только контакты)",
                            "enum": ["PUBLIC", "CONNECTIONS"],
                            "default": "PUBLIC",
                        },
                        "author_urn": {"type": "string", "description": "URN автора (urn:li:person:... или urn:li:organization:...). Если не указан, берется из текущего профиля", "default": ""},
                    },
                    "required": ["text"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["linkedin", "post", "share", "линкедин", "пост", "публикация"],
            ),
            ActionDef(
                id="linkedin_get_profile",
                provider_id="linkedin",
                name="Получить профиль LinkedIn",
                description="Получить информацию о подключенном аккаунте: имя, фамилия, URN пользователя и почта.",
                parameters={
                    "type": "object",
                    "properties": {},
                },
                risk_level=RiskLevel.READ,
                tags=["linkedin", "profile", "профиль", "пользователь"],
            ),
            ActionDef(
                id="linkedin_get_user_posts",
                provider_id="linkedin",
                name="Получить посты пользователя LinkedIn",
                description="Получить список последних опубликованных постов автора в LinkedIn.",
                parameters={
                    "type": "object",
                    "properties": {
                        "count": {"type": "integer", "description": "Количество постов", "default": 10},
                        "author_urn": {"type": "string", "description": "URN автора (опционально)", "default": ""},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["linkedin", "posts", "лента", "посты"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        integ = settings.get("integrations", {}) if isinstance(settings, dict) else {}
        li_cfg = integ.get("linkedin", {}) if isinstance(integ, dict) else {}

        cid = (
            str(li_cfg.get("client_id") or "").strip()
            or (str(settings.get("linkedin_client_id") or "").strip() if settings else "")
            or os.getenv("LINKEDIN_CLIENT_ID", "").strip()
        )
        csec = (
            str(li_cfg.get("client_secret") or "").strip()
            or (str(settings.get("linkedin_client_secret") or "").strip() if settings else "")
            or os.getenv("LINKEDIN_CLIENT_SECRET", "").strip()
        )

        return OAuthClientConfig(
            provider_id="linkedin",
            client_id=cid,
            client_secret=csec,
            authorize_url="https://www.linkedin.com/oauth/v2/authorization",
            token_url="https://www.linkedin.com/oauth/v2/accessToken",
            use_pkce=False,
        )

    def _resolve_token(self, credentials: dict[str, Any], settings: dict[str, Any] | None = None) -> str:
        tok = str(credentials.get("access_token") or credentials.get("api_key") or "").strip()
        if not tok and settings:
            tok = str(settings.get("linkedin_access_token") or "").strip()
        if not tok:
            tok = os.getenv("LINKEDIN_ACCESS_TOKEN", "").strip()
        return tok

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        token = self._resolve_token(credentials)
        if not token:
            return False, "LinkedIn Access Token не указан", {}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(
                f"{LINKEDIN_API_BASE}/userinfo",
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code == 200:
                data = resp.json()
                name = data.get("name") or f"{data.get('given_name', '')} {data.get('family_name', '')}".strip()
                sub = data.get("sub", "")
                return True, f"LinkedIn профиль '{name}' активен", {
                    "name": name,
                    "sub": sub,
                    "email": data.get("email", ""),
                }
            return False, f"Ошибка LinkedIn API ({resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        token = self._resolve_token(credentials)
        if not token:
            raise ValueError("LinkedIn Access Token не настроен")

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-Restli-Protocol-Version": "2.0.0",
        }

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            if action_id == "linkedin_get_profile":
                resp = await client.get(f"{LINKEDIN_API_BASE}/userinfo", headers=headers)
                if resp.status_code == 200:
                    return resp.json()
                raise RuntimeError(f"LinkedIn API Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "linkedin_create_post":
                text = str(args["text"]).strip()
                visibility = str(args.get("visibility") or "PUBLIC").upper()
                author_urn = str(args.get("author_urn") or "").strip()

                if not author_urn:
                    # Resolve from userinfo
                    u_resp = await client.get(f"{LINKEDIN_API_BASE}/userinfo", headers=headers)
                    if u_resp.status_code == 200:
                        sub = u_resp.json().get("sub")
                        author_urn = f"urn:li:person:{sub}" if sub else "urn:li:person:me"
                    else:
                        author_urn = "urn:li:person:me"

                payload = {
                    "author": author_urn,
                    "lifecycleState": "PUBLISHED",
                    "specificContent": {
                        "com.linkedin.ugc.ShareContent": {
                            "shareCommentary": {"text": text},
                            "shareMediaCategory": "NONE",
                        }
                    },
                    "visibility": {
                        "com.linkedin.ugc.MemberNetworkVisibility": visibility,
                    },
                }

                resp = await client.post(f"{LINKEDIN_API_BASE}/ugcPosts", headers=headers, json=payload)
                if resp.status_code in (200, 201):
                    data = resp.json()
                    post_id = data.get("id", "created")
                    return {
                        "ok": True,
                        "id": post_id,
                        "author": author_urn,
                        "status": "опубликовано",
                    }
                raise RuntimeError(f"LinkedIn API Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "linkedin_get_user_posts":
                count = int(args.get("count") or 10)
                author_urn = str(args.get("author_urn") or "").strip()

                params: dict[str, Any] = {"count": count}
                if author_urn:
                    params["authors"] = f"List({author_urn})"

                resp = await client.get(f"{LINKEDIN_API_BASE}/ugcPosts", headers=headers, params=params)
                if resp.status_code == 200:
                    elements = resp.json().get("elements", [])
                    out = []
                    for el in elements:
                        commentary = (
                            el.get("specificContent", {})
                            .get("com.linkedin.ugc.ShareContent", {})
                            .get("shareCommentary", {})
                            .get("text", "")
                        )
                        out.append({
                            "id": el.get("id"),
                            "text": commentary,
                            "created": el.get("created", {}).get("time"),
                        })
                    return {"count": len(out), "posts": out}
                raise RuntimeError(f"LinkedIn API Error ({resp.status_code}): {resp.text[:200]}")

            raise NotImplementedError(f"Action {action_id} not implemented for LinkedIn provider")
