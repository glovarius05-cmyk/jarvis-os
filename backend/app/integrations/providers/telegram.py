"""First-party Telegram Integration Provider using Telegram Bot API."""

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

TELEGRAM_API_BASE = "https://api.telegram.org"


class TelegramProvider(BaseProvider):
    """Native Telegram integration provider for messaging, alerts and channel dispatch."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="telegram",
            name="Telegram",
            description="Отправка уведомлений, файлов, форматированных сообщений в чаты и каналы Telegram.",
            category="comms",
            auth_type=AuthType.API_KEY,
            supported_scopes=[],
            default_scopes=[],
            icon="Send",
            docs_url="https://core.telegram.org/bots/api",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="telegram_send_message",
                provider_id="telegram",
                name="Отправить сообщение в Telegram",
                description="Отправить текстовое сообщение в указанный чат или канал (по chat_id или @channel).",
                parameters={
                    "type": "object",
                    "properties": {
                        "chat_id": {"type": "string", "description": "Идентификатор чата (числовой chat_id или @username канала)"},
                        "text": {"type": "string", "description": "Текст сообщения для отправки"},
                        "parse_mode": {"type": "string", "description": "Форматирование текста: 'Markdown', 'HTML' или пусто", "default": "Markdown"},
                    },
                    "required": ["chat_id", "text"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["telegram", "message", "send", "телеграм", "сообщение", "отправить"],
            ),
            ActionDef(
                id="telegram_send_document",
                provider_id="telegram",
                name="Отправить документ / файл в Telegram",
                description="Отправить файл, отчет или ссылку на документ в чат или канал Telegram.",
                parameters={
                    "type": "object",
                    "properties": {
                        "chat_id": {"type": "string", "description": "ID чата или @username канала"},
                        "document_url": {"type": "string", "description": "Прямой URL файла или документа для отправки"},
                        "caption": {"type": "string", "description": "Подпись к файлу", "default": ""},
                    },
                    "required": ["chat_id", "document_url"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["telegram", "document", "file", "файл", "документ"],
            ),
            ActionDef(
                id="telegram_send_photo",
                provider_id="telegram",
                name="Отправить фото в Telegram",
                description="Отправить фото или изображение по URL в чат или канал Telegram с подписью.",
                parameters={
                    "type": "object",
                    "properties": {
                        "chat_id": {"type": "string", "description": "ID чата или @username канала"},
                        "photo_url": {"type": "string", "description": "Прямой URL изображения"},
                        "caption": {"type": "string", "description": "Подпись к фотографии", "default": ""},
                    },
                    "required": ["chat_id", "photo_url"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["telegram", "photo", "картинка", "фото", "изображение"],
            ),
            ActionDef(
                id="telegram_get_chat",
                provider_id="telegram",
                name="Информация о чате / канале Telegram",
                description="Получить информацию о чате, участниках, названии или типе канала по chat_id.",
                parameters={
                    "type": "object",
                    "properties": {
                        "chat_id": {"type": "string", "description": "ID чата или @username канала"},
                    },
                    "required": ["chat_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["telegram", "chat", "info", "инфо", "канал"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return OAuthClientConfig(
            provider_id="telegram",
            authorize_url="",
            token_url="",
        )

    def _resolve_token(self, credentials: dict[str, Any], settings: dict[str, Any] | None = None) -> str:
        tok = str(credentials.get("access_token") or credentials.get("api_key") or "").strip()
        if not tok and settings:
            tok = str(settings.get("telegram_bot_token") or "").strip()
        if not tok:
            tok = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        return tok

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        token = self._resolve_token(credentials)
        if not token:
            return False, "Telegram Bot Token не указан", {}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(f"{TELEGRAM_API_BASE}/bot{token}/getMe")
            if resp.status_code == 200:
                data = resp.json()
                if data.get("ok"):
                    res = data.get("result", {})
                    username = res.get("username", "")
                    name = res.get("first_name", "")
                    return True, f"Telegram бот @{username} активен", {"bot_username": username, "first_name": name}
            return False, f"Ошибка Telegram Bot API: {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        token = self._resolve_token(credentials)
        if not token:
            raise ValueError("Telegram Bot Token не настроен")

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            if action_id == "telegram_send_message":
                chat_id = str(args.get("chat_id", "")).strip()
                text = str(args.get("text", "")).strip()
                parse_mode = str(args.get("parse_mode", "Markdown")).strip()

                if not chat_id or not text:
                    raise ValueError("Параметры 'chat_id' и 'text' обязательны")

                payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
                if parse_mode:
                    payload["parse_mode"] = parse_mode

                resp = await client.post(f"{TELEGRAM_API_BASE}/bot{token}/sendMessage", json=payload)
                data = resp.json()
                if not data.get("ok"):
                    # Retry without parse_mode if formatting error occurs
                    if parse_mode and "can't parse entities" in str(data.get("description", "")).lower():
                        payload.pop("parse_mode", None)
                        retry_resp = await client.post(f"{TELEGRAM_API_BASE}/bot{token}/sendMessage", json=payload)
                        data = retry_resp.json()

                if not data.get("ok"):
                    raise RuntimeError(f"Не удалось отправить сообщение в Telegram: {data.get('description')}")

                msg = data.get("result", {})
                return {
                    "success": True,
                    "message_id": msg.get("message_id"),
                    "chat_id": chat_id,
                    "text": text,
                }

            if action_id == "telegram_send_document":
                chat_id = str(args.get("chat_id", "")).strip()
                doc_url = str(args.get("document_url", "")).strip()
                caption = str(args.get("caption", "")).strip()

                if not chat_id or not doc_url:
                    raise ValueError("Параметры 'chat_id' и 'document_url' обязательны")

                payload = {"chat_id": chat_id, "document": doc_url}
                if caption:
                    payload["caption"] = caption

                resp = await client.post(f"{TELEGRAM_API_BASE}/bot{token}/sendDocument", json=payload)
                data = resp.json()
                if not data.get("ok"):
                    raise RuntimeError(f"Не удалось отправить документ в Telegram: {data.get('description')}")
                return {"success": True, "chat_id": chat_id, "document_url": doc_url}

            if action_id == "telegram_send_photo":
                chat_id = str(args.get("chat_id", "")).strip()
                photo_url = str(args.get("photo_url", "")).strip()
                caption = str(args.get("caption", "")).strip()

                if not chat_id or not photo_url:
                    raise ValueError("Параметры 'chat_id' и 'photo_url' обязательны")

                payload = {"chat_id": chat_id, "photo": photo_url}
                if caption:
                    payload["caption"] = caption

                resp = await client.post(f"{TELEGRAM_API_BASE}/bot{token}/sendPhoto", json=payload)
                data = resp.json()
                if not data.get("ok"):
                    raise RuntimeError(f"Не удалось отправить фото в Telegram: {data.get('description')}")
                return {"success": True, "chat_id": chat_id, "photo_url": photo_url}

            if action_id == "telegram_get_chat":
                chat_id = str(args.get("chat_id", "")).strip()
                if not chat_id:
                    raise ValueError("Параметр 'chat_id' обязателен")
                resp = await client.post(f"{TELEGRAM_API_BASE}/bot{token}/getChat", json={"chat_id": chat_id})
                data = resp.json()
                if not data.get("ok"):
                    raise RuntimeError(f"Чат {chat_id} не найден: {data.get('description')}")
                res = data.get("result", {})
                return {
                    "chat_id": res.get("id"),
                    "type": res.get("type"),
                    "title": res.get("title") or res.get("username") or res.get("first_name"),
                    "description": res.get("description", ""),
                }

            raise ValueError(f"Неизвестное действие Telegram: {action_id}")
