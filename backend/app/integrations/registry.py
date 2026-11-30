"""Central registry of integration providers and executable actions."""

from __future__ import annotations

from typing import Any

from app.integrations.models import ActionDef, AuthType, ProviderMeta
from app.integrations.providers.base import BaseProvider


class IntegrationRegistry:
    """Maintains registered providers, their metadata, and supported action definitions."""

    def __init__(self) -> None:
        self._providers: dict[str, BaseProvider] = {}
        self._actions: dict[str, ActionDef] = {}
        self._action_to_provider: dict[str, str] = {}
        self._roadmap_providers: dict[str, ProviderMeta] = {}
        self._init_roadmap()

    def _init_roadmap(self) -> None:
        """Extensible roadmap catalog candidates with honest statuses."""
        candidates = [
            ProviderMeta(
                id="notion",
                name="Notion",
                description="Чтение и запись страниц, баз данных и заметок в Notion.",
                category="dev",
                auth_type=AuthType.OAUTH2,
                docs_url="https://developers.notion.com",
                configurable=True,
            ),
            ProviderMeta(
                id="google_sheets",
                name="Google Sheets",
                description="Чтение, фильтрация и обновление строк в электронных таблицах Google.",
                category="storage",
                auth_type=AuthType.OAUTH2,
                docs_url="https://developers.google.com/sheets/api",
                configurable=True,
            ),
            ProviderMeta(
                id="hubspot",
                name="HubSpot CRM",
                description="Управление сделками, контактами и воронками продаж.",
                category="crm",
                auth_type=AuthType.OAUTH2,
                docs_url="https://developers.hubspot.com",
                configurable=True,
            ),
            ProviderMeta(
                id="clickup",
                name="ClickUp",
                description="Управление задачами, спринтами и списками дел команды.",
                category="dev",
                auth_type=AuthType.OAUTH2,
                docs_url="https://clickup.com/api",
                configurable=True,
            ),
            ProviderMeta(
                id="zoom",
                name="Zoom",
                description="Планирование встреч, управление конференциями и получение записей.",
                category="comms",
                auth_type=AuthType.OAUTH2,
                docs_url="https://developers.zoom.us",
                configurable=True,
            ),
            ProviderMeta(
                id="accounting_1c",
                name="1C:Предприятие",
                description="Синхронизация контрагентов, счетов и актов через OData/REST API 1C.",
                category="crm",
                auth_type=AuthType.API_KEY,
                docs_url="",
                configurable=True,
            ),
        ]
        for c in candidates:
            self._roadmap_providers[c.id] = c

    def register_provider(self, provider: BaseProvider) -> None:
        pid = provider.meta.id
        self._providers[pid] = provider
        for action in provider.list_actions():
            self._actions[action.id] = action
            self._action_to_provider[action.id] = pid

    def get_provider(self, provider_id: str) -> BaseProvider | None:
        return self._providers.get(provider_id)

    def list_providers(self) -> list[BaseProvider]:
        return list(self._providers.values())

    def list_actions(self, provider_id: str | None = None) -> list[ActionDef]:
        if provider_id:
            return [a for a in self._actions.values() if a.provider_id == provider_id]
        return list(self._actions.values())

    def get_action(self, action_id: str) -> ActionDef | None:
        return self._actions.get(action_id)

    def get_provider_for_action(self, action_id: str) -> BaseProvider | None:
        pid = self._action_to_provider.get(action_id)
        if not pid:
            return None
        return self._providers.get(pid)

    def get_catalog(self, connected_provider_ids: set[str]) -> list[dict[str, Any]]:
        """Returns unified catalog for the frontend Integration Hub."""
        catalog = []
        for p in self._providers.values():
            meta = p.meta.to_dict()
            meta["status"] = "connected" if p.meta.id in connected_provider_ids else "available"
            meta["tools_count"] = len(p.list_actions())
            meta["is_implemented"] = True
            catalog.append(meta)

        for rp in self._roadmap_providers.values():
            if rp.id not in self._providers:
                meta = rp.to_dict()
                meta["status"] = "requires_configuration"
                meta["tools_count"] = 0
                meta["is_implemented"] = False
                catalog.append(meta)

        return catalog
