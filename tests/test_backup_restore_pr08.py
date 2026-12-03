"""Tests for PR-08: Consistent WAL Backup, Encryption, Checksums, Dry-Run, Retention, and Clean-Install Restore."""

from __future__ import annotations

import io
import tarfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.container import AppContainer
from app.main import create_app


def test_encrypted_backup_and_clean_install_restore(tmp_path: Path) -> None:
    src_state = tmp_path / "src_state"
    src_brains = tmp_path / "src_brains"
    ctr = AppContainer.build(state_dir=src_state, brains_dir=src_brains, force_login=False)

    # Populate SQLite WAL DBs, encrypted settings, and Obsidian vault note
    sess = ctr.sessions.create_session(brain="Brain Default", title="Backup Test Session")
    ctr.sessions.add_message(sess.id, "user", "Important architectural note")
    task = ctr.kanban.create_task(brain="Brain Default", title="Backup Task")
    ctr.vaults.write_text("Brain Default", "wiki/backup-note.md", "# Backup Note\nVerified content.\n")
    ctr.settings.update({"openai_api_key": "sk-backup-secret-1234567890"})
    ctr.backup.record_migration(1, "pr08-test-migration")

    res = ctr.backup.create_backup(passphrase="MyStrongBackupPass!")
    assert res["ok"] is True
    assert res["encrypted"] is True
    archive = Path(res["path"])
    assert archive.is_file()

    # Wrong passphrase must fail
    with pytest.raises(ValueError, match="passphrase"):
        ctr.backup.validate_backup(archive, passphrase="WrongPassword")

    # Dry-run validates without touching clean target directories
    clean_state = tmp_path / "clean_state"
    clean_brains = tmp_path / "clean_brains"
    dry = ctr.backup.restore_backup(
        archive,
        target_state_dir=clean_state,
        target_brains_dir=clean_brains,
        passphrase="MyStrongBackupPass!",
        dry_run=True,
    )
    assert dry["ok"] is True
    assert dry["dry_run"] is True
    assert not clean_state.exists()

    # Real restore into a separate clean installation
    restored = ctr.backup.restore_backup(
        archive,
        target_state_dir=clean_state,
        target_brains_dir=clean_brains,
        passphrase="MyStrongBackupPass!",
        dry_run=False,
    )
    assert restored["ok"] is True
    assert restored["dry_run"] is False

    # Boot a fresh AppContainer on the restored clean directories
    ctr2 = AppContainer.build(state_dir=clean_state, brains_dir=clean_brains, force_login=False)
    assert ctr2.sessions.get_session(sess.id) is not None
    msgs = ctr2.sessions.list_messages(sess.id)
    assert any("Important architectural note" in m.content for m in msgs)
    assert ctr2.kanban.get_task(task.id) is not None
    assert "Verified content." in ctr2.vaults.read_text("Brain Default", "wiki/backup-note.md")
    assert ctr2.settings.load()["openai_api_key"] == "sk-backup-secret-1234567890"
    assert any(m["description"] == "pr08-test-migration" for m in ctr2.backup.get_migration_history())


def test_backup_checksum_tamper_detection_and_retention(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    ctr.settings.update({"active_brain": "Brain Default"})
    b1 = ctr.backup.create_backup()
    b2 = ctr.backup.create_backup()
    b3 = ctr.backup.create_backup(keep_last=2)
    assert len(ctr.backup.list_backups()) == 2
    assert not Path(b1["path"]).exists()
    assert Path(b2["path"]).exists()
    assert Path(b3["path"]).exists()

    # Tamper with a file inside unencrypted archive b3 -> must fail checksum check
    tampered = tmp_path / "tampered.tar.gz"
    with tarfile.open(b3["path"], "r:gz") as src_tf, tarfile.open(tampered, "w:gz") as dst_tf:
        for member in src_tf.getmembers():
            f = src_tf.extractfile(member)
            data = f.read() if f else b""
            if member.name.endswith("settings.json"):
                data = b'{"tampered": true}\n'
                member.size = len(data)
            dst_tf.addfile(member, io.BytesIO(data))

    with pytest.raises(ValueError, match="Checksum mismatch"):
        ctr.backup.validate_backup(tampered)


def test_backup_rest_routes(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    app = create_app(ctr, enable_scheduler=False)
    with TestClient(app) as client:
        r_create = client.post("/api/system/backup", json={"passphrase": "", "keep_last": 5})
        assert r_create.status_code == 200
        created = r_create.json()
        assert created["ok"] is True

        r_list = client.get("/api/system/backups")
        assert r_list.status_code == 200
        backups = r_list.json()["backups"]
        assert len(backups) == 1

        r_dry = client.post(
            "/api/system/restore",
            json={"archive_name": backups[0]["name"], "dry_run": True},
        )
        assert r_dry.status_code == 200
        assert r_dry.json()["dry_run"] is True
