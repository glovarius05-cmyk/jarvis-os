from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_container
from app.api.routes.studio import router
from app.brain.vault import VaultManager


@pytest.fixture
def env(tmp_path):
    vaults = VaultManager(tmp_path)
    brain = "Brain Default"
    root = vaults.ensure_brain(brain, init_git=False).path
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(
        vaults=vaults, paths=SimpleNamespace(state_dir=tmp_path), settings=SimpleNamespace(load_public=lambda: {"active_brain": brain}),
    )
    with TestClient(app) as client:
        yield client, vaults, brain, root


def test_quick_note_replay_uses_same_markdown(env):
    client, vaults, brain, root = env
    spec = {"request_id": str(uuid4()), "content": "Маяк: Анна пришлёт смету в среду.\n- [ ] Ответить"}
    created = client.post("/api/brain/notes/quick", json=spec)
    assert created.status_code == 201, created.text
    path = created.json()["path"]
    assert client.post("/api/brain/notes/quick", json=spec).json()["path"] == path
    assert len(list((root / "wiki/notes").glob("*.md"))) == 1
    assert vaults.read_text(brain, path) == spec["content"]
    assert client.get("/api/brain/notes").json()["notes"][0]["title"].startswith("Маяк")
    assert client.post("/api/brain/notes/quick", json={**spec, "content": "  "}).status_code == 422
    vaults.write_text_safe(brain, path, "edited elsewhere")
    assert client.post("/api/brain/notes/quick", json=spec).status_code == 409
    assert vaults.read_text(brain, path) == "edited elsewhere"


def test_feed_pagination_creation_date_and_scope(env):
    client, vaults, brain, root = env
    with patch("app.brain.vault.time.time", return_value=100.0):
        old = vaults.create_personal_note(brain, "Older", "Old")
    with patch("app.brain.vault.time.time", return_value=200.0):
        recent = vaults.create_personal_note(brain, "New", "---\ntags: [sample]\n---\nNew body")
    vaults.write_text_safe(brain, old, "Edited later")
    vaults.write_text(brain, "wiki/audit.md", "Audit fixture")
    (root / "wiki/notes/shortcut.md").symlink_to(root / "wiki/audit.md")
    data = client.get("/api/brain/notes?limit=1").json()
    assert len(data["notes"]) == 1
    item = data["notes"][0]
    assert item["path"] == recent and item["title"] == "New" and item["created_at"] == 200
    assert item["preview"] == "New body" and item["tags"] == ["sample"] and item["status"] == "active"
    assert len(item["sha256"]) == 64
    assert data["next_offset"] == 1
    data = client.get("/api/brain/notes?limit=1&offset=1").json()
    assert data["notes"][0]["path"] == old and data["notes"][0]["created_at"] == 100
    assert data["next_offset"] is None
    assert client.get("/api/brain/notes?limit=100").status_code == 422


def test_local_search_and_obsidian_tag_filter(env):
    client, vaults, brain, root = env
    with patch("app.brain.vault.time.time", return_value=100.0):
        old = vaults.create_personal_note(brain, "Объект", """---
tags: [Проект/Маяк, встреча, 2026]
internal: not-for-search
---
Анна пришлёт смету. #ПРОЕКТ/МАЯК #2026
Проверить `#code` и ``#double``, ссылку [#link](https://x/#frag), [[#anchor]].
https://example.test/#url
```md
#hidden
```
""")
    with patch("app.brain.vault.time.time", return_value=200.0):
        recent = vaults.create_personal_note(brain, "Смета", "Другая запись #дела")
    vaults.write_text(brain, "wiki/audit.md", "Смета #проект/маяк")
    all_notes = client.get("/api/brain/notes", params={"q": "СМЕТ"}).json()
    assert [n["path"] for n in all_notes["notes"]] == [recent, old]
    assert all_notes["notes"][1]["tags"] == ["Проект/Маяк", "встреча"]
    combined = client.get("/api/brain/notes", params={"q": "смету АННА", "tag": "#проект"}).json()
    assert [n["path"] for n in combined["notes"]] == [old]
    assert client.get("/api/brain/notes", params={"q": "not-for-search"}).json()["notes"] == []
    assert client.get("/api/brain/notes", params={"tag": "code"}).json()["notes"] == []
    assert client.get("/api/brain/notes", params={"tag": "#2026"}).status_code == 422
    assert (root / old).read_text().startswith("---\ntags:")


