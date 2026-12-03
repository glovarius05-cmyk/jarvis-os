"""First-party Zoom Integration Provider using official Zoom REST API v2."""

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

ZOOM_AUTH_URL = "https://zoom.us/oauth/authorize"
ZOOM_TOKEN_URL = "https://zoom.us/oauth/token"
ZOOM_REVOKE_URL = "https://zoom.us/oauth/revoke"
ZOOM_API_BASE = "https://api.zoom.us/v2"

ZOOM_SCOPES = [
    "meeting:write",
    "meeting:read",
    "user:read",
]


class ZoomProvider(BaseProvider):
    """Native Zoom integration provider for meetings management."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="zoom",
            name="Zoom",
            description="Создание конференций, персональные ссылки, просмотр расписания и удаление встреч.",
            category="comms",
            auth_type=AuthType.OAUTH2,
            supported_scopes=ZOOM_SCOPES,
            default_scopes=ZOOM_SCOPES,
            icon="Video",
            docs_url="https://developers.zoom.us/docs/api/",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="zoom_create_meeting",
                provider_id="zoom",
                name="Создать конференцию Zoom",
                description="Создать новую видеоконференцию в Zoom с получением постоянной ссылки и пароля.",
                parameters={
                    "type": "object",
                    "properties": {
                        "topic": {"type": "string", "description": "Тема / название конференции", "default": "Конференция Zoom"},
                        "start_time": {"type": "string", "description": "Время начала в формате ISO 8601 (например: 2026-11-30T15:00:00Z)"},
                        "duration": {"type": "integer", "description": "Продолжительность встречи в минутах", "default": 45},
                        "timezone": {"type": "string", "description": "Часовой пояс встречи (например 'Europe/Moscow' или 'UTC')", "default": "UTC"},
                        "agenda": {"type": "string", "description": "Повестка или краткое описание встречи"},
                        "password": {"type": "string", "description": "Опциональный пароль для входа (если не указан, Zoom сгенерирует автоматически)"},
                    },
                    "required": ["topic"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["zoom", "meeting", "create", "video", "конференция", "зум", "создать"],
            ),
            ActionDef(
                id="zoom_list_meetings",
                provider_id="zoom",
                name="Список конференций Zoom",
                description="Получить список предстоящих и запланированных встреч Zoom.",
                parameters={
                    "type": "object",
                    "properties": {
                        "type": {"type": "string", "description": "Тип встреч: 'upcoming' (предстоящие) или 'scheduled' (запланированные)", "default": "upcoming"},
                        "page_size": {"type": "integer", "description": "Максимальное число возвращаемых встреч", "default": 30},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["zoom", "meeting", "list", "расписание", "встречи"],
            ),
            ActionDef(
                id="zoom_get_meeting",
                provider_id="zoom",
                name="Детали конференции Zoom",
                description="Получить подробную информацию о встрече Zoom по ее идентификатору meeting_id.",
                parameters={
                    "type": "object",
                    "properties": {
                        "meeting_id": {"type": "string", "description": "Идентификатор (Meeting ID) конференции Zoom"},
                    },
                    "required": ["meeting_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["zoom", "meeting", "info", "детали"],
            ),
            ActionDef(
                id="zoom_delete_meeting",
                provider_id="zoom",
                name="Удалить конференцию Zoom",
                description="Удалить запланированную встречу из Zoom.",
                parameters={
                    "type": "object",
                    "properties": {
                        "meeting_id": {"type": "string", "description": "Идентификатор (Meeting ID) конференции Zoom"},
                    },
                    "required": ["meeting_id"],
                },
                risk_level=RiskLevel.SENSITIVE,
                tags=["zoom", "meeting", "delete", "cancel", "удалить", "отменить"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        integ = settings.get("integrations", {}) if isinstance(settings, dict) else {}
        zoom_cfg = integ.get("zoom", {}) if isinstance(integ, dict) else {}

        client_id = str(zoom_cfg.get("client_id") or "").strip() or os.getenv("ZOOM_CLIENT_ID", "").strip()
        client_secret = str(zoom_cfg.get("client_secret") or "").strip() or os.getenv("ZOOM_CLIENT_SECRET", "").strip()

        return OAuthClientConfig(
            provider_id="zoom",
            authorize_url=ZOOM_AUTH_URL,
            token_url=ZOOM_TOKEN_URL,
            revoke_url=ZOOM_REVOKE_URL,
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
            resp = await client.get(f"{ZOOM_API_BASE}/users/me", headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                email = data.get("email") or account.account_identifier
                name = f"{data.get('first_name', '')} {data.get('last_name', '')}".strip()
                return True, f"Zoom подключен ({email})", {"email": email, "display_name": name, "account_id": data.get("id")}
            return False, f"Ошибка Zoom API (HTTP {resp.status_code}): {resp.text[:200]}", {}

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
            if action_id == "zoom_create_meeting":
                payload: dict[str, Any] = {
                    "topic": args.get("topic", "Конференция Zoom"),
                    "type": 2,  # Scheduled meeting
                    "duration": int(args.get("duration", 45)),
                    "timezone": args.get("timezone", "UTC"),
                }
                if args.get("start_time"):
                    payload["start_time"] = args["start_time"]
                if args.get("agenda"):
                    payload["agenda"] = args["agenda"]
                if args.get("password"):
                    payload["password"] = args["password"]

                resp = await client.post(f"{ZOOM_API_BASE}/users/me/meetings", headers=headers, json=payload)
                if resp.status_code not in (200, 201):
                    raise RuntimeError(f"Не удалось создать встречу Zoom: {resp.text}")

                data = resp.json()
                return {
                    "id": str(data.get("id")),
                    "topic": data.get("topic"),
                    "join_url": data.get("join_url"),
                    "start_url": data.get("start_url"),
                    "password": data.get("password", ""),
                    "start_time": data.get("start_time"),
                    "duration": data.get("duration"),
                    "timezone": data.get("timezone"),
                }

            if action_id == "zoom_list_meetings":
                m_type = args.get("type", "upcoming")
                page_size = int(args.get("page_size", 30))
                resp = await client.get(
                    f"{ZOOM_API_BASE}/users/me/meetings",
                    headers=headers,
                    params={"type": m_type, "page_size": page_size},
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Не удалось получить список встреч Zoom: {resp.text}")

                data = resp.json()
                raw_meetings = data.get("meetings", [])
                meetings = []
                for m in raw_meetings:
                    meetings.append({
                        "id": str(m.get("id")),
                        "topic": m.get("topic"),
                        "start_time": m.get("start_time"),
                        "duration": m.get("duration"),
                        "join_url": m.get("join_url"),
                        "timezone": m.get("timezone"),
                    })
                return {"meetings": meetings, "total": len(meetings)}

            if action_id == "zoom_get_meeting":
                mid = str(args.get("meeting_id", "")).strip().replace(" ", "")
                if not mid:
                    raise ValueError("Параметр 'meeting_id' обязателен")
                resp = await client.get(f"{ZOOM_API_BASE}/meetings/{mid}", headers=headers)
                if resp.status_code != 200:
                    raise RuntimeError(f"Встреча Zoom {mid} не найдена: {resp.text}")
                data = resp.json()
                return {
                    "id": str(data.get("id")),
                    "topic": data.get("topic"),
                    "join_url": data.get("join_url"),
                    "start_time": data.get("start_time"),
                    "duration": data.get("duration"),
                    "agenda": data.get("agenda", ""),
                    "password": data.get("password", ""),
                }

            if action_id == "zoom_delete_meeting":
                mid = str(args.get("meeting_id", "")).strip().replace(" ", "")
                if not mid:
                    raise ValueError("Параметр 'meeting_id' обязателен")
                resp = await client.delete(f"{ZOOM_API_BASE}/meetings/{mid}", headers=headers)
                if resp.status_code not in (200, 204):
                    if "does not contain scopes" in resp.text or "meeting:delete" in resp.text:
                        raise RuntimeError(
                            "Недостаточно прав (OAuth scopes) у Zoom-приложения для удаления встречи. "
                            "В Zoom App Marketplace откройте своё приложение → Scopes → добавьте право "
                            "'meeting:delete:meeting' (Delete a meeting), сохраните и переподключите Zoom "
                            f"в MCP Hub. Ответ Zoom: {resp.text}"
                        )
                    raise RuntimeError(f"Не удалось удалить встречу Zoom {mid}: {resp.text}")
                return {"success": True, "deleted_meeting_id": mid, "message": f"Конференция Zoom {mid} удалена"}

            raise ValueError(f"Неизвестное действие Zoom: {action_id}")
