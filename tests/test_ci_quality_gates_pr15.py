"""Contract test validating PR-15 CI quality gates configuration."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def test_ci_workflow_has_all_required_quality_gates() -> None:
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    jobs = ci["jobs"]
    for required_job in (
        "backend-tests",
        "dashboard-build",
        "mobile-checks",
        "secret-scan",
        "docker-smoke-and-scan",
    ):
        assert required_job in jobs

    raw = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "actions/checkout@v4" in raw
    assert "actions/setup-python@v5" in raw
    assert "actions/setup-node@v4" in raw
    assert "actions/upload-artifact@v4" in raw
    assert "pip-audit" in raw
    assert "npm audit" in raw
    assert "gitleaks" in raw
    assert "trivy-action" in raw
    assert "sbom-action" in raw
