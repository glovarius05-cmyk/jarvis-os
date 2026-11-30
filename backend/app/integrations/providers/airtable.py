"""First-party Airtable Integration Provider using Airtable Web API v0."""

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

AIRTABLE_API_BASE = "https://api.airtable.com/v0"


class AirtableProvider(BaseProvider):
    """Native Airtable integration provider for relational databases, tables and records."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="airtable",
            name="Airtable",
            description="Работа с реляционными базами данных, таблицами, записями и строками в Airtable.",
            category="productivity",
            auth_type=AuthType.API_KEY,
            supported_scopes=[],
            default_scopes=[],
            icon="Database",
            docs_url="https://airtable.com/developers/web/api/introduction",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="airtable_list_records",
                provider_id="airtable",
                name="Получить записи из таблицы Airtable",
                description="Получить строки/записи из указанной таблицы базы Airtable с фильтрацией по формуле.",
                parameters={
                    "type": "object",
                    "properties": {
                        "base_id": {"type": "string", "description": "Идентификатор базы Airtable (appXXXXXXXXXXXXXX)"},
                        "table_name": {"type": "string", "description": "Название или ID таблицы (например 'Clients' или 'Tasks')"},
                        "max_records": {"type": "integer", "description": "Максимальное число возвращаемых записей", "default": 20},
                        "filter_by_formula": {"type": "string", "description": "Формула фильтрации Airtable (опционально)", "default": ""},
                    },
                    "required": ["base_id", "table_name"],
                },
                risk_level=RiskLevel.READ,
                tags=["airtable", "records", "таблица", "записи", "база", "строки"],
            ),
            ActionDef(
                id="airtable_get_record",
                provider_id="airtable",
                name="Получить одну запись Airtable",
                description="Получить запись по её точному record_id (recXXXXXXXXXXXXXX) из таблицы.",
                parameters={
                    "type": "object",
                    "properties": {
                        "base_id": {"type": "string", "description": "ID базы Airtable"},
                        "table_name": {"type": "string", "description": "Название или ID таблицы"},
                        "record_id": {"type": "string", "description": "ID записи (rec...)"},
                    },
                    "required": ["base_id", "table_name", "record_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["airtable", "record", "запись", "получить", "строка"],
            ),
            ActionDef(
                id="airtable_create_record",
                provider_id="airtable",
                name="Создать запись в Airtable",
                description="Добавить новую строку/запись в таблицу Airtable с указанными полями.",
                parameters={
                    "type": "object",
                    "properties": {
                        "base_id": {"type": "string", "description": "ID базы Airtable"},
                        "table_name": {"type": "string", "description": "Название или ID таблицы"},
                        "fields": {"type": "object", "description": "Словарь полей и их значений для новой записи"},
                    },
                    "required": ["base_id", "table_name", "fields"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["airtable", "create_record", "создать запись", "добавить строку"],
            ),
            ActionDef(
                id="airtable_update_record",
                provider_id="airtable",
                name="Обновить запись в Airtable",
                description="Обновить поля существующей записи по record_id в таблице Airtable.",
                parameters={
                    "type": "object",
                    "properties": {
                        "base_id": {"type": "string", "description": "ID базы Airtable"},
                        "table_name": {"type": "string", "description": "Название или ID таблицы"},
                        "record_id": {"type": "string", "description": "ID записи для обновления (rec...)"},
                        "fields": {"type": "object", "description": "Обновляемые поля и их новые значения"},
                    },
                    "required": ["base_id", "table_name", "record_id", "fields"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["airtable", "update_record", "обновить запись", "изменить строку"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return OAuthClientConfig(
            provider_id="airtable",
            authorize_url="https://airtable.com/oauth2/v1/authorize",
            token_url="https://airtable.com/oauth2/v1/token",
        )

    def _resolve_token(self, credentials: dict[str, Any], settings: dict[str, Any] | None = None) -> str:
        tok = str(credentials.get("access_token") or credentials.get("api_key") or "").strip()
        if not tok and settings:
            tok = str(settings.get("airtable_api_key") or "").strip()
        if not tok:
            tok = os.getenv("AIRTABLE_API_KEY", "").strip()
        return tok

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        token = self._resolve_token(credentials)
        if not token:
            return False, "Airtable токен или ключ доступа не указан", {}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(
                f"{AIRTABLE_API_BASE}/meta/whoami",
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code == 200:
                data = resp.json()
                user_id = data.get("id", "")
                return True, f"Подключение к Airtable успешно (ID: {user_id})", {"user_id": user_id}
            # Fallback for tokens with restricted scopes
            if resp.status_code in (401, 403):
                return False, f"Ошибка авторизации Airtable ({resp.status_code})", {}
            return True, "Подключение к Airtable активно", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        token = self._resolve_token(credentials)
        if not token:
            raise ValueError("Airtable токен не настроен")

        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            base_id = str(args.get("base_id", "")).strip()
            table_name = str(args.get("table_name", "")).strip()

            if action_id == "airtable_list_records":
                params: dict[str, Any] = {"maxRecords": int(args.get("max_records") or 20)}
                if args.get("filter_by_formula"):
                    params["filterByFormula"] = args["filter_by_formula"]

                resp = await client.get(f"{AIRTABLE_API_BASE}/{base_id}/{table_name}", headers=headers, params=params)
                if resp.status_code >= 400:
                    raise RuntimeError(f"Airtable API Error ({resp.status_code}): {resp.text[:200]}")

                records = resp.json().get("records", [])
                out = []
                for r in records:
                    out.append({
                        "id": r.get("id"),
                        "createdTime": r.get("createdTime"),
                        "fields": r.get("fields", {}),
                    })
                return {"count": len(out), "records": out}

            if action_id == "airtable_get_record":
                record_id = str(args["record_id"]).strip()
                resp = await client.get(f"{AIRTABLE_API_BASE}/{base_id}/{table_name}/{record_id}", headers=headers)
                if resp.status_code >= 400:
                    raise RuntimeError(f"Airtable API Error ({resp.status_code}): {resp.text[:200]}")

                r = resp.json()
                return {
                    "id": r.get("id"),
                    "createdTime": r.get("createdTime"),
                    "fields": r.get("fields", {}),
                }

            if action_id == "airtable_create_record":
                fields = args.get("fields", {})
                payload = {"records": [{"fields": fields}]}
                resp = await client.post(f"{AIRTABLE_API_BASE}/{base_id}/{table_name}", headers=headers, json=payload)
                if resp.status_code in (200, 201):
                    recs = resp.json().get("records", [])
                    new_rec = recs[0] if recs else {}
                    return {
                        "ok": True,
                        "id": new_rec.get("id"),
                        "fields": new_rec.get("fields", {}),
                    }
                raise RuntimeError(f"Airtable API Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "airtable_update_record":
                record_id = str(args["record_id"]).strip()
                fields = args.get("fields", {})
                payload = {"fields": fields}
                resp = await client.patch(
                    f"{AIRTABLE_API_BASE}/{base_id}/{table_name}/{record_id}",
                    headers=headers,
                    json=payload,
                )
                if resp.status_code == 200:
                    r = resp.json()
                    return {
                        "ok": True,
                        "id": r.get("id"),
                        "fields": r.get("fields", {}),
                    }
                raise RuntimeError(f"Airtable API Error ({resp.status_code}): {resp.text[:200]}")

            raise NotImplementedError(f"Action {action_id} not implemented for Airtable provider")
