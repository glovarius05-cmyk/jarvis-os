"""First-party Signal Integration Provider using Signal REST API (signal-cli bridge)."""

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


class SignalProvider(BaseProvider):
    """Native Signal integration provider for end-to-end encrypted messaging, alerts, and groups."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="signal",
            name="Signal",
            description="Защищенные сквозным шифрованием (E2E) сообщения, документы и групповые чаты через Signal REST API.",
            category="comms",
            auth_type=AuthType.API_KEY,
            supported_scopes=[],
            default_scopes=[],
            icon="Shield",
            docs_url="https://github.com/bbernhard/signal-cli-rest-api",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="signal_send_message",
                provider_id="signal",
                name="Отправить сообщение в Signal",
                description="Отправить защищенное E2E текстовое сообщение получателю по номеру телефона или в группу Signal.",
                parameters={
                    "type": "object",
                    "properties": {
                        "recipient": {"type": "string", "description": "Номер получателя в международном формате (например '+79991234567') или group id"},
                        "message": {"type": "string", "description": "Текст сообщения для отправки"},
                    },
                    "required": ["recipient", "message"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["signal", "message", "send", "сигнал", "сообщение", "безопасность", "e2e"],
            ),
            ActionDef(
                id="signal_send_attachment",
                provider_id="signal",
                name="Отправить файл / вложение в Signal",
                description="Отправить файл, отчет или изображение в чат Signal получателю.",
                parameters={
                    "type": "object",
                    "properties": {
                        "recipient": {"type": "string", "description": "Номер телефона получателя или group id"},
                        "attachment_url": {"type": "string", "description": "URL файла или локальный путь к вложению"},
                        "message": {"type": "string", "description": "Сопроводительный текст к файлу", "default": ""},
                    },
                    "required": ["recipient", "attachment_url"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["signal", "attachment", "файл", "документ", "отправить"],
            ),
            ActionDef(
                id="signal_list_groups",
                provider_id="signal",
                name="Список групп в Signal",
                description="Получить список групповых чатов Signal, доступных подключенному номеру.",
                parameters={
                    "type": "object",
                    "properties": {},
                },
                risk_level=RiskLevel.READ,
                tags=["signal", "groups", "группы", "чаты"],
            ),
            ActionDef(
                id="signal_get_version",
                provider_id="signal",
                name="Проверить статус шлюза Signal",
                description="Проверить состояние сервиса signal-cli, версию и подключенный номер телефона.",
                parameters={
                    "type": "object",
                    "properties": {},
                },
                risk_level=RiskLevel.READ,
                tags=["signal", "version", "статус", "проверка"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return OAuthClientConfig(
            provider_id="signal",
            authorize_url="",
            token_url="",
        )

    def _resolve_connection_params(
        self,
        credentials: dict[str, Any],
        settings: dict[str, Any] | None = None,
    ) -> tuple[str, str, str]:
        """Resolves (base_url, registered_number, api_key)."""
        base_url = (
            credentials.get("base_url")
            or (settings.get("signal_base_url") if settings else None)
            or os.getenv("SIGNAL_BASE_URL", "http://127.0.0.1:8080")
        ).strip().rstrip("/")

        reg_num = str(
            credentials.get("registered_number")
            or credentials.get("phone_number")
            or (settings.get("signal_number") if settings else None)
            or os.getenv("SIGNAL_NUMBER", "")
        ).strip()

        api_key = str(
            credentials.get("access_token")
            or credentials.get("api_key")
            or (settings.get("signal_api_key") if settings else None)
            or os.getenv("SIGNAL_API_KEY", "")
        ).strip()

        return base_url, reg_num, api_key

    def _build_headers(self, api_key: str) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        base_url, reg_num, api_key = self._resolve_connection_params(credentials)
        if not base_url:
            return False, "Signal REST API Base URL не указан", {}

        headers = self._build_headers(api_key)

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(f"{base_url}/v1/about", headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                ver = data.get("version", "signal-cli")
                return True, f"Signal Gateway активен ({ver})", {
                    "version": ver,
                    "registered_number": reg_num or "configured",
                }
            return False, f"Ошибка шлюза Signal ({resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        base_url, reg_num, api_key = self._resolve_connection_params(credentials)
        if not base_url:
            raise ValueError("Signal Base URL не настроен")

        headers = self._build_headers(api_key)

        async with httpx.AsyncClient(transport=self._http_transport, timeout=20.0) as client:
            if action_id == "signal_send_message":
                recipient = str(args["recipient"]).strip()
                message = str(args["message"]).strip()

                payload: dict[str, Any] = {
                    "message": message,
                    "recipients": [recipient],
                }
                if reg_num:
                    payload["number"] = reg_num

                resp = await client.post(f"{base_url}/v2/send", headers=headers, json=payload)
                if resp.status_code in (200, 201):
                    data = resp.json() if resp.text else {}
                    return {
                        "ok": True,
                        "recipient": recipient,
                        "timestamp": data.get("timestamp"),
                        "status": "отправлено",
                    }
                raise RuntimeError(f"Signal API Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "signal_send_attachment":
                recipient = str(args["recipient"]).strip()
                att_url = str(args["attachment_url"]).strip()
                message = str(args.get("message") or "").strip()

                payload = {
                    "message": message,
                    "recipients": [recipient],
                    "attachments": [att_url],
                }
                if reg_num:
                    payload["number"] = reg_num

                resp = await client.post(f"{base_url}/v2/send", headers=headers, json=payload)
                if resp.status_code in (200, 201):
                    return {
                        "ok": True,
                        "recipient": recipient,
                        "attachment": att_url,
                        "status": "отправлено",
                    }
                raise RuntimeError(f"Signal API Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "signal_list_groups":
                target_num = reg_num or "all"
                resp = await client.get(f"{base_url}/v1/groups/{target_num}", headers=headers)
                if resp.status_code == 200:
                    groups = resp.json()
                    out = []
                    for g in groups if isinstance(groups, list) else []:
                        out.append({
                            "id": g.get("id"),
                            "name": g.get("name"),
                            "members": len(g.get("members", [])),
                        })
                    return {"count": len(out), "groups": out}
                raise RuntimeError(f"Signal API Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "signal_get_version":
                resp = await client.get(f"{base_url}/v1/about", headers=headers)
                if resp.status_code == 200:
                    return resp.json()
                raise RuntimeError(f"Signal API Error ({resp.status_code}): {resp.text[:200]}")

            raise NotImplementedError(f"Action {action_id} not implemented for Signal provider")
