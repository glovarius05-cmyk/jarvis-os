from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.container import AppContainer
from app.main import create_app

NOTE = "notes/План клиента.md"
OLD = "uniqueclientproject original version"


@pytest.fixture()
def vault_client(tmp_path, project_root):
    container = AppContainer.build(
        code_dir=project_root, state_dir=tmp_path/"state", brains_dir=tmp_path/"brains",
        force_login=False,
    )
    with TestClient(create_app(container, enable_scheduler=False)) as client:
        brain = container.settings.load_public()["active_brain"]
        yield client, container, brain


def read(client, brain, path=NOTE):
    return client.get("/api/brain/file", params={"path":path,"brain":brain})


def write(client, brain, content, path=NOTE, expected_sha256=None):
    body = {"path":path,"content":content}
    if expected_sha256 is not None:
        body["expected_sha256"] = expected_sha256
    return client.put("/api/brain/file", params={"brain":brain}, json=body)


def delete(client, brain, expected, path=NOTE):
    return client.delete("/api/brain/file", params={"path":path,"brain":brain,"expected_sha256":expected})


def test_both_clients_can_trash_exact_note_and_sync_cannot_restore_it(vault_client):
    client, c, brain = vault_client
    assert write(client,brain,OLD).status_code==200
    v=read(client,brain).json()
    assert v["can_delete"] is True and len(v["sha256"])==64
    other="Other Brain"
    c.vaults.ensure_brain(other,init_git=False)
    assert write(client,other,"leave this other workspace alone").status_code==200
    search=client.get("/api/brains/search",params={"brain":brain,"query":"uniqueclientproject"})
    assert any(i["path"]==NOTE for i in search.json()["hits"])

    response=delete(client,brain,v["sha256"])
    assert response.status_code==200, response.text
    assert response.json()["ok"] and response.json()["path"] == NOTE
    assert read(client,brain).status_code==404
    assert read(client,other).json()["content"]=="leave this other workspace alone"
    assert delete(client,brain,v["sha256"]).status_code==404
    assert write(client,brain,OLD).status_code==409
    assert write(client,brain,"stale editor changes",expected_sha256=v["sha256"]).status_code==409

    saved=list((c.vaults.brains_dir/".jarvis-note-trash"/brain).rglob("План клиента.md"))
    assert len(saved)==1 and saved[0].read_text()==OLD
    for endpoint,key in (("/api/brain/manifest","files"), ("/api/brain/graph","nodes")):
        values=client.get(endpoint,params={"brain":brain}).json()[key]
        assert all(i.get("path",i.get("id"))!=NOTE for i in values)
        assert ".jarvis-note-trash" not in str(values)
    assert not any(i["path"]==NOTE for i in client.get(
        "/api/brains/search",params={"brain":brain,"query":"uniqueclientproject"}).json()["hits"])


def test_transport_requires_reviewed_version_and_preserves_external_edits(vault_client):
    client,c,brain=vault_client
    assert write(client,brain,OLD).is_success
    v=read(client,brain).json()["sha256"]
    c.vaults.write_text(brain,NOTE,"changed in Obsidian")
    assert delete(client,brain,v).status_code==409
    assert read(client,brain).json()["content"]=="changed in Obsidian"
    assert write(client,brain,OLD,expected_sha256=v).status_code==409
    assert client.delete("/api/brain/file",params={"brain":brain,"path":NOTE}).status_code==422


@pytest.mark.parametrize("path",[
    "memory/MEMORY.md","memory/CORE_MEMORY.md","memory/CHARACTER.md","Javis/README.md",
    "plugins/p.md","attachments/sample.md","uploads/sample.md",".hidden/sample.md",
    "../escaped.md","/etc/fake.md","notes/../other.md","notes/test.pdf",
])
def test_hidden_system_attachments_and_invalid_paths_are_not_deletable(vault_client,path):
    client,_,brain=vault_client
    assert delete(client,brain,"0"*64,path=path).status_code==400


def test_deletion_will_not_follow_a_symlink(vault_client,tmp_path):
    client,c,brain=vault_client
    target = c.vaults.write_text(brain,"notes/original.md",OLD)
    alias=target.with_name("alias.md")
    alias.symlink_to(target)
    v=read(client,brain,"notes/alias.md").json()
    assert v["can_delete"] is False
    assert delete(client,brain,v["sha256"],"notes/alias.md").status_code==400
    assert alias.is_symlink() and target.read_text()==OLD
    outside=tmp_path/"outside.md"
    outside.write_text("outside")
    alias.unlink()
    alias.symlink_to(outside)
    assert delete(client,brain,"0"*64,"notes/alias.md").status_code==400
    assert outside.read_text()=="outside"


def test_owner_can_restore_saved_copy_and_edit_again(vault_client):
    client,c,brain=vault_client
    assert write(client,brain,OLD).is_success
    before=read(client,brain).json()["sha256"]
    assert delete(client,brain,before).is_success
    saved=list((c.vaults.brains_dir/".jarvis-note-trash"/brain).rglob("План клиента.md"))
    assert len(saved)==1
    saved[0].rename(c.vaults.brain_path(brain)/NOTE)
    assert read(client,brain).json()["sha256"] == before
    assert write(client,brain,"restored then edited",expected_sha256=before).is_success


def test_delete_is_protected_by_application_login(tmp_path, project_root):
    c=AppContainer.build(
        code_dir=project_root,state_dir=tmp_path/"state",brains_dir=tmp_path/"brains",force_login=True,
    )
    brain=c.settings.load_public()["active_brain"]
    c.vaults.write_text(brain,NOTE,OLD)
    with TestClient(create_app(c,enable_scheduler=False)) as client:
        assert delete(client,brain,"0"*64).status_code==401
    assert c.vaults.read_text(brain,NOTE)==OLD

def test_desktop_obsidian_sync_reindexes_only_the_selected_workspace(vault_client):
    client, c, active = vault_client
    other = "QA Obsidian desktop"
    c.vaults.ensure_brain(other, init_git=False)
    c.vaults.write_text(active, "notes/not-target.md", "different workspace")
    c.vaults.write_text(other, "notes/from-obsidian.md", "syntheticobsidianlocal desktop file")
    sync = client.post("/api/brains/sync/trigger", json={"brain": other, "force": False})
    assert sync.is_success, sync.text
    result = sync.json()
    assert result["ok"] and result["brains_synced"] == [other]
    assert result["indexed_files"] > 0 and result["timestamp"]
    status = client.get("/api/brains/sync/status").json()
    assert status["last_synced_brain"] == other
    assert status["last_sync_timestamp"] == result["timestamp"]
    hits = c.hybrid_index.search(other, "syntheticobsidianlocal", limit=5)
    assert any(hit["path"] == "notes/from-obsidian.md" for hit in hits)
    assert client.post("/api/brains/sync/trigger", json={"brain": "Missing Obsidian"}).status_code == 404


def test_mobile_manifest_agrees_with_downloaded_note_bytes(vault_client):
    import hashlib

    client, c, brain = vault_client
    path = "notes/Тест.markdown"
    content = "# Привет\r\n👍\r\n"
    p = c.vaults.brain_path(brain) / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content.encode())
    manifest = client.get("/api/brain/manifest", params={"brain": brain}).json()
    file = next(i for i in manifest["files"] if i["path"] == path)
    assert not manifest["truncated"]
    downloaded = read(client, brain, path).json()
    assert downloaded["content"] == content
    assert file["sha256"] == downloaded["sha256"] == hashlib.sha256(content.encode()).hexdigest()
