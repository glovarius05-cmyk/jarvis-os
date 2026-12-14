"""Saved filters per workspace. The database stores conditions, never note bodies."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from app.brain.note_tags import normalized

MAX_COLLECTIONS = 30


class CollectionConflict(ValueError):
    pass


class NoteCollections:
    def __init__(self, state_dir: Path):
        self.path = state_dir / "note-collections.db"

    def list(self, brain: str) -> list[dict]:
        if not self.path.is_file():
            return []
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'note_collections'").fetchone():
                return []
            records = db.execute(
                "SELECT id, name, filters FROM note_collections WHERE brain = ? ORDER BY name_key", (brain,),
            ).fetchall()
        return [{"id": id_, "name": name, **json.loads(filters)} for id_, name, filters in records]

    def create(self, brain: str, name: str, filters: dict) -> dict:
        id_ = uuid4().hex
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS note_collections (
                brain TEXT NOT NULL, id TEXT NOT NULL PRIMARY KEY,
                name TEXT NOT NULL, name_key TEXT NOT NULL, filters TEXT NOT NULL,
                UNIQUE(brain, name_key)
            )""")
            if db.execute("SELECT COUNT(*) FROM note_collections WHERE brain = ?", (brain,)).fetchone()[0] >= MAX_COLLECTIONS:
                raise CollectionConflict("Too many saved collections")
            try:
                db.execute("INSERT INTO note_collections VALUES (?, ?, ?, ?, ?)",
                           (brain, id_, name, normalized(name), json.dumps(filters, ensure_ascii=False)))
            except sqlite3.IntegrityError as exc:
                raise CollectionConflict("A collection already uses that name") from exc
        return {"id": id_, "name": name, **filters}

    def remove(self, brain: str, id_: str) -> bool:
        if not self.path.is_file():
            return False
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            return db.execute("DELETE FROM note_collections WHERE brain = ? AND id = ?", (brain, id_)).rowcount == 1
