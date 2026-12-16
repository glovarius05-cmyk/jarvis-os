"""Synthetic Calc recovery: the workbook and its SQLite journal are one unit."""
from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import tarfile
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
from xml.etree import ElementTree as ET

import pytest
from app.brain import calc_rows
from app.brain.voice_rows import CALC_NAME, LABELS, transaction
from app.container import AppContainer
from app.main import create_app
from app.runtime.backup import BackupManager
from fastapi.testclient import TestClient

API = "/api/brain/rows/"
DB = "voice_rows.sqlite3"
PASSWORD = "only-a-synthetic-backup"


def _ticket(client, name):
    draft = {"draft_id": str(uuid.uuid4()), "target": {"kind": "calc"}, "columns": list(LABELS),
             "fields": {"client": name, "date": "15.12.2026", "amount": "300", "currency": "BYN"}}
    preview = client.post(API + "preview", json=draft).json()
    assert not preview["errors"] and preview["token"]
    return {**draft, "token": preview["token"], "confirmed": True}


def _confirm(client, ticket):
    return client.post(API + "confirm", json=ticket).json()["status"]


def _read(client):
    response = client.get(API + "calc.ods")
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        sheet = ET.fromstring(archive.read("content.xml"))
    return [list(row.itertext()) for row in sheet.iter(calc_rows.TABLE + "table-row")]


def test_encrypted_calc_restore_reboot_and_append_once(container, tmp_path):
    state = container.paths.state_dir
    with TestClient(create_app(container, enable_scheduler=False)) as source:
        first = _ticket(source, "Север")
        assert _confirm(source, first) == "saved"
        (state / "unrelated.ods").write_bytes(b"not a Jarvis workbook")
        created = source.post("/api/system/backup", json={"passphrase": PASSWORD}).json()
        assert created["encrypted"]
        archive = Path(created["path"])
        dry = source.post("/api/system/restore", json={
            "archive_name": archive.name, "dry_run": True, "passphrase": PASSWORD,
        }).json()
        files = {entry["path"] for entry in dry["manifest"]["files"]}
        assert {f"state/{DB}", f"state/{CALC_NAME}"} <= files
        assert "state/unrelated.ods" not in files
        # A later local edit must not affect the archived version.
        assert _confirm(source, _ticket(source, "После снимка")) == "saved"

    clean = tmp_path / "restored"
    target = BackupManager(state_dir=clean / "state", brains_dir=clean / "brains")
    assert target.restore_backup(archive, passphrase=PASSWORD)["ok"]
    restored = AppContainer.build(state_dir=clean / "state", brains_dir=clean / "brains", force_login=False)
    with TestClient(create_app(restored, enable_scheduler=False)) as client:
        assert _confirm(client, first) == "duplicate"
        expected = [list(LABELS.values()), ["Север", "2026-12-15", "300.00", "BYN"]]
        assert _read(client) == expected
        second = _ticket(client, "Юг")
        assert _confirm(client, second) == "saved"
        assert _confirm(client, second) == "duplicate"
        assert _read(client) == expected + [["Юг", "2026-12-15", "300.00", "BYN"]]