def test_filter_before_paging_and_reading_long_notes(env):
    client, vaults, brain, _ = env
    first = vaults.create_personal_note(brain, "Earlier", "x" * 5000 + "\nтекст глубоко #рубрика")
    vaults.create_personal_note(brain, "Middle", "No match #другое")
    second = vaults.create_personal_note(brain, "Later", "текст #рубрика")
    params = {"q": "текст", "tag": "#РУБРИКА", "limit": 1}
    page = client.get("/api/brain/notes", params=params).json()
    assert [n["path"] for n in page["notes"]] == [second]
    assert page["next_offset"] == 1
    page = client.get("/api/brain/notes", params={**params, "offset": 1}).json()
    assert [n["path"] for n in page["notes"]] == [first]
    assert page["next_offset"] is None


def test_creation_calendar_half_open_and_combined_filters(env):
    client, vaults, brain, _ = env
    base = 1797120000
    def note(title, timestamp, content):
        with patch("app.brain.vault.time.time", return_value=timestamp):
            return vaults.create_personal_note(brain, title, content)
    earlier = note("Outside earlier", base - 1, "Смета #маяк")
    start = note("Start", base, "Смета #маяк")
    end = note("End", base + 86399.9, "Смета #маяк/встреча")
    note("Different tag", base + 200, "Смета #другое")
    note("Outside later", base + 86400, "Смета #маяк")
    vaults.write_text_safe(brain, earlier, "Изменённая смета #маяк")
    params = {"created_from": base, "created_before": base + 86400, "q": "смета", "tag": "маяк"}
    response = client.get("/api/brain/notes", params=params)
    assert response.status_code == 200
    assert [n["path"] for n in response.json()["notes"]] == [end, start]
    assert client.get("/api/brain/notes", params={"created_from": base}).status_code == 422
    assert client.get("/api/brain/notes", params={"created_from": base, "created_before": base}).status_code == 422


def test_obsidian_base_tracks_only_personal_notes_and_sorts_creation_date():
    from pathlib import Path
    import yaml

    path = Path(__file__).resolve().parents[1] / "docs/obsidian/Личные заметки.base"
    base = yaml.safe_load(path.read_text())
    assert 'file.folder == "wiki/notes"' in base["filters"]["and"]
    assert base["views"][0]["type"] == "cards"
    assert base["views"][0]["sort"][0] == {"property": "formula.created", "direction": "DESC"}


def test_pin_archive_restore_keep_path_body_and_creation(env):
    import hashlib
    from app.brain.note_tags import split_note

    client, vaults, brain, root = env
    original = "---\ntags: [work] # preserve\n---\nСвязь [[Проект]]\n#маяк"
    with patch("app.brain.vault.time.time", return_value=100.0):
        path = vaults.create_personal_note(brain, "Original", original)
    with patch("app.brain.vault.time.time", return_value=200.0):
        newer = vaults.create_personal_note(brain, "Newer", "Newest")
    def get(view):
        return client.get("/api/brain/notes", params={"view": view}).json()["notes"]
    for status in ("pinned", "archived", "active"):
        same = hashlib.sha256((root / path).read_bytes()).hexdigest()
        res = client.patch("/api/brain/notes/status", json={"path": path, "status": status, "expected_sha256": same})
        assert res.status_code == 200, res.text
        records = {row["path"]: row for row in get(status)}
        assert records[path]["created_at"] == 100.0
        assert records[path]["status"] == status
        assert split_note((root / path).read_text())[1] == split_note(original)[1]
        assert "tags: [work] # preserve" in (root / path).read_text()
        read = client.get("/api/brain/file", params={"path": path})
        assert read.status_code == 200
        assert read.json()["note_status"] == status
        if status != "active":
            assert {n["path"] for n in get("active")} == {newer}
        else:
            assert [n["path"] for n in get("active")] == [newer, path]


