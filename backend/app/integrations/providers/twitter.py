"""First-party Twitter / X Integration Provider using Twitter API v2."""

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

TWITTER_AUTH_URL = "https://twitter.com/i/oauth2/authorize"
TWITTER_TOKEN_URL = "https://api.twitter.com/2/oauth2/token"
TWITTER_REVOKE_URL = "https://api.twitter.com/2/oauth2/revoke"
TWITTER_API_BASE = "https://api.twitter.com/2"

TWITTER_SCOPES = [
    "tweet.read",
    "tweet.write",
    "users.read",
    "offline.access",
]


class TwitterProvider(BaseProvider):
    """Native Twitter / X integration provider for posting tweets and searching public discourse."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="twitter",
            name="Twitter / X",
            description="Публикация твитов, поиск обсуждений и чтение публикаций в социальной сети X.",
            category="social",
            auth_type=AuthType.OAUTH2,
            supported_scopes=TWITTER_SCOPES,
            default_scopes=TWITTER_SCOPES,
            icon="Share2",
            docs_url="https://developer.twitter.com/en/docs/twitter-api",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="twitter_post_tweet",
                provider_id="twitter",
                name="Опубликовать твит в X",
                description="Опубликовать текстовый пост (твит до 280 символов) в аккаунте Twitter / X.",
                parameters={
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "Текст твита (до 280 символов)"},
                        "reply_to_tweet_id": {"type": "string", "description": "ID твита для ответа (опционально)"},
                    },
                    "required": ["text"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["twitter", "x", "tweet", "post", "твиттер", "твит", "опубликовать"],
            ),
            ActionDef(
                id="twitter_get_user_tweets",
                provider_id="twitter",
                name="Получить последние твиты аккаунта",
                description="Получить список последних опубликованных твитов текущего или указанного пользователя.",
                parameters={
                    "type": "object",
                    "properties": {
                        "user_id": {"type": "string", "description": "ID пользователя (по умолчанию 'me')", "default": "me"},
                        "max_results": {"type": "integer", "description": "Количество твитов (от 5 до 100)", "default": 10},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["twitter", "x", "read", "лента"],
            ),
            ActionDef(
                id="twitter_search_tweets",
                provider_id="twitter",
                name="Поиск твитов по запросу",
                description="Поиск недавних публичных твитов по ключевым словам или хэштегам.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Поисковый запрос (например: 'AI agent lang:ru')"},
                        "max_results": {"type": "integer", "description": "Количество результатов", "default": 10},
                    },
                    "required": ["query"],
                },
                risk_level=RiskLevel.READ,
                tags=["twitter", "x", "search", "поиск"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        integ = settings.get("integrations", {}) if isinstance(settings, dict) else {}
        tw_cfg = integ.get("twitter", {}) if isinstance(integ, dict) else {}

        client_id = str(tw_cfg.get("client_id") or "").strip() or os.getenv("TWITTER_CLIENT_ID", "").strip()
        client_secret = str(tw_cfg.get("client_secret") or "").strip() or os.getenv("TWITTER_CLIENT_SECRET", "").strip()

        return OAuthClientConfig(
            provider_id="twitter",
            authorize_url=TWITTER_AUTH_URL,
            token_url=TWITTER_TOKEN_URL,
            revoke_url=TWITTER_REVOKE_URL,
            client_id=client_id,
            client_secret=client_secret,
            use_pkce=True,
        )

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        access_token = credentials.get("access_token", "")
        if not access_token:
            return False, "Access token missing", {}

        headers = {"Authorization": f"Bearer {access_token}"}
        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(f"{TWITTER_API_BASE}/users/me", headers=headers)
            if resp.status_code == 200:
                data = resp.json().get("data", {})
                username = data.get("username", "")
                name = data.get("name", "")
                uid = data.get("id", "")
                return True, f"Twitter/X подключен (@{username})", {"username": username, "name": name, "user_id": uid}
            return False, f"Ошибка Twitter API (HTTP {resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        access_token = credentials.get("access_token", "")
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            if action_id == "twitter_post_tweet":
                text = str(args.get("text", "")).strip()
                if not text:
                    raise ValueError("Параметр 'text' обязателен для публикации твита")

                payload: dict[str, Any] = {"text": text}
                reply_id = str(args.get("reply_to_tweet_id", "")).strip()
                if reply_id:
                    payload["reply"] = {"in_reply_to_tweet_id": reply_id}

                resp = await client.post(f"{TWITTER_API_BASE}/tweets", headers=headers, json=payload)
                if resp.status_code not in (200, 201):
                    raise RuntimeError(f"Не удалось опубликовать твит: {resp.text}")
                data = resp.json().get("data", {})
                return {
                    "success": True,
                    "tweet_id": data.get("id"),
                    "text": data.get("text"),
                    "url": f"https://x.com/i/status/{data.get('id')}",
                }

            if action_id == "twitter_get_user_tweets":
                uid = str(args.get("user_id", "me")).strip()
                if uid == "me":
                    me_resp = await client.get(f"{TWITTER_API_BASE}/users/me", headers=headers)
                    if me_resp.status_code == 200:
                        uid = me_resp.json().get("data", {}).get("id", "me")

                max_res = min(max(int(args.get("max_results", 10)), 5), 100)
                resp = await client.get(f"{TWITTER_API_BASE}/users/{uid}/tweets", headers=headers, params={"max_results": max_res})
                if resp.status_code != 200:
                    raise RuntimeError(f"Не удалось получить твиты пользователя {uid}: {resp.text}")
                data = resp.json()
                tweets = data.get("data", [])
                return {"user_id": uid, "tweets": tweets, "count": len(tweets)}

            if action_id == "twitter_search_tweets":
                q = str(args.get("query", "")).strip()
                if not q:
                    raise ValueError("Параметр 'query' обязателен")
                max_res = min(max(int(args.get("max_results", 10)), 10), 100)
                resp = await client.get(f"{TWITTER_API_BASE}/tweets/search/recent", headers=headers, params={"query": q, "max_results": max_res})
                if resp.status_code != 200:
                    raise RuntimeError(f"Ошибка поиска твитов: {resp.text}")
                data = resp.json()
                tweets = data.get("data", [])
                return {"query": q, "tweets": tweets, "count": len(tweets)}

            raise ValueError(f"Неизвестное действие Twitter: {action_id}")
