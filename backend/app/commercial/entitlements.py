"""Commercial editions and feature entitlements for Jarvis OS (Open Core)."""

from __future__ import annotations

from enum import Enum


class Edition(str, Enum):
    COMMUNITY = "community"
    PERSONAL = "personal"
    PROFESSIONAL = "professional"
    BUSINESS = "business"
    ENTERPRISE = "enterprise"

    @classmethod
    def parse(cls, value: str | None) -> "Edition":
        v = (value or "").strip().lower()
        for ed in cls:
            if ed.value == v:
                return ed
        return cls.COMMUNITY


# Security and data-export features are NEVER gated by commercial tier.
ALWAYS_ALLOWED_FEATURES: frozenset[str] = frozenset(
    {
        "security",
        "audit_log",
        "data_export",
        "basic_chat",
        "local_models",
        "second_brain",
        "basic_skills",
    }
)

_PERSONAL_FEATURES: frozenset[str] = ALWAYS_ALLOWED_FEATURES | frozenset(
    {
        "long_term_memory",
        "voice_assistant",
        "mobile_app",
        "obsidian_sync",
        "telegram",
        "email_calendar",
        "personal_reminders",
    }
)

_PROFESSIONAL_FEATURES: frozenset[str] = _PERSONAL_FEATURES | frozenset(
    {
        "extended_integrations",
        "mcp_hub",
        "plugins",
        "consensus",
        "debate",
        "browser_agent",
        "autonomous_tasks",
        "workflows",
        "self_learning",
        "custom_agents",
    }
)

_BUSINESS_FEATURES: frozenset[str] = _PROFESSIONAL_FEATURES | frozenset(
    {
        "business_agents",
        "crm_finance_integrations",
        "corporate_kb",
        "business_automations",
        "executive_reports",
        "budget_controller",
    }
)

_ENTERPRISE_FEATURES: frozenset[str] = _BUSINESS_FEATURES | frozenset(
    {
        "multi_user",
        "rbac",
        "tenant_isolation",
        "sso",
        "private_deployment",
        "white_label",
    }
)

EDITION_FEATURES: dict[Edition, frozenset[str]] = {
    Edition.COMMUNITY: ALWAYS_ALLOWED_FEATURES,
    Edition.PERSONAL: _PERSONAL_FEATURES,
    Edition.PROFESSIONAL: _PROFESSIONAL_FEATURES,
    Edition.BUSINESS: _BUSINESS_FEATURES,
    Edition.ENTERPRISE: _ENTERPRISE_FEATURES,
}


class EntitlementService:
    """Evaluates feature entitlements for a given Jarvis OS edition."""

    def list_features(self, edition: Edition | str | None) -> frozenset[str]:
        ed = edition if isinstance(edition, Edition) else Edition.parse(edition)
        return EDITION_FEATURES[ed]

    def is_enabled(self, feature: str, edition: Edition | str | None) -> bool:
        feat = (feature or "").strip().lower()
        if feat in ALWAYS_ALLOWED_FEATURES:
            return True
        return feat in self.list_features(edition)

    def require_feature(self, feature: str, edition: Edition | str | None) -> None:
        if not self.is_enabled(feature, edition):
            ed = edition if isinstance(edition, Edition) else Edition.parse(edition)
            raise PermissionError(f"Feature '{feature}' requires a higher edition than '{ed.value}'.")