def test_status_rejects_concurrent_edit_and_protects_unrelated_files(env):
    import hashlib

    client, vaults, brain, root = env
    path = vaults.create_personal_note(brain, "Original", "first")
    sha = hashlib.sha256((root / path).read_bytes()).hexdigest()
    vaults.write_text_safe(brain, path, "changed in Obsidian")
    res = client.patch("/api/brain/notes/status", json={"path": path, "status": "pinned", "expected_sha256": sha})
    assert res.status_code == 409
    assert (root / path).read_text() == "changed in Obsidian"
    marker = "wiki/audit.md"
    vaults.write_text(brain, marker, "Do not touch")
    assert client.patch("/api/brain/notes/status", json={"path": marker, "status": "archived", "expected_sha256": sha}).status_code == 400


def test_property_update_preserves_crlf_bom_and_body_bytes():
    from app.brain.note_status import set_status
    source = "\ufeff---\r\ntags:\r\n  - example\r\n---\r\nword\r\n"
    changed = set_status(source, "pinned", 100)
    assert changed.startswith("\ufeff---\r\ntags:\r\n  - example\r\njarvis_note_status: pinned\r\n")
    assert changed.endswith("---\r\nword\r\n")


def test_collection_is_workspace_scoped_and_does_not_change_notes(env):
    client, vaults, brain, root = env
    path = vaults.create_personal_note(brain, "Рабочая", "Решить #работа\n- [ ] Ответить")
    original = (root / path).read_bytes()
    vaults.create_personal_note(brain, "Закрытая", "Закрыто #работа\n- [x] Сделано\n```\n- [ ] пример\n```")
    vaults.ensure_brain("Other", init_git=False)
    payload = {"name": " Работа ", "q": "", "tag": "#работа", "day": "2026-12-14", "view": "active", "open_tasks": True}
    r = client.post("/api/brain/notes/collections", json=payload)
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["name"] == "Работа" and item["day"] == "2026-12-14" and item["open_tasks"]
    assert client.get("/api/brain/notes/collections").json()["collections"] == [item]
    assert client.get("/api/brain/notes/collections?brain=Other").json()["collections"] == []
    assert client.post("/api/brain/notes/collections", json={**payload, "name": "РАБОТА"}).status_code == 409
    assert client.post("/api/brain/notes/collections", json={**payload, "tag": "#2026"}).status_code == 422
    notes = client.get("/api/brain/notes", params={"tag": item["tag"], "open_tasks": item["open_tasks"]}).json()["notes"]
    assert [note["path"] for note in notes] == [path]
    suffix = "/api/brain/notes/collections/" + item["id"]
    assert client.delete(suffix + "?brain=Other").status_code == 404
    assert client.delete(suffix).status_code == 200
    assert client.get("/api/brain/notes/collections").json()["collections"] == []
    assert (root / path).read_bytes() == original


def test_saved_filters_survive_encrypted_backup_and_restore(tmp_path):
    from pathlib import Path
    from app.brain.note_collections import NoteCollections
    from app.runtime.backup import BackupManager

    state = tmp_path / "state"
    state.mkdir()
    brain = "Brain Default"
    cond = {"tag": "#идеи", "q": "", "view": "active", "day": None, "open_tasks": False}
    item = NoteCollections(state).create(brain, "Идеи", cond)
    manager = BackupManager(state_dir=state, brains_dir=tmp_path / "brains")
    phrase = "synthetic-collection-fixture"
    result = manager.create_backup(passphrase=phrase)
    assert result["encrypted"]
    clean = tmp_path / "clean"
    manager.restore_backup(Path(result["path"]), target_state_dir=clean,
                           target_brains_dir=tmp_path / "clean-brains", passphrase=phrase)
    assert NoteCollections(clean).list(brain) == [item]


def test_mobile_sync_create_only_does_not_overwrite_late_note(env):
    client, vaults, brain, root = env
    path = "wiki/notes/Race.md"
    assert client.get("/api/brain/manifest").json()["write_create_only"] is True
    initial = client.put("/api/brain/file", json={"path": path, "content": "server version"})
    assert initial.status_code == 200
    attempt = client.put("/api/brain/file", json={"path": path, "content": "phone version", "expected_missing": True})
    assert attempt.status_code == 409
    assert (root / path).read_text() == "server version"
    new = client.put("/api/brain/file", json={"path": "wiki/notes/Phone.md", "content": "mobile", "expected_missing": True})
    assert new.status_code == 200
