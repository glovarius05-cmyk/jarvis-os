"""Unified Backup, Restore, Verification, and Schema Migration History Manager."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from app import APP_VERSION
from app.brain import calc_rows
from app.brain.voice_rows import CALC_NAME

BACKUP_SCHEMA_VERSION = 1
_ENC_MAGIC = b"JBACKUP1"
_ROWS_DB = "voice_rows.sqlite3"
_ROWS_SIDECARS = tuple(_ROWS_DB + suffix for suffix in ("-wal", "-shm", "-journal"))
_SQLITE_SUFFIXES = (".db", ".sqlite3", ".sqlite")
_STATE_CONFIG_FILES = (
    "settings.json",
    "kanban_config.json",
    "schema_migrations.json",
    ".secret_key",
    ".secret_key.prev",
    ".hub_token",
    ".auth.json",
    ".sessions.json",
)


def _derive_fernet_key(passphrase: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=200_000,
    )
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _sqlite_online_backup(src_db: Path, dst_db: Path) -> None:
    """Create a transactionally consistent snapshot of a SQLite database (including WAL)."""
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(src_db, timeout=15.0)
    dst_conn = sqlite3.connect(dst_db, timeout=15.0)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()


def _snapshot_rows(state: Path, destination: Path | None = None) -> None:
    """Copy the journal and its exact Calc bytes together, or check an unpacked pair."""
    journal, book = state / _ROWS_DB, state / CALC_NAME
    if any(p.is_symlink() or (p.exists() and not p.is_file()) for p in (journal, book)):
        raise ValueError("Calc backup requires regular files")
    if not journal.exists():
        if book.exists():
            raise ValueError("Calc workbook has no journal")
        return

    # Verification opens only the private, unpacked snapshot, never its WAL.
    mode = "mode=rw" if destination else "mode=ro&immutable=1"
    try:
        with closing(sqlite3.connect(f"{journal.as_uri()}?{mode}", uri=True, timeout=15)) as db:
            if destination:
                # Same lock as voice_rows.transaction. The writer replaces the ODS
                # before committing its SHA. Do not snapshot between those events.
                db.execute("BEGIN IMMEDIATE")
                # Use a separate reader: backup() on the reserving writer would block.
                _sqlite_online_backup(journal, destination / _ROWS_DB)
            data = calc_rows.read_book(db, state)
            if destination and data is not None:
                (destination / CALC_NAME).write_bytes(data)
                (destination / CALC_NAME).chmod(0o600)
    except (sqlite3.Error, calc_rows.CalcConflict) as exc:
        raise ValueError("Cannot verify Calc workbook against its journal; check the pair before retrying") from exc


def _restore_rows(source: Path, target: Path) -> None:
    """Install a verified pair on a clean host without overwriting a live journal."""
    if not (source / _ROWS_DB).is_file():
        return
    if any(os.path.lexists(target / name) for name in (_ROWS_DB, CALC_NAME, *_ROWS_SIDECARS)):
        raise ValueError("Calc restore requires a clean state directory without a workbook or journal")

    # Copy to the destination filesystem first, then publish complete files only.
    # link() fails if a concurrent process has created either name. The journal
    # is published last: until then no writer can validate the new workbook.
    with tempfile.TemporaryDirectory(dir=target) as tmp:
        staged = Path(tmp)
        for name in (CALC_NAME, _ROWS_DB):
            if (source / name).is_file():
                shutil.copyfile(source / name, staged / name)
                (staged / name).chmod(0o600)
        if (staged / CALC_NAME).is_file():
            os.link(staged / CALC_NAME, target / CALC_NAME)
        try:
            os.link(staged / _ROWS_DB, target / _ROWS_DB)
        except OSError:
            book = target / CALC_NAME
            if (staged / CALC_NAME).is_file() and book.is_file() and book.samefile(staged / CALC_NAME):
                book.unlink()
            raise


class BackupManager:
    """Manages consistent WAL-safe backups, encryption, manifest checksums, retention, and clean restore."""

    def __init__(
        self,
        *,
        state_dir: Path,
        brains_dir: Path,
        backups_dir: Path | None = None,
    ) -> None:
        self._state_dir = state_dir.resolve()
        self._brains_dir = brains_dir.resolve()
        self._backups_dir = (backups_dir or (self._state_dir / "backups")).resolve()
        self._migrations_path = self._state_dir / "schema_migrations.json"

    def get_migration_history(self) -> list[dict[str, Any]]:
        if not self._migrations_path.exists():
            return [{"version": BACKUP_SCHEMA_VERSION, "description": "initial-v1", "applied_at": 0.0}]
        try:
            data = json.loads(self._migrations_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def record_migration(self, version: int, description: str) -> list[dict[str, Any]]:
        history = self.get_migration_history()
        history.append(
            {
                "version": int(version),
                "description": description,
                "applied_at": round(time.time(), 3),
            }
        )
        self._state_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._migrations_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self._migrations_path)
        return history

    def create_backup(
        self,
        *,
        passphrase: str = "",
        keep_last: int | None = None,
    ) -> dict[str, Any]:
        """Create a consistent backup archive of SQLite DBs, vaults, Git metadata, settings, and keys."""
        self._backups_dir.mkdir(parents=True, exist_ok=True)
        backup_id = f"bkp_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        created_at = time.time()

        with tempfile.TemporaryDirectory(prefix="jarvis_bkp_") as tmp_str:
            stage = Path(tmp_str)
            stage_state = stage / "state"
            stage_brains = stage / "brains"
            stage_state.mkdir(parents=True, exist_ok=True)
            stage_brains.mkdir(parents=True, exist_ok=True)

            # 1. Consistent SQLite Online Backup for all state DBs (handles active WAL safely)
            if self._state_dir.is_dir():
                _snapshot_rows(self._state_dir, stage_state)
                for item in sorted(self._state_dir.iterdir()):
                    if item.name == _ROWS_DB:
                        continue
                    if item.is_file() and item.suffix.lower() in _SQLITE_SUFFIXES:
                        _sqlite_online_backup(item, stage_state / item.name)
                # 2. Settings, config, migration history, and encryption keys
                for cfg_name in _STATE_CONFIG_FILES:
                    src_cfg = self._state_dir / cfg_name
                    if src_cfg.is_file():
                        shutil.copy2(src_cfg, stage_state / cfg_name)

            # 3. Obsidian vaults & Git metadata
            if self._brains_dir.is_dir():
                shutil.copytree(self._brains_dir, stage_brains, dirs_exist_ok=True)

            # 4. Build manifest with SHA-256 checksums for every file
            file_entries: list[dict[str, Any]] = []
            for path in sorted(stage.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(stage).as_posix()
                file_entries.append(
                    {
                        "path": rel,
                        "size": path.stat().st_size,
                        "sha256": _sha256_file(path),
                    }
                )

            manifest = {
                "backup_id": backup_id,
                "created_at": round(created_at, 3),
                "app_version": APP_VERSION,
                "schema_version": BACKUP_SCHEMA_VERSION,
                "migration_history": self.get_migration_history(),
                "encrypted": bool(passphrase),
                "files": file_entries,
            }
            (stage / "manifest.json").write_text(
                json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

            # 5. Package as tar.gz (and encrypt if passphrase provided)
            tar_buf = io.BytesIO()
            with tarfile.open(fileobj=tar_buf, mode="w:gz") as tf:
                for p in sorted(stage.rglob("*")):
                    tf.add(p, arcname=p.relative_to(stage).as_posix(), recursive=False)
            raw_bytes = tar_buf.getvalue()

            if passphrase:
                salt = os.urandom(16)
                fkey = _derive_fernet_key(passphrase, salt)
                encrypted_payload = Fernet(fkey).encrypt(raw_bytes)
                out_path = self._backups_dir / f"{backup_id}.tar.gz.enc"
                out_path.write_bytes(_ENC_MAGIC + salt + encrypted_payload)
            else:
                out_path = self._backups_dir / f"{backup_id}.tar.gz"
                out_path.write_bytes(raw_bytes)

            try:
                os.chmod(out_path, 0o600)
            except OSError:
                pass

        if keep_last is not None and keep_last > 0:
            self.prune_backups(keep_last=keep_last)

        return {
            "ok": True,
            "backup_id": backup_id,
            "path": str(out_path),
            "size_bytes": out_path.stat().st_size,
            "encrypted": bool(passphrase),
            "file_count": len(file_entries),
            "schema_version": BACKUP_SCHEMA_VERSION,
            "created_at": round(created_at, 3),
        }

    def _unpack_and_verify(
        self,
        archive_path: Path,
        dest_dir: Path,
        *,
        passphrase: str = "",
    ) -> dict[str, Any]:
        if not archive_path.is_file():
            raise FileNotFoundError(f"Backup archive not found: {archive_path}")

        raw = archive_path.read_bytes()
        if raw.startswith(_ENC_MAGIC):
            if not passphrase:
                raise ValueError("Passphrase is required to decrypt backup archive")
            salt = raw[len(_ENC_MAGIC) : len(_ENC_MAGIC) + 16]
            token = raw[len(_ENC_MAGIC) + 16 :]
            fkey = _derive_fernet_key(passphrase, salt)
            try:
                raw = Fernet(fkey).decrypt(token)
            except InvalidToken as exc:
                raise ValueError("Invalid passphrase or corrupted encrypted backup") from exc

        tar_buf = io.BytesIO(raw)
        with tarfile.open(fileobj=tar_buf, mode="r:gz") as tf:
            for member in tf.getmembers():
                mpath = Path(member.name)
                if mpath.is_absolute() or ".." in mpath.parts:
                    raise ValueError(f"Unsafe path in backup archive: {member.name}")
                if member.issym() or member.islnk():
                    raise ValueError(f"Symlinks are not allowed in backup archive: {member.name}")
                if not (member.isfile() or member.isdir()):
                    raise ValueError(f"Unsupported file type in backup archive: {member.name}")
            tf.extractall(dest_dir, filter="data")

        manifest_path = dest_dir / "manifest.json"
        if not manifest_path.is_file():
            raise ValueError("Backup archive is missing manifest.json")

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for entry in manifest.get("files", []):
            rel = str(entry["path"])
            expected_hash = str(entry["sha256"])
            target = (dest_dir / rel).resolve()
            target.relative_to(dest_dir.resolve())
            if not target.is_file():
                raise ValueError(f"Missing file in backup: {rel}")
            actual_hash = _sha256_file(target)
            if actual_hash != expected_hash:
                raise ValueError(f"Checksum mismatch for {rel}")
        state = dest_dir / "state"
        listed = {entry["path"] for entry in manifest.get("files", [])}
        for name in (_ROWS_DB, CALC_NAME):
            if (state / name).exists() and f"state/{name}" not in listed:
                raise ValueError("Unlisted Calc file in backup")
        if any((state / name).exists() for name in _ROWS_SIDECARS):
            raise ValueError("Unexpected Calc journal sidecar in backup")
        _snapshot_rows(state)
        return manifest

    def validate_backup(self, archive_path: Path | str, *, passphrase: str = "") -> dict[str, Any]:
        """Verify backup decryption, manifest structure, and SHA-256 checksums without modifying state."""
        return self.restore_backup(archive_path, passphrase=passphrase, dry_run=True)

    def restore_backup(
        self,
        archive_path: Path | str,
        *,
        target_state_dir: Path | None = None,
        target_brains_dir: Path | None = None,
        passphrase: str = "",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Validate and optionally restore a backup archive into target state & brains directories."""
        src_archive = Path(archive_path).resolve()
        dst_state = (target_state_dir or self._state_dir).resolve()
        dst_brains = (target_brains_dir or self._brains_dir).resolve()

        with tempfile.TemporaryDirectory(prefix="jarvis_restore_") as tmp_str:
            stage = Path(tmp_str)
            manifest = self._unpack_and_verify(src_archive, stage, passphrase=passphrase)
            files_checked = len(manifest.get("files", []))

            if dry_run:
                return {
                    "ok": True,
                    "dry_run": True,
                    "backup_id": manifest.get("backup_id", ""),
                    "schema_version": manifest.get("schema_version", 1),
                    "files_checked": files_checked,
                    "manifest": manifest,
                }

            src_state = stage / "state"
            src_brains = stage / "brains"
            dst_state.mkdir(parents=True, exist_ok=True)
            _restore_rows(src_state, dst_state)
            dst_brains.mkdir(parents=True, exist_ok=True)

            if src_state.is_dir():
                for item in src_state.iterdir():
                    if item.name in (_ROWS_DB, CALC_NAME):
                        continue
                    target = dst_state / item.name
                    if item.is_file():
                        if item.suffix.lower() in _SQLITE_SUFFIXES:
                            _sqlite_online_backup(item, target)
                        else:
                            shutil.copy2(item, target)
                        if item.name in {".secret_key", ".secret_key.prev", ".auth.json", ".sessions.json", ".hub_token"}:
                            try:
                                os.chmod(target, 0o600)
                            except OSError:
                                pass

            if src_brains.is_dir():
                shutil.copytree(src_brains, dst_brains, dirs_exist_ok=True)

            return {
                "ok": True,
                "dry_run": False,
                "backup_id": manifest.get("backup_id", ""),
                "schema_version": manifest.get("schema_version", 1),
                "files_restored": files_checked,
                "target_state_dir": str(dst_state),
                "target_brains_dir": str(dst_brains),
            }

    def list_backups(self) -> list[dict[str, Any]]:
        if not self._backups_dir.is_dir():
            return []
        out: list[dict[str, Any]] = []
        files = sorted(
            [
                p
                for p in self._backups_dir.iterdir()
                if p.is_file() and (p.name.endswith(".tar.gz") or p.name.endswith(".tar.gz.enc"))
            ],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for p in files:
            st = p.stat()
            out.append(
                {
                    "name": p.name,
                    "path": str(p),
                    "size_bytes": st.st_size,
                    "encrypted": p.name.endswith(".enc"),
                    "modified_at": round(st.st_mtime, 3),
                }
            )
        return out

    def prune_backups(self, *, keep_last: int = 7) -> int:
        keep = max(1, int(keep_last))
        items = self.list_backups()
        removed = 0
        for item in items[keep:]:
            try:
                Path(item["path"]).unlink(missing_ok=True)
                removed += 1
            except OSError:
                continue
        return removed
