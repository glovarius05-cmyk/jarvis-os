"""First-party Reddit Integration Provider using official Reddit OAuth API."""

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

REDDIT_OAUTH_API = "https://oauth.reddit.com"
REDDIT_USER_AGENT = "JarvisOS:1.0 (by /u/jarvis_assistant)"


class RedditProvider(BaseProvider):
    """Native Reddit integration provider for posting discussions, reading subreddits and searching trends."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="reddit",
            name="Reddit",
            description="Публикация постов, чтение сабреддитов, поиск трендов и обсуждений через Reddit API.",
            category="social",
            auth_type=AuthType.OAUTH2,
            supported_scopes=["identity", "read", "submit"],
            default_scopes=["identity", "read", "submit"],
            icon="Share2",
            docs_url="https://www.reddit.com/dev/api",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="reddit_submit_post",
                provider_id="reddit",
                name="Опубликовать пост на Reddit",
                description="Создать новую текстовую публикацию или пост со ссылкой в выбранном сабреддите.",
                parameters={
                    "type": "object",
                    "properties": {
                        "subreddit": {"type": "string", "description": "Название сабреддита без 'r/' (например 'technology' или 'programming')"},
                        "title": {"type": "string", "description": "Заголовок публикации"},
                        "kind": {"type": "string", "description": "Тип поста: 'self' (текстовый) или 'link' (ссылка)", "enum": ["self", "link"], "default": "self"},
                        "text": {"type": "string", "description": "Текст поста (для типа 'self')", "default": ""},
                        "url": {"type": "string", "description": "Ссылка (для типа 'link')", "default": ""},
                    },
                    "required": ["subreddit", "title"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["reddit", "submit", "реддит", "пост", "сабреддит", "публикация"],
            ),
            ActionDef(
                id="reddit_get_subreddit_posts",
                provider_id="reddit",
                name="Получить посты из сабреддита",
                description="Получить список популярных, новых или топовых постов из указанного сабреддита.",
                parameters={
                    "type": "object",
                    "properties": {
                        "subreddit": {"type": "string", "description": "Название сабреддита без 'r/'"},
                        "listing": {"type": "string", "description": "Категория: 'hot', 'new', 'top'", "enum": ["hot", "new", "top"], "default": "hot"},
                        "limit": {"type": "integer", "description": "Максимальное число постов", "default": 15},
                    },
                    "required": ["subreddit"],
                },
                risk_level=RiskLevel.READ,
                tags=["reddit", "subreddit", "hot", "посты", "лента", "тренды"],
            ),
            ActionDef(
                id="reddit_search",
                provider_id="reddit",
                name="Поиск по Reddit",
                description="Поиск обсуждений, постов и тем по ключевым словам по всему Reddit или в сабреддите.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Поисковый запрос"},
                        "subreddit": {"type": "string", "description": "Ограничить поиск конкретным сабреддитом (опционально)", "default": ""},
                        "limit": {"type": "integer", "description": "Максимальное число результатов", "default": 10},
                    },
                    "required": ["query"],
                },
                risk_level=RiskLevel.READ,
                tags=["reddit", "search", "поиск", "обсуждения", "темы"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        cid = (
            str(settings.get("reddit_client_id") or "")
            if settings
            else ""
        ) or os.getenv("REDDIT_CLIENT_ID", "")

        csec = (
            str(settings.get("reddit_client_secret") or "")
            if settings
            else ""
        ) or os.getenv("REDDIT_CLIENT_SECRET", "")

        return OAuthClientConfig(
            provider_id="reddit",
            client_id=cid,
            client_secret=csec,
            authorize_url="https://www.reddit.com/api/v1/authorize",
            token_url="https://www.reddit.com/api/v1/access_token",
            scopes=["identity", "read", "submit"],
            extra_params={"duration": "permanent"},
        )

    def _resolve_token(self, credentials: dict[str, Any], settings: dict[str, Any] | None = None) -> str:
        tok = str(credentials.get("access_token") or credentials.get("api_key") or "").strip()
        if not tok and settings:
            tok = str(settings.get("reddit_access_token") or "").strip()
        if not tok:
            tok = os.getenv("REDDIT_ACCESS_TOKEN", "").strip()
        return tok

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        token = self._resolve_token(credentials)
        if not token:
            return False, "Reddit Access Token не указан", {}

        headers = {
            "Authorization": f"Bearer {token}",
            "User-Agent": REDDIT_USER_AGENT,
        }

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(f"{REDDIT_OAUTH_API}/api/v1/me", headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                username = data.get("name", "Reddit User")
                return True, f"Reddit аккаунт u/{username} активен", {
                    "username": username,
                    "id": data.get("id"),
                    "link_karma": data.get("link_karma", 0),
                }
            return False, f"Ошибка Reddit API ({resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        token = self._resolve_token(credentials)
        if not token:
            raise ValueError("Reddit Access Token не настроен")

        headers = {
            "Authorization": f"Bearer {token}",
            "User-Agent": REDDIT_USER_AGENT,
        }

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            if action_id == "reddit_submit_post":
                sr = str(args["subreddit"]).strip().lstrip("r/").lstrip("/")
                title = str(args["title"]).strip()
                kind = str(args.get("kind") or "self").strip()

                form_data = {
                    "sr": sr,
                    "title": title,
                    "kind": kind,
                    "api_type": "json",
                }
                if kind == "self":
                    form_data["text"] = str(args.get("text") or "").strip()
                elif kind == "link":
                    form_data["url"] = str(args.get("url") or "").strip()

                resp = await client.post(f"{REDDIT_OAUTH_API}/api/submit", headers=headers, data=form_data)
                if resp.status_code == 200:
                    res_json = resp.json()
                    errors = res_json.get("json", {}).get("errors", [])
                    if errors:
                        raise RuntimeError(f"Reddit Submit Error: {errors}")
                    data = res_json.get("json", {}).get("data", {})
                    return {
                        "ok": True,
                        "url": data.get("url"),
                        "id": data.get("id"),
                        "subreddit": sr,
                        "status": "опубликовано",
                    }
                raise RuntimeError(f"Reddit API Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "reddit_get_subreddit_posts":
                sr = str(args["subreddit"]).strip().lstrip("r/").lstrip("/")
                listing = str(args.get("listing") or "hot").strip()
                limit = int(args.get("limit") or 15)

                resp = await client.get(
                    f"{REDDIT_OAUTH_API}/r/{sr}/{listing}?limit={limit}",
                    headers=headers,
                )
                if resp.status_code == 200:
                    children = resp.json().get("data", {}).get("children", [])
                    out = []
                    for c in children:
                        d = c.get("data", {})
                        out.append({
                            "id": d.get("id"),
                            "title": d.get("title"),
                            "author": d.get("author"),
                            "score": d.get("score"),
                            "num_comments": d.get("num_comments"),
                            "url": f"https://reddit.com{d.get('permalink')}" if d.get("permalink") else d.get("url"),
                        })
                    return {"count": len(out), "subreddit": sr, "posts": out}
                raise RuntimeError(f"Reddit API Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "reddit_search":
                q = str(args["query"]).strip()
                sr = str(args.get("subreddit") or "").strip().lstrip("r/").lstrip("/")
                limit = int(args.get("limit") or 10)

                target_url = f"{REDDIT_OAUTH_API}/r/{sr}/search" if sr else f"{REDDIT_OAUTH_API}/search"
                params = {"q": q, "limit": limit, "sort": "relevance"}
                if sr:
                    params["restrict_sr"] = "1"

                resp = await client.get(target_url, headers=headers, params=params)
                if resp.status_code == 200:
                    children = resp.json().get("data", {}).get("children", [])
                    out = []
                    for c in children:
                        d = c.get("data", {})
                        out.append({
                            "id": d.get("id"),
                            "title": d.get("title"),
                            "subreddit": d.get("subreddit"),
                            "author": d.get("author"),
                            "score": d.get("score"),
                            "url": f"https://reddit.com{d.get('permalink')}" if d.get("permalink") else d.get("url"),
                        })
                    return {"count": len(out), "query": q, "results": out}
                raise RuntimeError(f"Reddit API Error ({resp.status_code}): {resp.text[:200]}")

            raise NotImplementedError(f"Action {action_id} not implemented for Reddit provider")
