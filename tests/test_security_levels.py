"""Tests for PR-05 Unified Security Gateway L0-L5 SecurityLevel adapter."""

from __future__ import annotations

from app.hub.permissions import PermLevel, SecurityLevel


def test_security_level_l0_to_l5_mapping_and_adapter() -> None:
    assert SecurityLevel.parse("l0") == SecurityLevel.L0_OBSERVE
    assert SecurityLevel.parse("draft") == SecurityLevel.L1_DRAFT
    assert SecurityLevel.parse("safe") == SecurityLevel.L2_INTERNAL_WRITE
    assert SecurityLevel.parse("full") == SecurityLevel.L3_EXTERNAL_WRITE
    assert SecurityLevel.parse("sensitive") == SecurityLevel.L4_CRITICAL
    assert SecurityLevel.parse("administrator") == SecurityLevel.L5_ADMINISTRATOR

    assert SecurityLevel.L0_OBSERVE.to_perm_level() == PermLevel.READONLY
    assert SecurityLevel.L1_DRAFT.to_perm_level() == PermLevel.SAFE
    assert SecurityLevel.L2_INTERNAL_WRITE.to_perm_level() == PermLevel.SAFE
    assert SecurityLevel.L3_EXTERNAL_WRITE.to_perm_level() == PermLevel.FULL
    assert SecurityLevel.L4_CRITICAL.to_perm_level() == PermLevel.FULL
    assert SecurityLevel.L5_ADMINISTRATOR.to_perm_level() == PermLevel.FULL

    assert SecurityLevel.L3_EXTERNAL_WRITE.requires_approval() is False
    assert SecurityLevel.L4_CRITICAL.requires_approval() is True
    assert SecurityLevel.L5_ADMINISTRATOR.requires_approval() is True
