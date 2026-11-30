"""Jarvis Integration Engine - Self-Hosted Composio Alternative.

Native first-party OAuth 2.0 and API integrations for Gmail, Google Calendar, Google Drive,
Slack, and extensible future providers with human-in-the-loop security gates.
"""

from __future__ import annotations

from app.integrations.models import (
    AccountStatus,
    ActionDef,
    AuthType,
    ConnectedAccount,
    ExecutionRecord,
    ProviderMeta,
    RiskLevel,
    TriggerEvent,
    TriggerSubscription,
)
from app.integrations.service import IntegrationService
from app.integrations.triggers import TriggerDef, TriggerEngine

__all__ = [
    "AccountStatus",
    "ActionDef",
    "AuthType",
    "ConnectedAccount",
    "ExecutionRecord",
    "IntegrationService",
    "ProviderMeta",
    "RiskLevel",
    "TriggerDef",
    "TriggerEngine",
    "TriggerEvent",
    "TriggerSubscription",
]
