"""Base classes and contracts for first-party integration providers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.integrations.models import ActionDef, ConnectedAccount, ProviderMeta
from app.integrations.oauth import OAuthClientConfig


class BaseProvider(ABC):
    """Abstract provider interface for all first-party integrations."""

    def __init__(self, *, http_transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._http_transport = http_transport

    @property
    @abstractmethod
    def meta(self) -> ProviderMeta:
        """Provider metadata."""

    @abstractmethod
    def list_actions(self) -> list[ActionDef]:
        """List all supported actions and schemas for this provider."""

    @abstractmethod
    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        """Construct OAuth endpoints and retrieve client credentials from settings or environment."""

    @abstractmethod
    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        """Verify active access by calling a lightweight whoami/profile endpoint.

        Returns (success: bool, message: str, updated_metadata: dict).
        """

    @abstractmethod
    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        """Execute a concrete integration action using real provider API."""
