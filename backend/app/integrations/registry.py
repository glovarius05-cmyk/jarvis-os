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
                id="bitrix24",
                name="Битрикс24",
                description="CRM, лиды, сделки, задачи и корпоративный чат через Битрикс24 REST API.",
                category="crm",
                auth_type=AuthType.API_KEY,
                docs_url="https://apidocs.bitrix24.ru",
                configurable=True,
            ),
            ProviderMeta(
                id="moysklad",
                name="МойСклад",
                description="Складской учет, остатки товаров, заказы покупателей и розничные продажи через JSON API 1.2.",
                category="crm",
                auth_type=AuthType.API_KEY,
                docs_url="https://dev.moysklad.ru/doc/api/remap/1.2",
                configurable=True,
            ),
            ProviderMeta(
                id="jira",
                name="Jira",
                description="Управление спринтами, баг-трекинг, задачи и agile-доски Atlassian.",
                category="dev",
                auth_type=AuthType.OAUTH2,
                docs_url="https://developer.atlassian.com/cloud/jira/platform/rest/v3/intro",
                configurable=True,
            ),
            ProviderMeta(
                id="quickbooks",
                name="QuickBooks",
                description="Международный бухгалтерский учет, финансовая отчетность и выставление инвойсов.",
                category="crm",
                auth_type=AuthType.OAUTH2,
                docs_url="https://developer.intuit.com/app/developer/qbo/docs/develop",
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
            actions = p.list_actions()
            meta["tools_count"] = len(actions)
            meta["is_implemented"] = True
            action_risks = {a.risk_level.value for a in actions}
            meta["risk_levels"] = sorted(list(action_risks)) if action_risks else ["read"]
            catalog.append(meta)

        for rp in self._roadmap_providers.values():
            if rp.id not in self._providers:
                meta = rp.to_dict()
                meta["status"] = "requires_configuration"
                meta["tools_count"] = 0
                meta["is_implemented"] = False
                meta["risk_levels"] = ["read", "write"]
                catalog.append(meta)

        return catalog