@pytest.mark.parametrize("wal", [False, True])
def test_snapshot_waits_for_writer_between_replace_and_commit(tmp_path, wal, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    manager = BackupManager(state_dir=state, brains_dir=tmp_path / "brains")
    waiting_for_lock = Event()
    original_connect = sqlite3.connect

    def traced_connect(*args, **kwargs):
        db = original_connect(*args, **kwargs)
        db.set_trace_callback(lambda sql: waiting_for_lock.set() if sql == "BEGIN IMMEDIATE" else None)
        return db

    with closing(sqlite3.connect(state / DB)) as keeper, ThreadPoolExecutor(1) as pool:
        if wal:
            assert keeper.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        with transaction(state) as db:
            calc_rows.append(db, state, list(LABELS), ["Север", "2026-12-15", 300.0, "BYN"])
        with transaction(state) as db:
            calc_rows.append(db, state, list(LABELS), ["Юг", "2026-12-16", 80.0, "BYN"])
            # ODS has already been replaced, but its journal entry is not committed.
            monkeypatch.setattr(sqlite3, "connect", traced_connect)
            task = pool.submit(manager.create_backup)
            assert waiting_for_lock.wait(5)
            assert not task.done()
        result = task.result(timeout=20)
    clean = tmp_path / "clean"
    manager.restore_backup(result["path"], target_state_dir=clean, target_brains_dir=tmp_path / "new-brains")
    with transaction(clean) as db:
        assert calc_rows.read_book(db, clean) == (state / CALC_NAME).read_bytes()


@pytest.mark.parametrize("damage", ["missing", "edited", "orphan", "symlink", "db_symlink"])
def test_invalid_pair_never_published_or_pruned(tmp_path, damage):
    state = tmp_path / "state"
    state.mkdir()
    manager = BackupManager(state_dir=state, brains_dir=tmp_path / "brains")
    with transaction(state) as db:
        calc_rows.append(db, state, list(LABELS), ["Север", "2026-12-15", 300.0, "BYN"])
    original = manager.create_backup()
    book = state / CALC_NAME
    if damage == "missing":
        book.unlink()
    elif damage == "edited":
        book.write_bytes(b"external edit")
    elif damage == "orphan":
        (state / DB).unlink()
    else:
        item = state / DB if damage == "db_symlink" else book
        item.symlink_to(item.rename(tmp_path / "outside"))
    with pytest.raises(ValueError, match="Calc"):
        manager.create_backup(keep_last=1)
    assert [item["path"] for item in manager.list_backups()] == [original["path"]]


def test_empty_journal_without_workbook_is_valid(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    with transaction(state):
        pass
    manager = BackupManager(state_dir=state, brains_dir=tmp_path / "brains")
    backup = manager.create_backup()
    verified = manager.validate_backup(backup["path"])
    assert [f["path"] for f in verified["manifest"]["files"]] == [f"state/{DB}"]
    assert not (state / CALC_NAME).exists()


@pytest.mark.parametrize("damage", ["old_archive", "wrong_digest", "unlisted"])
def test_inconsistent_archive_rejected_before_any_restore(tmp_path, damage):
    state = tmp_path / "state"
    state.mkdir()
    manager = BackupManager(state_dir=state, brains_dir=tmp_path / "brains")
    with transaction(state) as db:
        calc_rows.append(db, state, list(LABELS), ["Север", "2026-12-15", 300.0, "BYN"])
    backup = manager.create_backup()
    broken = tmp_path / "broken.tar.gz"
    # Build an archive which passes simple per-file manifest checksum verification.
    book_path = f"state/{CALC_NAME}"
    with tarfile.open(backup["path"]) as src, tarfile.open(broken, "w:gz") as dest:
        for member in src:
            if member.name == book_path and damage == "old_archive":
                continue
            file = src.extractfile(member)
            data = file.read() if file else b""
            if member.name == book_path and damage == "wrong_digest":
                data = b"bad"
            if member.name == "manifest.json":
                manifest = json.loads(data)
                if damage == "wrong_digest":
                    entry = next(f for f in manifest["files"] if f["path"] == book_path)
                    entry.update(size=3, sha256=hashlib.sha256(b"bad").hexdigest())
                else:
                    manifest["files"] = [f for f in manifest["files"] if f["path"] != book_path]
                data = json.dumps(manifest).encode()
            member.size = len(data)
            dest.addfile(member, io.BytesIO(data))
    target = tmp_path / "clean"
    for dry_run in (True, False):
        with pytest.raises(ValueError, match="Calc"):
            manager.restore_backup(broken, target_state_dir=target, target_brains_dir=tmp_path / "new-brains",
                                   dry_run=dry_run)
        assert not target.exists()


@pytest.mark.parametrize("existing", [CALC_NAME, DB, DB + "-wal"])
def test_existing_target_rejected_before_writing_even_unrelated_data(tmp_path, existing):
    state = tmp_path / "state"
    state.mkdir()
    (state / "settings.json").write_text('{"synthetic": true}')
    manager = BackupManager(state_dir=state, brains_dir=tmp_path / "brains")
    with transaction(state) as db:
        calc_rows.append(db, state, list(LABELS), ["Север", "2026-12-15", 300.0, "BYN"])
    backup = manager.create_backup()
    target = tmp_path / "existing"
    target.mkdir()
    (target / existing).write_bytes(b"do not overwrite")
    with pytest.raises(ValueError, match="clean state"):
        manager.restore_backup(backup["path"], target_state_dir=target, target_brains_dir=tmp_path / "new-brains")
    assert {f.name: f.read_bytes() for f in target.iterdir()} == {existing: b"do not overwrite"}
    assert not (tmp_path / "new-brains").exists()


def test_journal_created_during_restore_is_never_overwritten(tmp_path, monkeypatch):
    state, target = tmp_path / "source", tmp_path / "target"
    state.mkdir()
    with transaction(state) as db:
        calc_rows.append(db, state, list(LABELS), ["Север", "2026-12-15", 300.0, "BYN"])
    manager = BackupManager(state_dir=state, brains_dir=tmp_path / "brains")
    backup = manager.create_backup()
    link = os.link

    def competing_writer(src, dst):
        if dst == target / DB:
            dst.write_bytes(b"newer journal")
        link(src, dst)

    monkeypatch.setattr(os, "link", competing_writer)
    with pytest.raises(FileExistsError):
        manager.restore_backup(backup["path"], target_state_dir=target, target_brains_dir=tmp_path / "new-brains")
    assert {f.name: f.read_bytes() for f in target.iterdir()} == {DB: b"newer journal"}
