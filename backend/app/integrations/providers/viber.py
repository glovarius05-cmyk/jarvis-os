"""First-party Viber Integration Provider using official Viber REST Bot API."""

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

VIBER_API_BASE = "https://chatapi.viber.com/pa"


class ViberProvider(BaseProvider):
    """Native Viber integration provider for bots, alerts, customer notifications, and media delivery."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="viber",
            name="Viber",
            description="Отправка текстовых сообщений, картинок и файлов пользователям через официальный Viber Bot API.",
            category="comms",
            auth_type=AuthType.API_KEY,
            supported_scopes=[],
            default_scopes=[],
            icon="PhoneCall",
            docs_url="https://developers.viber.com/docs/api/rest-bot-api",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="viber_send_message",
                provider_id="viber",
                name="Отправить сообщение в Viber",
                description="Отправить прямое текстовое сообщение пользователю Viber по его receiver ID.",
                parameters={
                    "type": "object",
                    "properties": {
                        "receiver": {"type": "string", "description": "Уникальный ID пользователя Viber (receiver ID)"},
                        "text": {"type": "string", "description": "Текст сообщения для отправки"},
                        "sender_name": {"type": "string", "description": "Отображаемое имя отправителя (бота)", "default": "Jarvis"},
                    },
                    "required": ["receiver", "text"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["viber", "message", "send", "вайбер", "сообщение", "отправить"],
            ),
            ActionDef(
                id="viber_send_picture",
                provider_id="viber",
                name="Отправить изображение в Viber",
                description="Отправить фото или изображение пользователю Viber с описанием.",
                parameters={
                    "type": "object",
                    "properties": {
                        "receiver": {"type": "string", "description": "ID пользователя Viber"},
                        "media_url": {"type": "string", "description": "Прямой URL изображения (JPEG или PNG)"},
                        "text": {"type": "string", "description": "Подпись или описание к картинке", "default": ""},
                        "thumbnail_url": {"type": "string", "description": "URL миниатюры (опционально)", "default": ""},
                        "sender_name": {"type": "string", "description": "Имя отправителя", "default": "Jarvis"},
                    },
                    "required": ["receiver", "media_url"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["viber", "picture", "photo", "картинка", "фото", "вайбер"],
            ),
            ActionDef(
                id="viber_send_file",
                provider_id="viber",
                name="Отправить файл в Viber",
                description="Отправить документ, отчет или файл любого типа пользователю в Viber.",
                parameters={
                    "type": "object",
                    "properties": {
                        "receiver": {"type": "string", "description": "ID пользователя Viber"},
                        "media_url": {"type": "string", "description": "Прямой URL файла"},
                        "file_name": {"type": "string", "description": "Имя файла с расширением (например 'отчет.pdf')"},
                        "size": {"type": "integer", "description": "Размер файла в байтах", "default": 1024},
                        "sender_name": {"type": "string", "description": "Имя отправителя", "default": "Jarvis"},
                    },
                    "required": ["receiver", "media_url", "file_name"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["viber", "file", "файл", "документ", "отправить"],
            ),
            ActionDef(
                id="viber_get_account_info",
                provider_id="viber",
                name="Получить информацию об аккаунте Viber",
                description="Получить данные о боте/аккаунте Viber: имя, статус, количество подписчиков и категорию.",
                parameters={
                    "type": "object",
                    "properties": {},
                },
                risk_level=RiskLevel.READ,
                tags=["viber", "account", "info", "инфо", "бот"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return OAuthClientConfig(
            provider_id="viber",
            authorize_url="",
            token_url="",
        )

    def _resolve_token(self, credentials: dict[str, Any], settings: dict[str, Any] | None = None) -> str:
        tok = str(credentials.get("access_token") or credentials.get("api_key") or "").strip()
        if not tok and settings:
            tok = str(settings.get("viber_auth_token") or "").strip()
        if not tok:
            tok = os.getenv("VIBER_AUTH_TOKEN", "").strip()
        return tok

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        token = self._resolve_token(credentials)
        if not token:
            return False, "Viber Auth Token не указан", {}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.post(
                f"{VIBER_API_BASE}/get_account_info",
                headers={"X-Viber-Auth-Token": token, "Content-Type": "application/json"},
                json={},
            )
            if resp.status_code == 200:
                data = resp.json()
                if data.get("status") == 0:
                    name = data.get("name", "Viber Bot")
                    subs = data.get("subscribers_count", 0)
                    return True, f"Viber бот '{name}' активен ({subs} подписчиков)", {
                        "name": name,
                        "id": data.get("id", ""),
                        "subscribers_count": subs,
                    }
                return False, f"Ошибка Viber API: {data.get('status_message', resp.text[:150])}", {}
            return False, f"Ошибка соединения с Viber ({resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        token = self._resolve_token(credentials)
        if not token:
            raise ValueError("Viber Auth Token не настроен")

        headers = {
            "X-Viber-Auth-Token": token,
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            if action_id == "viber_send_message":
                receiver = str(args["receiver"]).strip()
                text = str(args["text"]).strip()
                sender = str(args.get("sender_name") or "Jarvis").strip()

                payload = {
                    "receiver": receiver,
                    "min_api_version": 1,
                    "sender": {"name": sender},
                    "type": "text",
                    "text": text,
                }
                resp = await client.post(f"{VIBER_API_BASE}/send_message", headers=headers, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    if data.get("status") == 0:
                        return {
                            "ok": True,
                            "message_token": data.get("message_token"),
                            "receiver": receiver,
                            "status": "отправлено",
                        }
                    raise RuntimeError(f"Viber API Error: {data.get('status_message', 'Unknown error')}")
                raise RuntimeError(f"Viber HTTP Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "viber_send_picture":
                receiver = str(args["receiver"]).strip()
                media = str(args["media_url"]).strip()
                text = str(args.get("text") or "").strip()
                thumb = str(args.get("thumbnail_url") or media).strip()
                sender = str(args.get("sender_name") or "Jarvis").strip()

                payload = {
                    "receiver": receiver,
                    "min_api_version": 1,
                    "sender": {"name": sender},
                    "type": "picture",
                    "text": text,
                    "media": media,
                    "thumbnail": thumb,
                }
                resp = await client.post(f"{VIBER_API_BASE}/send_message", headers=headers, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    if data.get("status") == 0:
                        return {
                            "ok": True,
                            "message_token": data.get("message_token"),
                            "receiver": receiver,
                        }
                    raise RuntimeError(f"Viber API Error: {data.get('status_message')}")
                raise RuntimeError(f"Viber HTTP Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "viber_send_file":
                receiver = str(args["receiver"]).strip()
                media = str(args["media_url"]).strip()
                filename = str(args["file_name"]).strip()
                size = int(args.get("size") or 1024)
                sender = str(args.get("sender_name") or "Jarvis").strip()

                payload = {
                    "receiver": receiver,
                    "min_api_version": 1,
                    "sender": {"name": sender},
                    "type": "file",
                    "media": media,
                    "size": size,
                    "file_name": filename,
                }
                resp = await client.post(f"{VIBER_API_BASE}/send_message", headers=headers, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    if data.get("status") == 0:
                        return {
                            "ok": True,
                            "message_token": data.get("message_token"),
                            "receiver": receiver,
                            "file_name": filename,
                        }
                    raise RuntimeError(f"Viber API Error: {data.get('status_message')}")
                raise RuntimeError(f"Viber HTTP Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "viber_get_account_info":
                resp = await client.post(f"{VIBER_API_BASE}/get_account_info", headers=headers, json={})
                if resp.status_code == 200:
                    data = resp.json()
                    if data.get("status") == 0:
                        return {
                            "id": data.get("id"),
                            "name": data.get("name"),
                            "category": data.get("category"),
                            "subscribers_count": data.get("subscribers_count", 0),
                            "country": data.get("country"),
                        }
                    raise RuntimeError(f"Viber API Error: {data.get('status_message')}")
                raise RuntimeError(f"Viber HTTP Error ({resp.status_code}): {resp.text[:200]}")

            raise NotImplementedError(f"Action {action_id} not implemented for Viber provider")
