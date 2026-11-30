"""First-party Slack Integration Provider using official Slack Web API."""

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
from app.integrations.policy import sanitize_untrusted_content
from app.integrations.providers.base import BaseProvider

SLACK_API_BASE = "https://slack.com/api"
SLACK_AUTH_URL = "https://slack.com/oauth/v2/authorize"
SLACK_TOKEN_URL = "https://slack.com/api/oauth.v2.access"
SLACK_REVOKE_URL = "https://slack.com/api/auth.revoke"

SLACK_SCOPES = [
    "channels:read",
    "groups:read",
    "channels:history",
    "groups:history",
    "chat:write",
    "users:read",
    "team:read",
]

DEFAULT_SLACK_SCOPES = [
    "channels:read",
    "groups:read",
    "channels:history",
    "groups:history",
    "chat:write",
    "users:read",
]


class SlackProvider(BaseProvider):
    """Native Slack workspace integration provider."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="slack",
            name="Slack",
            description="Чтение каналов, тредов переписок и отправка сообщений в рабочие пространства Slack.",
            category="comms",
            auth_type=AuthType.OAUTH2,
            supported_scopes=SLACK_SCOPES,
            default_scopes=DEFAULT_SLACK_SCOPES,
            icon="MessageSquare",
            docs_url="https://api.slack.com/web",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="slack_list_channels",
                provider_id="slack",
                name="Список каналов Slack",
                description="Получить список публичных и приватных каналов рабочего пространства, доступных боту/пользователю.",
                parameters={
                    "type": "object",
                    "properties": {
                        "types": {"type": "string", "description": "Типы каналов (по умолчанию 'public_channel,private_channel')", "default": "public_channel,private_channel"},
                        "limit": {"type": "integer", "description": "Максимальное число каналов", "default": 25},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["slack", "channels", "read"],
            ),
            ActionDef(
                id="slack_get_channel_history",
                provider_id="slack",
                name="История сообщений канала",
                description="Прочитать последние сообщения в канале Slack.",
                parameters={
                    "type": "object",
                    "properties": {
                        "channel_id": {"type": "string", "description": "ID канала Slack (например: C01234567)"},
                        "limit": {"type": "integer", "description": "Количество сообщений", "default": 20},
                    },
                    "required": ["channel_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["slack", "history", "read"],
            ),
            ActionDef(
                id="slack_get_thread_replies",
                provider_id="slack",
                name="Ответы в треде сообщения",
                description="Прочитать все сообщения ветки обсуждения (треда) по channel_id и thread_ts.",
                parameters={
                    "type": "object",
                    "properties": {
                        "channel_id": {"type": "string", "description": "ID канала"},
                        "thread_ts": {"type": "string", "description": "Timestamp родительского сообщения (например: '1612345678.000200')"},
                    },
                    "required": ["channel_id", "thread_ts"],
                },
                risk_level=RiskLevel.READ,
                tags=["slack", "thread", "read"],
            ),
            ActionDef(
                id="slack_post_message",
                provider_id="slack",
                name="Отправить сообщение в Slack",
                description="Опубликовать сообщение в канале Slack или ответить в тред. Требует обязательного подтверждения руководителя.",
                parameters={
                    "type": "object",
                    "properties": {
                        "channel_id": {"type": "string", "description": "ID канала получателя"},
                        "text": {"type": "string", "description": "Текст сообщения"},
                        "thread_ts": {"type": "string", "description": "Timestamp треда (если отправляется ответ в ветку)"},
                    },
                    "required": ["channel_id", "text"],
                },
                risk_level=RiskLevel.SENSITIVE,
                tags=["slack", "send", "sensitive"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        integ = settings.get("integrations", {}) if isinstance(settings, dict) else {}
        slack_cfg = integ.get("slack", {}) if isinstance(integ, dict) else {}

        client_id = (
            str(slack_cfg.get("client_id") or "").strip()
            or os.getenv("SLACK_CLIENT_ID", "").strip()
        )
        client_secret = (
            str(slack_cfg.get("client_secret") or "").strip()
            or os.getenv("SLACK_CLIENT_SECRET", "").strip()
        )
        return OAuthClientConfig(
            provider_id="slack",
            authorize_url=SLACK_AUTH_URL,
            token_url=SLACK_TOKEN_URL,
            revoke_url=SLACK_REVOKE_URL,
            client_id=client_id,
            client_secret=client_secret,
            use_pkce=False,  # Slack OAuth v2 uses standard Authorization Code with client_secret
        )

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        access_token = credentials.get("access_token", "")
        if not access_token:
            return False, "Access token отсутствует.", {}

        headers = {"Authorization": f"Bearer {access_token}"}
        try:
            async with httpx.AsyncClient(timeout=10.0, transport=self._http_transport) as client:
                res = await client.post(f"{SLACK_API_BASE}/auth.test", headers=headers)
                data = res.json()
                if data.get("ok"):
                    team = data.get("team", "")
                    user = data.get("user", "")
                    meta = {
                        "team": team,
                        "team_id": data.get("team_id"),
                        "user": user,
                        "user_id": data.get("user_id"),
                        "bot_id": data.get("bot_id"),
                    }
                    return True, f"Slack подключен успешно ({team} - @{user})", meta
                err = data.get("error", "Unknown error")
                return False, f"Slack auth.test error: {err}", {}
        except Exception as exc:
            return False, f"Ошибка соединения со Slack: {exc}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        access_token = credentials.get("access_token", "")
        headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json; charset=utf-8"}

        async with httpx.AsyncClient(timeout=15.0, transport=self._http_transport) as client:
            if action_id == "slack_list_channels":
                types_str = str(args.get("types") or "public_channel,private_channel").strip()
                limit = min(max(1, int(args.get("limit") or 25)), 100)
                params = {"types": types_str, "limit": limit, "exclude_archived": "true"}
                res = await client.get(f"{SLACK_API_BASE}/conversations.list", headers=headers, params=params)
                data = self._check_slack_response(res, "slack_list_channels")
                channels = [
                    {
                        "id": c.get("id"),
                        "name": c.get("name"),
                        "is_private": c.get("is_private", False),
                        "num_members": c.get("num_members", 0),
                        "topic": c.get("topic", {}).get("value", ""),
                    }
                    for c in data.get("channels", [])
                ]
                return {"total": len(channels), "channels": channels}

            elif action_id == "slack_get_channel_history":
                cid = str(args.get("channel_id") or "").strip()
                if not cid:
                    raise ValueError("'channel_id' обязателен для чтения сообщений.")
                limit = min(max(1, int(args.get("limit") or 20)), 50)
                params = {"channel": cid, "limit": limit}
                res = await client.get(f"{SLACK_API_BASE}/conversations.history", headers=headers, params=params)
                data = self._check_slack_response(res, "slack_get_channel_history")
                messages = []
                for m in data.get("messages", []):
                    messages.append({
                        "user": m.get("user", "bot"),
                        "ts": m.get("ts"),
                        "text": sanitize_untrusted_content(m.get("text", "")),
                        "thread_ts": m.get("thread_ts"),
                        "reply_count": m.get("reply_count", 0),
                    })
                return {"channel_id": cid, "total": len(messages), "messages": messages}

            elif action_id == "slack_get_thread_replies":
                cid = str(args.get("channel_id") or "").strip()
                tts = str(args.get("thread_ts") or "").strip()
                if not cid or not tts:
                    raise ValueError("'channel_id' и 'thread_ts' обязательны для получения треда.")
                params = {"channel": cid, "ts": tts}
                res = await client.get(f"{SLACK_API_BASE}/conversations.replies", headers=headers, params=params)
                data = self._check_slack_response(res, "slack_get_thread_replies")
                replies = []
                for m in data.get("messages", []):
                    replies.append({
                        "user": m.get("user", "bot"),
                        "ts": m.get("ts"),
                        "text": sanitize_untrusted_content(m.get("text", "")),
                    })
                return {"channel_id": cid, "thread_ts": tts, "total": len(replies), "messages": replies}

            elif action_id == "slack_post_message":
                cid = str(args.get("channel_id") or "").strip()
                text = str(args.get("text") or "").strip()
                if not cid or not text:
                    raise ValueError("'channel_id' и 'text' обязательны для отправки сообщения в Slack.")

                payload: dict[str, Any] = {"channel": cid, "text": text}
                if args.get("thread_ts"):
                    payload["thread_ts"] = str(args["thread_ts"]).strip()

                res = await client.post(f"{SLACK_API_BASE}/chat.postMessage", headers=headers, json=payload)
                data = self._check_slack_response(res, "slack_post_message")
                return {
                    "success": True,
                    "channel": data.get("channel"),
                    "ts": data.get("ts"),
                    "message": "Сообщение успешно отправлено в Slack.",
                }

            else:
                raise ValueError(f"Неизвестное действие Slack: '{action_id}'")

    def _check_slack_response(self, resp: httpx.Response, action_label: str) -> dict[str, Any]:
        if resp.status_code >= 400:
            raise RuntimeError(f"Slack HTTP error in {action_label} ({resp.status_code}): {resp.text[:200]}")
        data = resp.json()
        if not data.get("ok"):
            err = data.get("error", "unknown_error")
            raise RuntimeError(f"Slack API error in {action_label}: '{err}'")
        return data
