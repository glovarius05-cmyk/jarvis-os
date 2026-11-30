"""First-party ClickUp Integration Provider using official ClickUp REST API v2."""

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

CLICKUP_API_BASE = "https://api.clickup.com/api/v2"


class ClickUpProvider(BaseProvider):
    """Native ClickUp integration provider for task management, deadlines, and project tracking."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="clickup",
            name="ClickUp",
            description="Управление задачами, списками проектов, дедлайнами и поручениями руководителя в ClickUp.",
            category="productivity",
            auth_type=AuthType.API_KEY,
            supported_scopes=[],
            default_scopes=[],
            icon="CheckSquare",
            docs_url="https://clickup.com/api",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="clickup_list_tasks",
                provider_id="clickup",
                name="Список задач ClickUp",
                description="Получить список задач из указанного списка или проекта ClickUp с фильтрацией по статусу.",
                parameters={
                    "type": "object",
                    "properties": {
                        "list_id": {"type": "string", "description": "ID списка ClickUp (list_id)"},
                        "status": {"type": "string", "description": "Фильтр по статусу (например, 'to do', 'in progress')", "default": ""},
                        "include_subtasks": {"type": "boolean", "description": "Включать ли подзадачи", "default": False},
                    },
                    "required": ["list_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["clickup", "tasks", "задачи", "список", "проекты"],
            ),
            ActionDef(
                id="clickup_get_task",
                provider_id="clickup",
                name="Получить задачу ClickUp",
                description="Получить детальную информацию о задаче ClickUp по её ID (описание, исполнители, дедлайн, статус).",
                parameters={
                    "type": "object",
                    "properties": {
                        "task_id": {"type": "string", "description": "Идентификатор задачи (task_id, например '867abc123')"},
                    },
                    "required": ["task_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["clickup", "task", "задача", "детали", "инфо"],
            ),
            ActionDef(
                id="clickup_create_task",
                provider_id="clickup",
                name="Создать задачу в ClickUp",
                description="Создать новую задачу в указанном списке ClickUp с описанием, дедлайном и приоритетом.",
                parameters={
                    "type": "object",
                    "properties": {
                        "list_id": {"type": "string", "description": "Идентификатор списка ClickUp (list_id)"},
                        "name": {"type": "string", "description": "Название задачи"},
                        "description": {"type": "string", "description": "Подробное описание задачи или чек-лист", "default": ""},
                        "priority": {
                            "type": "integer",
                            "description": "Приоритет задачи: 1 (Urgent), 2 (High), 3 (Normal), 4 (Low)",
                            "default": 3,
                        },
                        "status": {"type": "string", "description": "Начальный статус задачи (например 'to do')", "default": ""},
                        "due_date": {"type": "integer", "description": "Дедлайн в миллисекундах Unix epoch time (опционально)"},
                    },
                    "required": ["list_id", "name"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["clickup", "create_task", "создать задачу", "поручение", "дедлайн"],
            ),
            ActionDef(
                id="clickup_update_task",
                provider_id="clickup",
                name="Обновить задачу в ClickUp",
                description="Изменить статус, название, описание или приоритет существующей задачи в ClickUp.",
                parameters={
                    "type": "object",
                    "properties": {
                        "task_id": {"type": "string", "description": "Идентификатор задачи ClickUp"},
                        "status": {"type": "string", "description": "Новый статус задачи (например 'complete', 'in progress')"},
                        "name": {"type": "string", "description": "Новое название задачи"},
                        "description": {"type": "string", "description": "Обновленное описание задачи"},
                        "priority": {"type": "integer", "description": "Новый приоритет (1 - 4)"},
                    },
                    "required": ["task_id"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["clickup", "update_task", "обновить задачу", "завершить", "статус"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return OAuthClientConfig(
            provider_id="clickup",
            authorize_url="https://app.clickup.com/api",
            token_url="https://api.clickup.com/api/v2/oauth/token",
        )

    def _resolve_token(self, credentials: dict[str, Any], settings: dict[str, Any] | None = None) -> str:
        tok = str(credentials.get("access_token") or credentials.get("api_key") or "").strip()
        if not tok and settings:
            tok = str(settings.get("clickup_api_token") or "").strip()
        if not tok:
            tok = os.getenv("CLICKUP_API_TOKEN", "").strip()
        return tok

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        token = self._resolve_token(credentials)
        if not token:
            return False, "ClickUp API токен не указан", {}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(
                f"{CLICKUP_API_BASE}/user",
                headers={"Authorization": token},
            )
            if resp.status_code == 200:
                data = resp.json().get("user", {})
                username = data.get("username", "") or data.get("email", "")
                return True, f"ClickUp аккаунт {username} активен", {
                    "username": username,
                    "email": data.get("email", ""),
                    "id": str(data.get("id", "")),
                }
            return False, f"Ошибка ClickUp API ({resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        token = self._resolve_token(credentials)
        if not token:
            raise ValueError("ClickUp токен не настроен")

        headers = {"Authorization": token, "Content-Type": "application/json"}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            if action_id == "clickup_list_tasks":
                list_id = str(args["list_id"]).strip()
                params: dict[str, Any] = {
                    "subtasks": "true" if args.get("include_subtasks") else "false",
                }
                if args.get("status"):
                    params["statuses[]"] = args["status"]

                resp = await client.get(f"{CLICKUP_API_BASE}/list/{list_id}/task", headers=headers, params=params)
                if resp.status_code >= 400:
                    raise RuntimeError(f"ClickUp API Error ({resp.status_code}): {resp.text[:200]}")

                tasks = resp.json().get("tasks", [])
                out = []
                for t in tasks:
                    out.append({
                        "id": t.get("id"),
                        "name": t.get("name"),
                        "status": t.get("status", {}).get("status"),
                        "priority": t.get("priority", {}).get("priority") if t.get("priority") else None,
                        "due_date": t.get("due_date"),
                        "url": t.get("url"),
                    })
                return {"count": len(out), "tasks": out}

            if action_id == "clickup_get_task":
                task_id = str(args["task_id"]).strip()
                resp = await client.get(f"{CLICKUP_API_BASE}/task/{task_id}", headers=headers)
                if resp.status_code >= 400:
                    raise RuntimeError(f"ClickUp API Error ({resp.status_code}): {resp.text[:200]}")

                t = resp.json()
                return {
                    "id": t.get("id"),
                    "name": t.get("name"),
                    "description": t.get("description", "") or t.get("text_content", ""),
                    "status": t.get("status", {}).get("status"),
                    "priority": t.get("priority", {}).get("priority") if t.get("priority") else None,
                    "due_date": t.get("due_date"),
                    "assignees": [a.get("username", "") for a in t.get("assignees", [])],
                    "url": t.get("url"),
                }

            if action_id == "clickup_create_task":
                list_id = str(args["list_id"]).strip()
                payload: dict[str, Any] = {
                    "name": args["name"],
                    "description": args.get("description", ""),
                    "priority": args.get("priority", 3),
                }
                if args.get("status"):
                    payload["status"] = args["status"]
                if args.get("due_date"):
                    payload["due_date"] = args["due_date"]

                resp = await client.post(f"{CLICKUP_API_BASE}/list/{list_id}/task", headers=headers, json=payload)
                if resp.status_code in (200, 201):
                    t = resp.json()
                    return {
                        "ok": True,
                        "id": t.get("id"),
                        "name": t.get("name"),
                        "status": t.get("status", {}).get("status"),
                        "url": t.get("url"),
                    }
                raise RuntimeError(f"ClickUp API Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "clickup_update_task":
                task_id = str(args["task_id"]).strip()
                payload = {}
                if "status" in args:
                    payload["status"] = args["status"]
                if "name" in args:
                    payload["name"] = args["name"]
                if "description" in args:
                    payload["description"] = args["description"]
                if "priority" in args:
                    payload["priority"] = args["priority"]

                resp = await client.put(f"{CLICKUP_API_BASE}/task/{task_id}", headers=headers, json=payload)
                if resp.status_code == 200:
                    t = resp.json()
                    return {
                        "ok": True,
                        "id": t.get("id"),
                        "name": t.get("name"),
                        "status": t.get("status", {}).get("status"),
                    }
                raise RuntimeError(f"ClickUp API Error ({resp.status_code}): {resp.text[:200]}")

            raise NotImplementedError(f"Action {action_id} not implemented for ClickUp provider")
