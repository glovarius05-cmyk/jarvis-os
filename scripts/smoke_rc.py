"""Automated v1.0.0-rc.1 smoke verification suite (can run against an isolated temp AppContainer or live URL)."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.container import AppContainer
from app.main import create_app


def run_local_smoke() -> dict[str, bool]:
    """Run end-to-end RC smoke checks on a clean temporary installation under production profile."""
    prev_env = os.environ.get("JARVIS_ENV")
    os.environ["JARVIS_ENV"] = "production"
    try:
        with tempfile.TemporaryDirectory(prefix="jarvis_rc_smoke_") as tmp_str:
            tmp = Path(tmp_str)
            ctr = AppContainer.build(
                state_dir=tmp / "state",
                brains_dir=tmp / "brains",
            )
            assert ctr.auth.login_required() is True
            token = ctr.auth.setup_admin("owner", "SmokePass123!")

            app = create_app(ctr, enable_scheduler=False)
            headers = {"Authorization": f"Bearer {token}"}
            with TestClient(app) as client:
                assert client.get("/health").status_code == 200
                assert client.get("/ready").status_code == 200
                assert client.get("/api/system/diagnostics").status_code == 401

                diag = client.get("/api/system/diagnostics", headers=headers)
                assert diag.status_code == 200 and diag.json()["ok"] is True

                # Unisolated shell blocked in production
                term = client.post(
                    "/api/terminal/exec",
                    json={"command": "echo test"},
                    headers=headers,
                )
                assert term.status_code == 403

                # Encrypted backup + dry-run restore
                bkp = client.post(
                    "/api/system/backup",
                    json={"passphrase": "SmokeBackupPass!", "keep_last": 3},
                    headers=headers,
                )
                assert bkp.status_code == 200 and bkp.json()["encrypted"] is True
                archive_name = Path(bkp.json()["path"]).name

                dry = client.post(
                    "/api/system/restore",
                    json={"archive_name": archive_name, "passphrase": "SmokeBackupPass!", "dry_run": True},
                    headers=headers,
                )
                assert dry.status_code == 200 and dry.json()["dry_run"] is True

                # Approval history endpoint
                hist = client.get("/api/hub/approvals/history", headers=headers)
                assert hist.status_code == 200 and hist.json()["ok"] is True

        return {"smoke_passed": True}
    finally:
        if prev_env is None:
            os.environ.pop("JARVIS_ENV", None)
        else:
            os.environ["JARVIS_ENV"] = prev_env


if __name__ == "__main__":
    print(run_local_smoke())
