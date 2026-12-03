"""Contract & security hardening tests for PR-07: Dockerfile, docker-compose.yml, .dockerignore, Caddyfile."""

from __future__ import annotations

from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parent.parent


def test_dockerfile_hardening() -> None:
    content = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "USER jarvis" in content
    assert "HEALTHCHECK" in content
    assert "STOPSIGNAL SIGTERM" in content
    assert '"--workers", "1"' in content
    assert "--timeout-graceful-shutdown" in content
    assert "JARVIS_ENV=production" in content
    assert "chown -R jarvis:jarvis" in content


def test_dockerignore_excludes_sensitive_and_bloat_paths() -> None:
    lines = {line.strip() for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines() if line.strip()}
    for required in (".git", ".venv", ".env", "state/", "brains/", "*.sqlite3", "dashboard/node_modules", "mobile/"):
        assert required in lines


def test_docker_compose_hardening_and_volume_preservation() -> None:
    cfg = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    svc = cfg["services"]["jarvis"]

    assert svc.get("privileged") is not True
    assert "ALL" in svc.get("cap_drop", [])
    assert "no-new-privileges:true" in svc.get("security_opt", [])
    assert int(svc.get("pids_limit", 0)) > 0
    assert "healthcheck" in svc
    assert svc["ports"] == ["127.0.0.1:${JARVIS_HOST_PORT:-7777}:7777"]

    vols = svc.get("volumes", [])
    assert "jarvis_state:/data/state" in vols
    assert "jarvis_brains:/brains" in vols
    assert not any("docker.sock" in str(v) for v in vols)

    assert "jarvis_state" in cfg["volumes"]
    assert "jarvis_brains" in cfg["volumes"]

    proxy = cfg["services"]["proxy"]
    assert "production" in proxy.get("profiles", [])
    assert (ROOT / "deploy" / "Caddyfile").is_file()
