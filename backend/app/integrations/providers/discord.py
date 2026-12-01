"""First-party Discord Integration Provider using official Discord REST API v10."""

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

DISCORD_AUTH_URL = "https://discord.com/api/oauth2/authorize"
DISCORD_TOKEN_URL = "https://discord.com/api/oauth2/token"
DISCORD_API_BASE = "https://discord.com/api/v10"

DISCORD_SCOPES = [
    "identify",
    "guilds",
    "messages.read",
]


class DiscordProvider(BaseProvider):
    """Native Discord integration provider for server notifications and community monitoring."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="discord",
            name="Discord",
            description="Публикация сообщений в каналы Discord, чтение истории и мониторинг серверов.",
            category="comms",
            auth_type=AuthType.OAUTH2,
            supported_scopes=DISCORD_SCOPES,
            default_scopes=DISCORD_SCOPES,
            icon="MessageSquare",
            docs_url="https://discord.com/developers/docs/reference",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="discord_send_message",
                provider_id="discord",
                name="Отправить сообщение в Discord",
                description="Отправить текстовое сообщение в указанный канал Discord по channel_id.",
                parameters={
                    "type": "object",
                    "properties": {
                        "channel_id": {"type": "string", "description": "Идентификатор канала Discord (числовой ID)"},
                        "content": {"type": "string", "description": "Текст сообщения для отправки"},
                    },
                    "required": ["channel_id", "content"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["discord", "message", "send", "дискорд", "канал"],
            ),
            ActionDef(
                id="discord_get_channel_messages",
                provider_id="discord",
                name="Получить сообщения из канала Discord",
                description="Прочитать последние сообщения из текстового канала Discord.",
                parameters={
                    "type": "object",
                    "properties": {
                        "channel_id": {"type": "string", "description": "ID текстового канала Discord"},
                        "limit": {"type": "integer", "description": "Количество сообщений для загрузки", "default": 25},
                    },
                    "required": ["channel_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["discord", "messages", "read", "история"],
            ),
            ActionDef(
                id="discord_list_channels",
                provider_id="discord",
                name="Список каналов сервера Discord",
                description="Получить список каналов сервера (гильдии) Discord по guild_id.",
                parameters={
                    "type": "object",
                    "properties": {
                        "guild_id": {"type": "string", "description": "ID сервера (guild_id) в Discord"},
                    },
                    "required": ["guild_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["discord", "guild", "channels", "каналы"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        integ = settings.get("integrations", {}) if isinstance(settings, dict) else {}
        disc_cfg = integ.get("discord", {}) if isinstance(integ, dict) else {}

        client_id = str(disc_cfg.get("client_id") or "").strip() or os.getenv("DISCORD_CLIENT_ID", "").strip()
        client_secret = str(disc_cfg.get("client_secret") or "").strip() or os.getenv("DISCORD_CLIENT_SECRET", "").strip()

        return OAuthClientConfig(
            provider_id="discord",
            authorize_url=DISCORD_AUTH_URL,
            token_url=DISCORD_TOKEN_URL,
            client_id=client_id,
            client_secret=client_secret,
            use_pkce=True,
        )

    def _get_auth_header(self, credentials: dict[str, Any]) -> dict[str, str]:
        token = str(credentials.get("access_token") or credentials.get("api_key") or "").strip()
        if not token:
            token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
        if token.startswith("Bot ") or token.startswith("Bearer "):
            return {"Authorization": token}
        # OAuth2 tokens have token_type == "Bearer" (even if they contain dots)
        if str(credentials.get("token_type") or "").lower() == "bearer":
            return {"Authorization": f"Bearer {token}"}
        # If looks like a bot token (contains 2 dots and is longer than 50 chars), prefix with Bot
        if token.count(".") == 2 and len(token) > 50:
            return {"Authorization": f"Bot {token}"}
        return {"Authorization": f"Bearer {token}"}

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        headers = self._get_auth_header(credentials)
        if "Authorization" not in headers or not headers["Authorization"].strip():
            return False, "Discord токен отсутствует", {}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(f"{DISCORD_API_BASE}/users/@me", headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                username = data.get("username", "")
                disc_id = data.get("id", "")
                return True, f"Discord подключен (@{username})", {"username": username, "discord_id": disc_id}
            return False, f"Ошибка Discord API (HTTP {resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        headers = self._get_auth_header(credentials)
        headers["Content-Type"] = "application/json"

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            if action_id == "discord_send_message":
                cid = str(args.get("channel_id", "")).strip()
                content = str(args.get("content", "")).strip()
                if not cid or not content:
                    raise ValueError("Параметры 'channel_id' и 'content' обязательны")

                resp = await client.post(
                    f"{DISCORD_API_BASE}/channels/{cid}/messages",
                    headers=headers,
                    json={"content": content},
                )
                if resp.status_code not in (200, 201):
                    raise RuntimeError(f"Не удалось отправить сообщение в Discord: {resp.text}")
                data = resp.json()
                return {
                    "success": True,
                    "message_id": data.get("id"),
                    "channel_id": cid,
                    "content": content,
                }

            if action_id == "discord_get_channel_messages":
                cid = str(args.get("channel_id", "")).strip()
                limit = int(args.get("limit", 25))
                if not cid:
                    raise ValueError("Параметр 'channel_id' обязателен")

                resp = await client.get(
                    f"{DISCORD_API_BASE}/channels/{cid}/messages",
                    headers=headers,
                    params={"limit": limit},
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Не удалось прочитать сообщения канала {cid}: {resp.text}")
                data = resp.json()
                messages = []
                for m in data:
                    author = m.get("author", {})
                    messages.append({
                        "id": m.get("id"),
                        "author": author.get("username", "Unknown"),
                        "content": m.get("content", ""),
                        "timestamp": m.get("timestamp"),
                    })
                return {"channel_id": cid, "messages": messages, "count": len(messages)}

            if action_id == "discord_list_channels":
                gid = str(args.get("guild_id", "")).strip()
                if not gid:
                    raise ValueError("Параметр 'guild_id' обязателен")

                resp = await client.get(f"{DISCORD_API_BASE}/guilds/{gid}/channels", headers=headers)
                if resp.status_code != 200:
                    raise RuntimeError(f"Не удалось получить список каналов сервера {gid}: {resp.text}")
                data = resp.json()
                channels = [
                    {
                        "id": c.get("id"),
                        "name": c.get("name"),
                        "type": c.get("type"),
                        "position": c.get("position"),
                    }
                    for c in data
                ]
                return {"guild_id": gid, "channels": channels, "count": len(channels)}

            raise ValueError(f"Неизвестное действие Discord: {action_id}")
