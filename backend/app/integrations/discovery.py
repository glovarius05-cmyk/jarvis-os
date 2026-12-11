"""Dynamic tool discovery and universal execution bridge for MCPHubGateway."""

from __future__ import annotations

import json
from typing import Any

from app.hub.builtin_tools import ToolDefinition
from app.hub.permissions import ExecutionContext, PermLevel
from app.integrations.executor import IntegrationExecutor
from app.integrations.models import AccountStatus, RiskLevel
from app.integrations.registry import IntegrationRegistry
from app.integrations.storage import IntegrationStorage


_SHEETS_CREATE = "sheets_create_spreadsheet"


class IntegrationDiscovery:
    """Provides semantic search and universal execution tools for AI models."""

    def __init__(
        self,
        registry: IntegrationRegistry,
        storage: IntegrationStorage,
        executor: IntegrationExecutor,
    ) -> None:
        self._registry = registry
        self._storage = storage
        self._executor = executor

    def search_tools(self, query: str, *, category: str = "") -> dict[str, Any]:
        """Search available integration actions matching user intent and connected status."""
        q_low = (query or "").lower().strip()
        tokens = [t for t in q_low.split() if len(t) >= 2]

        connected_accounts = self._storage.list_accounts()
        connected_pids = {
            a.provider_id for a in connected_accounts if a.status == AccountStatus.CONNECTED
        }

        matched_connected: list[dict[str, Any]] = []
        matched_available: list[dict[str, Any]] = []

        for action in self._registry.list_actions():
            if action.provider_id == "spotify":  # Manual dashboard only; no model/voice control.
                continue
            provider = self._registry.get_provider(action.provider_id)
            if not provider:
                continue

            if category and provider.meta.category != category:
                continue

            search_corpus = f"{action.id} {action.name} {action.description} {' '.join(action.tags)} {provider.meta.name}".lower()

            is_match = False
            if not tokens:
                is_match = True
            else:
                for t in tokens:
                    if t in search_corpus:
                        is_match = True
                        break
                    stem = t[:4] if len(t) >= 4 else t
                    if stem in search_corpus:
                        is_match = True
                        break
            if not is_match:
                continue

            item = {
                "action_id": action.id,
                "provider_id": action.provider_id,
                "provider_name": provider.meta.name,
                "name": action.name,
                "description": action.description,
                "risk_level": action.risk_level.value,
                "parameters": action.parameters,
                "is_connected": action.provider_id in connected_pids,
            }

            if action.provider_id in connected_pids:
                matched_connected.append(item)
            else:
                matched_available.append(item)

        return {
            "query": query,
            "connected_tools_found": len(matched_connected),
            "tools": matched_connected,
            "unconnected_tools": matched_available[:5],
            "message": (
                f"Найдено {len(matched_connected)} готовых к работе инструментов."
                if matched_connected
                else (
                    f"Подходящие инструменты найдены ({len(matched_available)}), но соответствующие сервисы "
                    f"пока не подключены. Подключите их в Integration Hub."
                    if matched_available
                    else "Инструментов по данному запросу не найдено."
                )
            ),
        }

    async def execute_tool(
        self,
        action_id: str,
        arguments: dict[str, Any],
        *,
        account_id: str | None = None,
        session_id: str = "default",
        brain: str = "Brain Default",
        run_mode: str = "full",
        approval_config: dict[str, Any] | None = None,
        context: ExecutionContext | None = None,
    ) -> Any:
        action = self._registry.get_action(action_id)
        if action and action.provider_id == "spotify":
            return "ERROR: Spotify controls are available only in the Media dashboard."
        return await self._executor.execute(
            action_id=action_id,
            args=arguments,
            account_id=account_id,
            session_id=session_id,
            brain=brain,
            run_mode=run_mode,
            approval_config=approval_config,
            **({"context": context} if context is not None else {}),
        )

    def build_hub_tools(self) -> list[ToolDefinition]:
        """Generate ToolDefinition objects for registration in MCPHubGateway."""
        tools: list[ToolDefinition] = []

        # 1. Universal Dynamic Discovery Tool
        async def _search_handler(args: dict[str, Any], _brain: str) -> str:
            q = str(args.get("query") or args.get("goal") or "").strip()
            cat = str(args.get("category") or "").strip()
            res = self.search_tools(q, category=cat)
            return json.dumps(res, ensure_ascii=False, indent=2)

        tools.append(
            ToolDefinition(
                name="integration_search_tools",
                description=(
                    "Найти доступные инструменты интеграций Jarvis Integration Engine "
                    "(Twitter/X, Instagram, YouTube, Threads, LinkedIn, Facebook, Telegram, WhatsApp, Discord, "
                    "Zoom, Notion, Slack, Gmail, Calendar, Drive, Sheets и др.) по описанию задачи."
                ),
                required_perm=PermLevel.READONLY,
                connection_perm=PermLevel.FULL,
                handler=_search_handler,
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Описание задачи или название сервиса (например: 'опубликовать твит twitter', 'instagram', 'youtube', 'telegram', 'найти письмо')",
                        },
                        "category": {"type": "string", "description": "Категория сервиса: 'social', 'email', 'calendar', 'comms', 'storage', 'crm'"},
                    },
                    "required": ["query"],
                },
                source="integration_engine",
            )
        )

        # 2. Universal Execution Tool
        async def _execute_handler(
            args: dict[str, Any], brain: str, **execution_options: Any
        ) -> str:
            aid = str(args.get("action_id") or "").strip()
            params = args.get("arguments") or {}
            acc_id = args.get("account_id")
            if not aid:
                return "ERROR: 'action_id' обязателен для выполнения интеграции."
            try:
                res = await self.execute_tool(
                    action_id=aid,
                    arguments=params if isinstance(params, dict) else {},
                    account_id=str(acc_id).strip() if acc_id else None,
                    brain=brain,
                    **execution_options,
                )
                if isinstance(res, (dict, list)):
                    return json.dumps(res, ensure_ascii=False, indent=2)
                return str(res)
            except Exception as exc:
                return f"ERROR: Ошибка выполнения '{aid}': {exc}"

        def _execution_options(ctx: ExecutionContext, approval_cfg: dict[str, Any]) -> dict[str, Any]:
            return {
                "context": ctx,
                "session_id": ctx.session_id,
                "run_mode": ctx.run_mode,
                "approval_config": approval_cfg,
            }

        async def _execute_with_context(
            args: dict[str, Any], brain: str, ctx: ExecutionContext, approval_cfg: dict[str, Any]
        ) -> str:
            if str(args.get("action_id") or "").strip() == _SHEETS_CREATE:
                return await _execute_handler(args, brain, **_execution_options(ctx, approval_cfg))
            return await _execute_handler(args, brain)

        async def _create_with_context(
            args: dict[str, Any], brain: str, ctx: ExecutionContext, approval_cfg: dict[str, Any]
        ) -> str:
            return await _execute_handler(
                {"action_id": _SHEETS_CREATE, "arguments": args},
                brain,
                **_execution_options(ctx, approval_cfg),
            )

        tools.append(
            ToolDefinition(
                name="integration_execute_tool",
                description=(
                    "Универсальный вызов любого действия Jarvis Integration Engine "
                    "(публикация в Twitter/X, Instagram, Threads, LinkedIn, Facebook, отправка в Telegram/WhatsApp, YouTube, Gmail, Calendar и др.)."
                ),
                required_perm=PermLevel.SAFE,
                connection_perm=PermLevel.FULL,
                handler=_execute_handler,
                contextual_handler=_execute_with_context,
                parameters={
                    "type": "object",
                    "properties": {
                        "action_id": {
                            "type": "string",
                            "description": "Точный ID действия (например: 'twitter_post_tweet', 'instagram_publish_photo', 'threads_post_thread', 'linkedin_create_post', 'telegram_send_message', 'gmail_search_messages')",
                        },
                        "arguments": {"type": "object", "description": "Параметры для вызова выбранного действия"},
                        "account_id": {"type": "string", "description": "ID конкретного аккаунта при наличии нескольких подключений (необязательно)"},
                    },
                    "required": ["action_id", "arguments"],
                },
                source="integration_engine",
            )
        )

        # 3. Direct Tool Definitions for all registered actions
        # This provides first-class schema visibility to LLMs (OpenAI, Gemini, Local-Llama)
        for action in self._registry.list_actions():
            if action.provider_id == "spotify":  # Manual dashboard only; no model/voice control.
                continue
            a_id = action.id

            async def _action_runner(call_args: dict[str, Any], brain: str, captured_id=a_id) -> str:
                try:
                    res = await self.execute_tool(
                        action_id=captured_id,
                        arguments=call_args,
                        brain=brain,
                    )
                    if isinstance(res, (dict, list)):
                        return json.dumps(res, ensure_ascii=False, indent=2)
                    return str(res)
                except Exception as exc:
                    return f"ERROR: Ошибка вызова {captured_id}: {exc}"

            if action.risk_level == RiskLevel.READ:
                perm = PermLevel.READONLY
            elif action.risk_level == RiskLevel.SENSITIVE:
                perm = PermLevel.FULL
            else:
                perm = PermLevel.SAFE

            tools.append(
                ToolDefinition(
                    name=action.id,
                    description=f"[{action.provider_id.upper()}] {action.description}",
                    required_perm=perm,
                    connection_perm=PermLevel.FULL,
                    handler=_action_runner,
                    contextual_handler=_create_with_context if a_id == _SHEETS_CREATE else None,
                    parameters=action.parameters,
                    source=f"integration:{action.provider_id}",
                )
            )

        return tools
