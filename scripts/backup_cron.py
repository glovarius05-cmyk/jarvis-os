"""Scheduled WAL-safe encrypted backup runner for Jarvis OS (for cron or systemd timers)."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from app.config import AppPaths
from app.runtime.backup import BackupManager


def main(argv: list[str] | None = None) -> int:
    """Create an encrypted backup using AppPaths.from_env(), replicate off-host if configured, and print JSON."""
    parser = argparse.ArgumentParser(description="Jarvis OS scheduled backup runner")
    parser.add_argument(
        "--require-encryption",
        action="store_true",
        default=os.getenv("JARVIS_BACKUP_REQUIRE_ENCRYPTION", "").strip() == "1",
        help="Fail with exit code 1 if JARVIS_BACKUP_PASSPHRASE is empty.",
    )
    args = parser.parse_args(argv)

    passphrase = os.getenv("JARVIS_BACKUP_PASSPHRASE", "").strip()
    if args.require_encryption and not passphrase:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "JARVIS_BACKUP_PASSPHRASE is required for scheduled encrypted backups.",
                }
            ),
            file=sys.stderr,
        )
        return 1

    try:
        paths = AppPaths.from_env()
        keep_last_raw = os.getenv("JARVIS_BACKUP_KEEP_LAST", "7").strip()
        keep_last = int(keep_last_raw) if keep_last_raw else 7

        backups_dir_env = os.getenv("JARVIS_BACKUPS_DIR", "").strip()
        backups_dir = Path(backups_dir_env).expanduser().resolve() if backups_dir_env else None

        manager = BackupManager(
            state_dir=paths.state_dir,
            brains_dir=paths.brains_dir,
            backups_dir=backups_dir,
        )
        result = manager.create_backup(passphrase=passphrase, keep_last=keep_last)
        archive_path = str(result.get("path") or "")
        backup_id = str(result.get("backup_id") or "")

        offhost_cmd = os.getenv("JARVIS_BACKUP_OFFHOST_CMD", "").strip()
        offhost_synced = False
        if offhost_cmd:
            env = dict(os.environ)
            env["JARVIS_BACKUP_FILE"] = archive_path
            env["JARVIS_BACKUP_ID"] = backup_id
            subprocess.run(["/bin/sh", "-c", offhost_cmd], env=env, check=True)
            offhost_synced = True

        print(
            json.dumps(
                {
                    "ok": True,
                    "backup_id": backup_id,
                    "encrypted": bool(passphrase),
                    "offhost_synced": offhost_synced,
                    "size_bytes": result.get("size_bytes"),
                    "path": archive_path,
                }
            )
        )
        return 0
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
