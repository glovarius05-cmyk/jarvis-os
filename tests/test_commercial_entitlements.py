"""Tests for PR-21 Commercial Entitlements."""

from __future__ import annotations

import pytest

from app.commercial.entitlements import Edition, EntitlementService


def test_commercial_entitlements_tiers_and_security_invariants() -> None:
    svc = EntitlementService()

    # Security and data_export are never gated
    for ed in Edition:
        assert svc.is_enabled("security", ed) is True
        assert svc.is_enabled("data_export", ed) is True
        assert svc.is_enabled("audit_log", ed) is True

    # Tier progression
    assert svc.is_enabled("voice_assistant", Edition.COMMUNITY) is False
    assert svc.is_enabled("voice_assistant", Edition.PERSONAL) is True
    assert svc.is_enabled("mcp_hub", Edition.PERSONAL) is False
    assert svc.is_enabled("mcp_hub", Edition.PROFESSIONAL) is True
    assert svc.is_enabled("budget_controller", Edition.BUSINESS) is True
    assert svc.is_enabled("tenant_isolation", Edition.BUSINESS) is False
    assert svc.is_enabled("tenant_isolation", Edition.ENTERPRISE) is True

    with pytest.raises(PermissionError):
        svc.require_feature("sso", "community")
