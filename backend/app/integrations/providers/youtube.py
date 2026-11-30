"""First-party YouTube Integration Provider using official YouTube Data API v3."""

from __future__ import annotations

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
from app.integrations.providers.google_base import build_google_oauth_config, parse_google_api_error

YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/userinfo.email",
]


class YouTubeProvider(BaseProvider):
    """Native YouTube integration provider for channel stats, search and video listings."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="youtube",
            name="YouTube",
            description="Поиск видео, аналитика каналов, просмотр опубликованных роликов и статистики.",
            category="social",
            auth_type=AuthType.OAUTH2,
            supported_scopes=YOUTUBE_SCOPES,
            default_scopes=YOUTUBE_SCOPES,
            icon="Video",
            docs_url="https://developers.google.com/youtube/v3",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="youtube_search_videos",
                provider_id="youtube",
                name="Поиск видео на YouTube",
                description="Поиск видеороликов на YouTube по ключевым словам или теме.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Поисковый запрос на YouTube"},
                        "max_results": {"type": "integer", "description": "Количество результатов", "default": 10},
                    },
                    "required": ["query"],
                },
                risk_level=RiskLevel.READ,
                tags=["youtube", "video", "search", "видео", "поиск"],
            ),
            ActionDef(
                id="youtube_get_channel_info",
                provider_id="youtube",
                name="Информация и статистика канала YouTube",
                description="Получить число подписчиков, просмотров, количество видео и описание канала.",
                parameters={
                    "type": "object",
                    "properties": {
                        "for_current_user": {"type": "boolean", "description": "True для анализа своего канала", "default": True},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["youtube", "channel", "stats", "канал", "статистика"],
            ),
            ActionDef(
                id="youtube_list_my_videos",
                provider_id="youtube",
                name="Список опубликованных видео на канале",
                description="Получить список последних опубликованных видеороликов на подключенном YouTube канале.",
                parameters={
                    "type": "object",
                    "properties": {
                        "max_results": {"type": "integer", "description": "Количество видео", "default": 15},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["youtube", "videos", "list", "мои видео"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return build_google_oauth_config("youtube", settings)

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
            resp = await client.get(f"{YOUTUBE_API_BASE}/channels", headers=headers, params={"part": "snippet", "mine": "true"})
            if resp.status_code == 200:
                data = resp.json()
                items = data.get("items", [])
                title = items[0].get("snippet", {}).get("title") if items else account.account_identifier
                return True, f"YouTube подключен ({title})", {"channel_title": title}
            err_msg = parse_google_api_error(resp, "YouTube Data")
            return False, err_msg, {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        access_token = credentials.get("access_token", "")
        headers = {"Authorization": f"Bearer {access_token}"}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            if action_id == "youtube_search_videos":
                q = str(args.get("query", "")).strip()
                if not q:
                    raise ValueError("Параметр 'query' обязателен")
                max_res = int(args.get("max_results", 10))

                resp = await client.get(
                    f"{YOUTUBE_API_BASE}/search",
                    headers=headers,
                    params={"part": "snippet", "q": q, "type": "video", "maxResults": max_res},
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Ошибка поиска YouTube: {resp.text}")
                data = resp.json()
                videos = []
                for item in data.get("items", []):
                    vid_id = item.get("id", {}).get("videoId")
                    snippet = item.get("snippet", {})
                    videos.append({
                        "video_id": vid_id,
                        "title": snippet.get("title"),
                        "description": snippet.get("description"),
                        "channel_title": snippet.get("channelTitle"),
                        "published_at": snippet.get("publishedAt"),
                        "url": f"https://www.youtube.com/watch?v={vid_id}",
                    })
                return {"query": q, "videos": videos, "count": len(videos)}

            if action_id == "youtube_get_channel_info":
                resp = await client.get(
                    f"{YOUTUBE_API_BASE}/channels",
                    headers=headers,
                    params={"part": "snippet,statistics", "mine": "true"},
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Не удалось получить информацию о канале: {resp.text}")
                data = resp.json()
                items = data.get("items", [])
                if not items:
                    return {"message": "У текущего пользователя нет активного YouTube канала"}
                ch = items[0]
                snippet = ch.get("snippet", {})
                stats = ch.get("statistics", {})
                return {
                    "id": ch.get("id"),
                    "title": snippet.get("title"),
                    "description": snippet.get("description"),
                    "subscriber_count": stats.get("subscriberCount"),
                    "view_count": stats.get("viewCount"),
                    "video_count": stats.get("videoCount"),
                }

            if action_id == "youtube_list_my_videos":
                max_res = int(args.get("max_results", 15))
                resp = await client.get(
                    f"{YOUTUBE_API_BASE}/search",
                    headers=headers,
                    params={"part": "snippet", "forMine": "true", "type": "video", "maxResults": max_res},
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Не удалось получить видео канала: {resp.text}")
                data = resp.json()
                videos = []
                for item in data.get("items", []):
                    vid_id = item.get("id", {}).get("videoId")
                    snippet = item.get("snippet", {})
                    videos.append({
                        "video_id": vid_id,
                        "title": snippet.get("title"),
                        "published_at": snippet.get("publishedAt"),
                        "url": f"https://www.youtube.com/watch?v={vid_id}",
                    })
                return {"videos": videos, "count": len(videos)}

            raise ValueError(f"Неизвестное действие YouTube: {action_id}")
