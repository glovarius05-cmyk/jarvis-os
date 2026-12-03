"""Scheduled WAL-safe backup runner for Jarvis OS (for cron or systemd timers)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from app.config import AppPaths
from app.runtime.backup import BackupManager


def main() -> int:
    """Create a backup using AppPaths.from_env() and print a JSON summary."""
    paths = AppPaths.from_env()
    passphrase = os.getenv("JARVIS_BACKUP_PASSPHRASE", "").strip()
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
    print(
        json.dumps(
            {
                "ok": True,
                "backup_id": result.get("backup_id"),
                "encrypted": bool(passphrase),
                "size_bytes": result.get("size_bytes"),
                "path": result.get("path"),
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
