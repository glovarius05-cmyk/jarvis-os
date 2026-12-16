"""First-party Google Sheets Integration Provider using official Google Sheets API v4."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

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

SHEETS_API_BASE = "https://sheets.googleapis.com/v4/spreadsheets"

SHEETS_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/userinfo.email",
]


class GoogleSheetsProvider(BaseProvider):
    """Native Google Sheets integration provider."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="google_sheets",
            name="Google Sheets",
            description="Создание таблиц, чтение данных, выгрузка ячеек, добавление строк и обновление электронных таблиц Google.",
            category="storage",
            auth_type=AuthType.OAUTH2,
            supported_scopes=SHEETS_SCOPES,
            default_scopes=SHEETS_SCOPES,
            icon="Table",
            docs_url="https://developers.google.com/sheets/api",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="sheets_create_spreadsheet",
                provider_id="google_sheets",
                name="Создать новую Google Таблицу",
                description="Создать отдельный файл Google Sheets с названием и необязательной строкой заголовков. ID существующей таблицы не нужен.",
                parameters={
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "minLength": 1, "maxLength": 255},
                        "sheet_title": {"type": "string", "minLength": 1, "maxLength": 100},
                        "headers": {"type": "array", "maxItems": 100, "items": {"type": "string", "maxLength": 256}},
                    },
                    "required": ["title"],
                    "additionalProperties": False,
                },
                risk_level=RiskLevel.WRITE,
                tags=["sheets", "create", "spreadsheet", "создать", "новая таблица", "заголовки"],
            ),
            ActionDef(
                id="sheets_get_spreadsheet",
                provider_id="google_sheets",
                name="Информация о таблице Google Sheets",
                description="Получить структуру, список листов и свойства таблицы по spreadsheet_id.",
                parameters={
                    "type": "object",
                    "properties": {
                        "spreadsheet_id": {"type": "string", "description": "Идентификатор таблицы из URL (docs.google.com/spreadsheets/d/{ID})"},
                    },
                    "required": ["spreadsheet_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["sheets", "table", "info", "таблица", "структура"],
            ),
            ActionDef(
                id="sheets_get_values",
                provider_id="google_sheets",
                name="Прочитать значения из диапазона",
                description="Получить строки и ячейки из указанного диапазона таблицы (например 'Лист1!A1:D20').",
                parameters={
                    "type": "object",
                    "properties": {
                        "spreadsheet_id": {"type": "string", "description": "Идентификатор таблицы"},
                        "range": {"type": "string", "description": "Диапазон ячеек (например 'Лист1!A1:E10' или 'A1:C5')", "default": "A1:Z50"},
                    },
                    "required": ["spreadsheet_id", "range"],
                },
                risk_level=RiskLevel.READ,
                tags=["sheets", "read", "values", "прочитать", "ячейки", "данные"],
            ),
            ActionDef(
                id="sheets_append_values",
                provider_id="google_sheets",
                name="Добавить строки в таблицу",
                description="Добавить одну или несколько новых строк данных в конец таблицы или диапазона.",
                parameters={
                    "type": "object",
                    "properties": {
                        "spreadsheet_id": {"type": "string", "description": "Идентификатор таблицы"},
                        "range": {"type": "string", "description": "Диапазон или имя листа для добавления (например 'Лист1!A:D')", "default": "A:Z"},
                        "value_input_option": {"type": "string", "enum": ["USER_ENTERED", "RAW"], "default": "USER_ENTERED"},
                        "values": {
                            "type": "array",
                            "description": "Список строк для добавления, где каждая строка - это массив значений ячеек",
                            "items": {"type": "array", "items": {}},
                        },
                    },
                    "required": ["spreadsheet_id", "values"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["sheets", "append", "write", "добавить", "строки", "записать"],
            ),
            ActionDef(
                id="sheets_update_values",
                provider_id="google_sheets",
                name="Обновить диапазон ячеек",
                description="Перезаписать значения ячеек в точно указанном диапазоне таблицы.",
                parameters={
                    "type": "object",
                    "properties": {
                        "spreadsheet_id": {"type": "string", "description": "Идентификатор таблицы"},
                        "range": {"type": "string", "description": "Точный диапазон ячеек (например 'Лист1!B2:C4')"},
                        "values": {
                            "type": "array",
                            "description": "Новая матрица значений для ячеек",
                            "items": {"type": "array", "items": {}},
                        },
                    },
                    "required": ["spreadsheet_id", "range", "values"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["sheets", "update", "write", "обновить", "ячейки"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return build_google_oauth_config("google_sheets", settings)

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
            resp = await client.get("https://www.googleapis.com/oauth2/v3/userinfo", headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                email = data.get("email") or account.account_identifier
                return True, f"Google Sheets подключен ({email})", {"email": email}
            err_msg = parse_google_api_error(resp, "Google Sheets")
            return False, err_msg, {}

    async def _create(self, client: httpx.AsyncClient, args: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        title = args.get("title")
        tab = args.get("sheet_title", "Sheet1")
        columns = args.get("headers", [])
        if not isinstance(title, str) or not title.strip() or len(title) > 255:
            raise ValueError("Укажите название таблицы длиной до 255 символов.")
        if not isinstance(tab, str) or not tab.strip() or len(tab) > 100:
            raise ValueError("Укажите название листа длиной до 100 символов.")
        if not isinstance(columns, list) or len(columns) > 100 or any(
            not isinstance(c, str) or not c.strip() or len(c) > 256 for c in columns
        ):
            raise ValueError("Заголовки: не более 100 непустых строк до 256 символов.")
        title, tab = title.strip(), tab.strip()
        body = {"properties": {"title": title}, "sheets": [{"properties": {
            "title": tab, "gridProperties": {"rowCount": 1000, "columnCount": max(26, len(columns))}
        }}]}
        uncertain = "Не удалось подтвердить создание файла. Проверьте Google Диск перед повтором."
        try:
            response = await client.post(SHEETS_API_BASE, headers=headers, json=body)
        except httpx.TransportError as exc:
            raise ConnectionError(uncertain) from exc
        if response.status_code >= 500 or response.status_code == 408:
            raise ConnectionError(uncertain)
        if not response.is_success:
            raise RuntimeError(parse_google_api_error(response, "Google Sheets"))
        try:
            data = response.json()
        except ValueError as exc:
            raise ConnectionError(uncertain) from exc
        sid = data.get("spreadsheetId") if isinstance(data, dict) else None
        if not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", sid):
            raise ConnectionError(uncertain)
        url = f"https://docs.google.com/spreadsheets/d/{sid}/edit"
        result = {"spreadsheet_id": sid, "title": title, "url": url, "sheet_title": tab, "headers_written": 0}
        if columns:
            # Use a new file's ID and RAW input. Never replay the create if this update fails.
            target = quote("'" + tab.replace("'", "''") + "'!A1", safe="")
            try:
                update = await client.put(
                    f"{SHEETS_API_BASE}/{sid}/values/{target}", headers=headers,
                    params={"valueInputOption": "RAW"}, json={"values": [columns]},
                )
                if not update.is_success or update.json().get("updatedCells") != len(columns):
                    raise ValueError("Header update not confirmed")
            except (httpx.HTTPError, ValueError, AttributeError):
                result.update(status="partial", headers_written=None, warning=(
                    "Файл создан. Запись заголовков не подтверждена. Проверьте первую строку по ссылке; не создавайте файл повторно."
                ))
            else:
                result["headers_written"] = len(columns)
        return result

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

        async with httpx.AsyncClient(transport=self._http_transport, timeout=20.0) as client:
            if action_id == "sheets_create_spreadsheet":
                if not access_token:
                    raise ValueError("Для создания таблицы подключите Google Sheets.")
                return await self._create(client, args, headers)
            sid = str(args.get("spreadsheet_id", "")).strip()
            if not sid:
                raise ValueError("Параметр 'spreadsheet_id' обязателен")

            if action_id == "sheets_get_spreadsheet":
                resp = await client.get(f"{SHEETS_API_BASE}/{sid}", headers=headers)
                if resp.status_code != 200:
                    raise RuntimeError(f"Не удалось получить информацию о таблице {sid}: {resp.text}")
                data = resp.json()
                sheets = [
                    {
                        "sheet_id": s.get("properties", {}).get("sheetId"),
                        "title": s.get("properties", {}).get("title"),
                        "row_count": s.get("properties", {}).get("gridProperties", {}).get("rowCount"),
                        "column_count": s.get("properties", {}).get("gridProperties", {}).get("columnCount"),
                    }
                    for s in data.get("sheets", [])
                ]
                return {
                    "spreadsheet_id": sid,
                    "title": data.get("properties", {}).get("title"),
                    "sheets": sheets,
                }

            if action_id == "sheets_get_values":
                range_str = str(args.get("range", "A1:Z50")).strip()
                encoded_range = quote(range_str, safe="!:'")
                resp = await client.get(f"{SHEETS_API_BASE}/{sid}/values/{encoded_range}", headers=headers)
                if resp.status_code != 200:
                    raise RuntimeError(f"Не удалось прочитать диапазон Google Sheets (HTTP {resp.status_code}).")
                data = resp.json()
                return {
                    "spreadsheet_id": sid,
                    "range": data.get("range"),
                    "major_dimension": data.get("majorDimension", "ROWS"),
                    "values": data.get("values", []),
                }

            if action_id == "sheets_append_values":
                range_str = str(args.get("range", "A:Z")).strip()
                values = args.get("values", [])
                if not isinstance(values, list):
                    raise ValueError("Параметр 'values' должен быть списком строк (list of lists)")

                option = args.get("value_input_option", "USER_ENTERED")
                if option not in ("USER_ENTERED", "RAW"):
                    raise ValueError("Некорректный режим записи Google Sheets.")
                encoded_range = quote(range_str, safe="!:'")
                resp = await client.post(
                    f"{SHEETS_API_BASE}/{sid}/values/{encoded_range}:append",
                    headers=headers,
                    params={"valueInputOption": option},
                    json={"values": values},
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Не удалось добавить строки в таблицу (HTTP {resp.status_code}).")
                data = resp.json()
                updates = data.get("updates", {})
                for envelope in (data, updates):
                    if "spreadsheetId" in envelope and envelope["spreadsheetId"] != sid:
                        raise ConnectionError("Не удалось подтвердить книгу Google Sheets.")
                return {
                    "spreadsheet_id": sid,
                    "updated_range": updates.get("updatedRange"),
                    "updated_rows": updates.get("updatedRows"),
                    "updated_cells": updates.get("updatedCells"),
                }

            if action_id == "sheets_update_values":
                range_str = str(args.get("range", "")).strip()
                if not range_str:
                    raise ValueError("Параметр 'range' обязателен для update_values")
                values = args.get("values", [])
                if not isinstance(values, list):
                    raise ValueError("Параметр 'values' должен быть списком строк")

                resp = await client.put(
                    f"{SHEETS_API_BASE}/{sid}/values/{range_str}",
                    headers=headers,
                    params={"valueInputOption": "USER_ENTERED"},
                    json={"values": values},
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Не удалось обновить диапазон {range_str}: {resp.text}")
                data = resp.json()
                return {
                    "spreadsheet_id": sid,
                    "updated_range": data.get("updatedRange"),
                    "updated_rows": data.get("updatedRows"),
                    "updated_cells": data.get("updatedCells"),
                }

            raise ValueError(f"Неизвестное действие Google Sheets: {action_id}")
