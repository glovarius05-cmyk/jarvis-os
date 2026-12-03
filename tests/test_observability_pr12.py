"""Tests for PR-12: Observability & Reliability (liveness/readiness/diagnostics, correlation IDs, redaction)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi.testclient import TestClient

from app.container import AppContainer
from app.main import create_app
from app.runtime.telemetry import log_structured, set_correlation_context


def test_readiness_returns_503_without_leaking_exceptions(tmp_path: Path, monkeypatch) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    app = create_app(ctr, enable_scheduler=False)

    def _boom(*args, **kwargs):
        raise RuntimeError("SENSITIVE_DB_PATH=/secret/db.sqlite3 password=123")

    monkeypatch.setattr(ctr.sessions, "list_sessions", _boom)

    with TestClient(app) as client:
        r_health = client.get("/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"
        assert "X-Request-ID" in r_health.headers

        r_ready = client.get("/ready")
        assert r_ready.status_code == 503
        body = r_ready.json()
        assert body["status"] == "degraded"
        assert body["checks"]["database"]["ok"] is False
        assert body["checks"]["database"]["error"] == "unavailable"
        assert "SENSITIVE_DB_PATH" not in r_ready.text
        assert "password=123" not in r_ready.text


def test_diagnostics_requires_auth_when_login_enabled_and_returns_metrics(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=True,
    )
    token = ctr.auth.setup_admin("owner", "DiagSecret123!")
    ctr.kanban.create_task(brain="Brain Default", title="Queued Task")

    app = create_app(ctr, enable_scheduler=False)
    with TestClient(app) as client:
        assert client.get("/api/system/diagnostics").status_code == 401

        r = client.get(
            "/api/system/diagnostics",
            headers={"Authorization": f"Bearer {token}", "X-Request-ID": "req_custom_42"},
        )
        assert r.status_code == 200
        assert r.headers["X-Request-ID"] == "req_custom_42"
        data = r.json()
        assert data["ok"] is True
        assert data["queue"]["ready_depth"] == 1
        assert "events" in data
        assert "models" in data
        assert "budget" in data
        assert "backups" in data
        assert data["correlation"]["request_id"] == "req_custom_42"


def test_structured_logging_includes_correlation_and_redacts_secrets(caplog) -> None:
    set_correlation_context(request_id="req_1", operation_id="op_2", task_id="t_3")
    logger = logging.getLogger("jarvis.test.structured")
    with caplog.at_level(logging.INFO, logger="jarvis.test.structured"):
        log_structured(logger, "info", "tool.call", api_key="sk-secret-value", ok="yes")
    assert len(caplog.records) == 1
    parsed = json.loads(caplog.records[0].message)
    assert parsed["event"] == "tool.call"
    assert parsed["request_id"] == "req_1"
    assert parsed["operation_id"] == "op_2"
    assert parsed["task_id"] == "t_3"
    assert parsed["api_key"] == "[REDACTED]"
    assert parsed["ok"] == "yes"
