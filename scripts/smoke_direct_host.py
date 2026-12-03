"""Direct-host (non-Docker) production smoke test for CI and clean-host verification."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.container import AppContainer
from app.integrations.models import AccountStatus, AuthType, ConnectedAccount
from app.main import create_app
from app.runtime.backup import BackupManager


def run_direct_host_smoke() -> dict[str, object]:
    """Verify production profile, /health & /ready, auth, direct Gmail integration, and encrypted backup/restore."""
    prev_env = os.environ.get("JARVIS_ENV")
    os.environ["JARVIS_ENV"] = "production"
    try:
        with tempfile.TemporaryDirectory(prefix="jarvis_direct_smoke_") as tmp_str:
            tmp = Path(tmp_str)
            state_dir = tmp / "state"
            brains_dir = tmp / "brains"
            backup_dir = tmp / "backups"

            def _mock_handler(request: httpx.Request) -> httpx.Response:
                u = str(request.url)
                if "oauth2.googleapis.com/token" in u:
                    return httpx.Response(
                        200,
                        json={"access_token": "test", "expires_in": 3600, "token_type": "Bearer"},  # gitleaks:allow
                    )
                if "gmail.googleapis.com/gmail/v1/users/me/messages" in u:
                    return httpx.Response(200, json={"messages": [], "resultSizeEstimate": 0})
                return httpx.Response(404, json={"error": "unexpected_url", "url": u})

            transport = httpx.MockTransport(_mock_handler)
            ctr = AppContainer.build(state_dir=state_dir, brains_dir=brains_dir)
            ctr.integrations._http_transport = transport
            ctr.integrations.oauth._http_transport = transport
            gmail_prov = ctr.integrations.registry.get_provider("gmail")
            assert gmail_prov is not None
            gmail_prov._http_transport = transport

            assert ctr.auth.login_required() is True
            token = ctr.auth.setup_admin("owner", "DirectHostPass123!")
            headers = {"Authorization": f"Bearer {token}"}

            # Seed a vault note so backup/restore verifies vault data too
            ctr.vaults.write_text_safe("Brain Default", "wiki/projects/Jarvis OS.md", "# Jarvis OS\n")

            app = create_app(ctr, enable_scheduler=False)
            with TestClient(app) as client:
                r_health = client.get("/health")
                assert r_health.status_code == 200 and r_health.json()["status"] == "ok"

                r_ready = client.get("/ready")
                assert r_ready.status_code == 200 and r_ready.json()["status"] == "ready"

                # Unauthenticated protected endpoint must return 401
                assert client.get("/api/system/diagnostics").status_code == 401
                assert client.get("/api/integrations/accounts").status_code == 401

                # Authenticated diagnostics succeeds
                assert client.get("/api/system/diagnostics", headers=headers).status_code == 200

                # Terminal exec remains blocked in production without isolated sandbox
                r_term = client.post("/api/terminal/exec", json={"command": "echo hi"}, headers=headers)
                assert r_term.status_code == 403

            # Seed direct Gmail account with expired token and execute READ action (no Composio)
            acc = ConnectedAccount(
                id="acc_smoke_gmail",
                provider_id="gmail",
                account_name="Primary",
                account_identifier="owner@example.com",
                status=AccountStatus.CONNECTED,
                scopes=["https://www.googleapis.com/auth/gmail.readonly"],
                created_at=time.time(),
                updated_at=time.time(),
                last_verified_at=time.time(),
            )
            ctr.integrations.storage.save_account(acc)
            ctr.integrations.storage.save_credentials(
                acc.id,
                access_token="expired_tok",
                refresh_token="ref_tok_abc",
                expires_at=time.time() - 60,
            )
            ctr.settings.update(
                {
                    "integrations": {
                        "google": {"client_id": "cid", "client_secret": "csec"},
                    }
                }
            )
            gmail_res = asyncio.run(
                ctr.integrations.executor.execute_structured(
                    "gmail_search_messages",
                    {"query": "in:inbox"},
                    account_id=acc.id,
                )
            )
            assert gmail_res.status == "success", gmail_res

            # Run encrypted backup via backup_cron.py with --require-encryption
            env = dict(os.environ)
            env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "backend")
            env["JARVIS_STATE_DIR"] = str(state_dir)
            env["JARVIS_BRAINS_DIR"] = str(brains_dir)
            env["JARVIS_BACKUPS_DIR"] = str(backup_dir)
            env["JARVIS_BACKUP_PASSPHRASE"] = "SmokeBackupSecret123!"
            proc = subprocess.run(
                [sys.executable, str(Path(__file__).resolve().parent / "backup_cron.py"), "--require-encryption"],
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            bkp_out = json.loads(proc.stdout.strip())
            assert bkp_out["ok"] is True and bkp_out["encrypted"] is True
            archive_path = Path(bkp_out["path"])
            assert archive_path.is_file()

            # Restore into a separate clean directory
            restore_state = tmp / "restored" / "state"
            restore_brains = tmp / "restored" / "brains"
            restore_mgr = BackupManager(state_dir=restore_state, brains_dir=restore_brains, backups_dir=backup_dir)
            dry = restore_mgr.restore_backup(archive_path, passphrase="SmokeBackupSecret123!", dry_run=True)
            assert dry["ok"] is True
            full = restore_mgr.restore_backup(archive_path, passphrase="SmokeBackupSecret123!", dry_run=False)
            assert full["ok"] is True
            assert (restore_brains / "Brain Default" / "wiki" / "projects" / "Jarvis OS.md").is_file()
            assert (restore_state / "integrations.sqlite3").is_file()

            return {"direct_host_smoke_passed": True, "backup_id": bkp_out["backup_id"]}
    finally:
        if prev_env is None:
            os.environ.pop("JARVIS_ENV", None)
        else:
            os.environ["JARVIS_ENV"] = prev_env


if __name__ == "__main__":
    print(json.dumps(run_direct_host_smoke()))
