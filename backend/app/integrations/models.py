"""Data models and risk levels for the Jarvis Integration Engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal

ExecutionOutcome = Literal["success", "denied", "failed", "reconciliation_required"]


class RiskLevel(str, Enum):
    """Operation risk classification enforced by the server."""
    READ = "read"
    DRAFT = "draft"
    WRITE = "write"
    SENSITIVE = "sensitive"


class AccountStatus(str, Enum):
    """Connection state of an integration account."""
    NOT_CONNECTED = "not_connected"
    PENDING = "pending"
    CONNECTED = "connected"
    EXPIRED = "expired"
    REAUTH_REQUIRED = "reauth_required"
    ERROR = "error"


class AuthType(str, Enum):
    """Authentication mechanism for a provider."""
    OAUTH2 = "oauth2"
    API_KEY = "api_key"
    BEARER_TOKEN = "bearer_token"


@dataclass
class ActionDef:
    """Definition of an executable tool/action provided by an integration."""
    id: str  # e.g. "gmail_search_messages"
    provider_id: str  # e.g. "gmail"
    name: str  # Human-readable label
    description: str
    parameters: dict[str, Any]  # JSON Schema
    risk_level: RiskLevel = RiskLevel.READ
    required_scopes: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "provider_id": self.provider_id,
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
            "risk_level": self.risk_level.value,
            "required_scopes": self.required_scopes,
            "tags": self.tags,
        }


@dataclass
class ProviderMeta:
    """Metadata describing an integration provider."""
    id: str  # e.g. "gmail", "google_calendar", "slack", "google_drive"
    name: str
    description: str
    category: str  # "email", "calendar", "comms", "storage", "crm", "dev"
    auth_type: AuthType = AuthType.OAUTH2
    supported_scopes: list[str] = field(default_factory=list)
    default_scopes: list[str] = field(default_factory=list)
    icon: str = ""
    docs_url: str = ""
    configurable: bool = True  # requires client_id/client_secret in settings/env
    maturity: str = "verified"  # verified | beta | experimental | unavailable

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "auth_type": self.auth_type.value,
            "supported_scopes": self.supported_scopes,
            "default_scopes": self.default_scopes,
            "icon": self.icon,
            "docs_url": self.docs_url,
            "configurable": self.configurable,
            "maturity": self.maturity,
        }


@dataclass
class ConnectedAccount:
    """A connected user account for a specific provider."""
    id: str  # Unique account identifier, e.g. "acc_gmail_abc123"
    provider_id: str
    account_identifier: str  # User-visible identifier: email, username, workspace id
    account_name: str = ""  # Optional label, e.g. "Work Gmail", "Personal Calendar"
    status: AccountStatus = AccountStatus.PENDING
    scopes: list[str] = field(default_factory=list)
    created_at: float = 0.0
    updated_at: float = 0.0
    last_verified_at: float = 0.0
    error_message: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "provider_id": self.provider_id,
            "account_identifier": self.account_identifier,
            "account_name": self.account_name,
            "status": self.status.value,
            "scopes": self.scopes,
            "created_at": round(self.created_at, 3),
            "updated_at": round(self.updated_at, 3),
            "last_verified_at": round(self.last_verified_at, 3),
            "error_message": self.error_message,
            "metadata": self.metadata,
        }


@dataclass
class OAuthSession:
    """Transient state for an active OAuth 2.0 authorization code flow."""
    state: str  # Cryptographically random state token
    provider_id: str
    code_verifier: str = ""  # PKCE code verifier
    redirect_uri: str = ""
    requested_scopes: list[str] = field(default_factory=list)
    account_name: str = ""
    created_at: float = 0.0
    expires_at: float = 0.0


@dataclass
class ExecutionRecord:
    """Historical audit log of a tool execution through the Integration Engine."""
    id: str
    action_id: str
    provider_id: str
    account_id: str
    session_id: str
    risk_level: RiskLevel
    status: str  # "success", "error", "denied"
    created_at: float
    duration_ms: float
    error_message: str = ""
    args_summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "action_id": self.action_id,
            "provider_id": self.provider_id,
            "account_id": self.account_id,
            "session_id": self.session_id,
            "risk_level": self.risk_level.value,
            "status": self.status,
            "created_at": round(self.created_at, 3),
            "duration_ms": round(self.duration_ms, 2),
            "error_message": self.error_message,
            "args_summary": self.args_summary,
        }


@dataclass
class TriggerSubscription:
    """Subscription to an event trigger (e.g. new email, upcoming event, webhook)."""
    id: str
    trigger_id: str
    provider_id: str
    account_id: str
    config: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True
    last_polled_at: float = 0.0
    created_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "trigger_id": self.trigger_id,
            "provider_id": self.provider_id,
            "account_id": self.account_id,
            "config": self.config,
            "enabled": self.enabled,
            "last_polled_at": round(self.last_polled_at, 3),
            "created_at": round(self.created_at, 3),
        }


@dataclass
class TriggerEvent:
    """Event received from a polling cycle or webhook receiver."""
    id: str
    subscription_id: str
    provider_id: str
    event_type: str
    dedup_key: str
    payload: dict[str, Any] = field(default_factory=dict)
    processed: bool = False
    received_at: float = 0.0
    processed_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "subscription_id": self.subscription_id,
            "provider_id": self.provider_id,
            "event_type": self.event_type,
            "dedup_key": self.dedup_key,
            "payload": self.payload,
            "processed": self.processed,
            "received_at": round(self.received_at, 3),
            "processed_at": round(self.processed_at, 3),
        }


@dataclass
class IntegrationExecutionResult:
    """Structured outcome for every integration action execution."""

    status: ExecutionOutcome  # success | denied | failed | reconciliation_required
    action_id: str
    provider_id: str
    account_id: str = ""
    operation_id: str = ""
    result: Any = None
    error: str = ""
    duration_ms: float = 0.0

    @property
    def ok(self) -> bool:
        return self.status == "success"

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "status": self.status,
            "action_id": self.action_id,
            "provider_id": self.provider_id,
            "account_id": self.account_id,
            "operation_id": self.operation_id,
            "result": self.result,
            "error": self.error,
            "duration_ms": round(self.duration_ms, 2),
        }

    def __str__(self) -> str:
        if self.status == "denied":
            return f"ОТКЛОНЕНО РУКОВОДИТЕЛЕМ: {self.error}"
        if self.status == "success":
            return str(self.result)
        return f"{self.status.upper()}: {self.error}"
