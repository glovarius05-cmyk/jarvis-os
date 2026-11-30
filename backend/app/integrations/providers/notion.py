"""First-party Notion Integration Provider using official Notion REST API."""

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

NOTION_AUTH_URL = "https://api.notion.com/v1/oauth/authorize"
NOTION_TOKEN_URL = "https://api.notion.com/v1/oauth/token"
NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"


class NotionProvider(BaseProvider):
    """Native Notion integration provider for workspace search, notes and databases."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="notion",
            name="Notion",
            description="Поиск по страницам, базам данных, чтение заметок и создание записей в Notion.",
            category="dev",
            auth_type=AuthType.OAUTH2,
            supported_scopes=[],
            default_scopes=[],
            icon="Layers",
            docs_url="https://developers.notion.com",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="notion_search",
                provider_id="notion",
                name="Поиск в Notion",
                description="Полнотекстовый поиск по всем доступным страницам и базам данных Notion.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Поисковый запрос (текст или заголовок страницы)", "default": ""},
                        "filter_type": {"type": "string", "description": "Фильтр объекта: 'page' или 'database'", "enum": ["page", "database"]},
                        "page_size": {"type": "integer", "description": "Максимальное число результатов", "default": 20},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["notion", "search", "поиск", "страницы", "базы"],
            ),
            ActionDef(
                id="notion_get_page",
                provider_id="notion",
                name="Получить страницу Notion",
                description="Получить свойства и метаданные страницы Notion по ее page_id.",
                parameters={
                    "type": "object",
                    "properties": {
                        "page_id": {"type": "string", "description": "ID страницы Notion"},
                    },
                    "required": ["page_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["notion", "page", "read", "страница"],
            ),
            ActionDef(
                id="notion_query_database",
                provider_id="notion",
                name="Запрос к базе данных Notion",
                description="Получить строки и записи из базы данных Notion по database_id.",
                parameters={
                    "type": "object",
                    "properties": {
                        "database_id": {"type": "string", "description": "ID базы данных Notion"},
                        "page_size": {"type": "integer", "description": "Количество возвращаемых записей", "default": 30},
                    },
                    "required": ["database_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["notion", "database", "query", "база"],
            ),
            ActionDef(
                id="notion_create_page",
                provider_id="notion",
                name="Создать страницу в Notion",
                description="Создать новую страницу внутри базы данных или родительской страницы в Notion.",
                parameters={
                    "type": "object",
                    "properties": {
                        "parent_id": {"type": "string", "description": "ID родительской страницы или базы данных"},
                        "is_database_parent": {"type": "boolean", "description": "True если родитель - база данных, False если страница", "default": False},
                        "title": {"type": "string", "description": "Заголовок создаваемой страницы"},
                        "content": {"type": "string", "description": "Текстовое наполнение первого абзаца страницы", "default": ""},
                    },
                    "required": ["parent_id", "title"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["notion", "create", "page", "создать", "заметка"],
            ),
            ActionDef(
                id="notion_append_block_children",
                provider_id="notion",
                name="Добавить блоки в страницу Notion",
                description="Добавить текстовый параграф или заголовок в конец существующей страницы или блока Notion.",
                parameters={
                    "type": "object",
                    "properties": {
                        "block_id": {"type": "string", "description": "ID страницы или родительского блока"},
                        "text": {"type": "string", "description": "Текст параграфа для добавления"},
                    },
                    "required": ["block_id", "text"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["notion", "append", "write", "добавить", "текст"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        integ = settings.get("integrations", {}) if isinstance(settings, dict) else {}
        notion_cfg = integ.get("notion", {}) if isinstance(integ, dict) else {}

        client_id = str(notion_cfg.get("client_id") or "").strip() or os.getenv("NOTION_CLIENT_ID", "").strip()
        client_secret = str(notion_cfg.get("client_secret") or "").strip() or os.getenv("NOTION_CLIENT_SECRET", "").strip()

        return OAuthClientConfig(
            provider_id="notion",
            authorize_url=NOTION_AUTH_URL,
            token_url=NOTION_TOKEN_URL,
            client_id=client_id,
            client_secret=client_secret,
            use_pkce=False,  # Notion standard auth flow
        )

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        access_token = credentials.get("access_token", "")
        if not access_token:
            return False, "Access token missing", {}

        headers = {
            "Authorization": f"Bearer {access_token}",
            "Notion-Version": NOTION_VERSION,
        }
        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(f"{NOTION_API_BASE}/users/me", headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                name = data.get("name") or account.account_name or "Notion Workspace"
                bot_id = data.get("id", "")
                return True, f"Notion подключен ({name})", {"name": name, "bot_id": bot_id}
            return False, f"Ошибка Notion API (HTTP {resp.status_code}): {resp.text[:200]}", {}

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
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            if action_id == "notion_search":
                body: dict[str, Any] = {
                    "query": args.get("query", ""),
                    "page_size": int(args.get("page_size", 20)),
                }
                ftype = args.get("filter_type")
                if ftype in ("page", "database"):
                    body["filter"] = {"value": ftype, "property": "object"}

                resp = await client.post(f"{NOTION_API_BASE}/search", headers=headers, json=body)
                if resp.status_code != 200:
                    raise RuntimeError(f"Ошибка поиска в Notion: {resp.text}")
                data = resp.json()
                results = []
                for item in data.get("results", []):
                    title = ""
                    # Parse title from properties
                    props = item.get("properties", {})
                    for p in props.values():
                        if p.get("id") == "title" or p.get("type") == "title":
                            t_arr = p.get("title", [])
                            if t_arr:
                                title = t_arr[0].get("plain_text", "")
                    if not title and "title" in item:
                        # Database title
                        t_arr = item.get("title", [])
                        if t_arr:
                            title = t_arr[0].get("plain_text", "")

                    results.append({
                        "id": item.get("id"),
                        "object": item.get("object"),
                        "title": title or "Untitled",
                        "url": item.get("url"),
                        "last_edited_time": item.get("last_edited_time"),
                    })
                return {"results": results, "total": len(results)}

            if action_id == "notion_get_page":
                pid = str(args.get("page_id", "")).strip()
                if not pid:
                    raise ValueError("Параметр 'page_id' обязателен")
                resp = await client.get(f"{NOTION_API_BASE}/pages/{pid}", headers=headers)
                if resp.status_code != 200:
                    raise RuntimeError(f"Страница Notion {pid} не найдена: {resp.text}")
                data = resp.json()
                return {
                    "id": data.get("id"),
                    "url": data.get("url"),
                    "created_time": data.get("created_time"),
                    "last_edited_time": data.get("last_edited_time"),
                    "properties": data.get("properties"),
                }

            if action_id == "notion_query_database":
                db_id = str(args.get("database_id", "")).strip()
                if not db_id:
                    raise ValueError("Параметр 'database_id' обязателен")
                page_size = int(args.get("page_size", 30))
                resp = await client.post(
                    f"{NOTION_API_BASE}/databases/{db_id}/query",
                    headers=headers,
                    json={"page_size": page_size},
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"Ошибка чтения базы данных Notion: {resp.text}")
                data = resp.json()
                records = []
                for row in data.get("results", []):
                    records.append({
                        "id": row.get("id"),
                        "url": row.get("url"),
                        "properties": row.get("properties"),
                    })
                return {"database_id": db_id, "rows": records, "count": len(records)}

            if action_id == "notion_create_page":
                parent_id = str(args.get("parent_id", "")).strip()
                title_text = str(args.get("title", "Untitled")).strip()
                is_db = bool(args.get("is_database_parent", False))
                content = str(args.get("content", "")).strip()

                if not parent_id:
                    raise ValueError("Параметр 'parent_id' обязателен")

                parent = {"database_id": parent_id} if is_db else {"page_id": parent_id}
                payload: dict[str, Any] = {
                    "parent": parent,
                    "properties": {
                        "title": {
                            "title": [{"text": {"content": title_text}}]
                        }
                    },
                }
                if content:
                    payload["children"] = [
                        {
                            "object": "block",
                            "type": "paragraph",
                            "paragraph": {
                                "rich_text": [{"type": "text", "text": {"content": content}}]
                            },
                        }
                    ]

                resp = await client.post(f"{NOTION_API_BASE}/pages", headers=headers, json=payload)
                if resp.status_code not in (200, 201):
                    raise RuntimeError(f"Не удалось создать страницу в Notion: {resp.text}")
                data = resp.json()
                return {
                    "id": data.get("id"),
                    "url": data.get("url"),
                    "title": title_text,
                    "message": "Страница Notion успешно создана",
                }

            if action_id == "notion_append_block_children":
                block_id = str(args.get("block_id", "")).strip()
                text = str(args.get("text", "")).strip()
                if not block_id or not text:
                    raise ValueError("Параметры 'block_id' и 'text' обязательны")

                payload = {
                    "children": [
                        {
                            "object": "block",
                            "type": "paragraph",
                            "paragraph": {
                                "rich_text": [{"type": "text", "text": {"content": text}}]
                            },
                        }
                    ]
                }
                resp = await client.patch(f"{NOTION_API_BASE}/blocks/{block_id}/children", headers=headers, json=payload)
                if resp.status_code != 200:
                    raise RuntimeError(f"Не удалось добавить блок в страницу Notion: {resp.text}")
                return {"success": True, "block_id": block_id, "message": "Блок добавлен"}

            raise ValueError(f"Неизвестное действие Notion: {action_id}")
