"""Tests for Second Brain vault scaffolding, git safety net, and path-jail."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.brain.vault import BRAIN_DIRECTORIES, VaultManager, VaultPathError, safe_resolve


def test_vault_scaffold_git_init_and_no_overwrite(tmp_path: Path) -> None:
    manager = VaultManager(tmp_path / "brains")
    info = manager.ensure_brain("Brain Default")

    assert info.name == "Brain Default"
    assert info.is_git_repo is True
    for rel in BRAIN_DIRECTORIES:
        assert (info.path / rel).is_dir()
    assert (info.path / "memory" / "MEMORY.md").is_file()

    # Custom user content must never be clobbered on re-ensure
    custom = "# Long-Term Memory Index\n- Prefers Russian UI\n"
    manager.write_text("Brain Default", "memory/MEMORY.md", custom)
    manager.ensure_brain("Brain Default")
    assert manager.read_text("Brain Default", "memory/MEMORY.md") == custom


def test_safe_resolve_blocks_traversal_absolute_and_symlinks(tmp_path: Path) -> None:
    vault_root = tmp_path / "brains" / "Main"
    vault_root.mkdir(parents=True)
    outside = tmp_path / "secret.txt"
    outside.write_text("top-secret", encoding="utf-8")

    with pytest.raises(VaultPathError):
        safe_resolve(vault_root, "../secret.txt")

    with pytest.raises(VaultPathError):
        safe_resolve(vault_root, str(outside))

    escape_link = vault_root / "escape.md"
    escape_link.symlink_to(outside)
    with pytest.raises(VaultPathError):
        safe_resolve(vault_root, "escape.md")

    valid = safe_resolve(vault_root, "wiki/architecture.md")
    assert valid == (vault_root / "wiki" / "architecture.md").resolve()


def test_vault_write_bytes(tmp_path: Path) -> None:
    manager = VaultManager(tmp_path / "brains")
    manager.ensure_brain("TestBrain")
    data = b"\x89PNG\r\n\x1a\n\x00\x00"
    p = manager.write_bytes("TestBrain", "uploads/test.png", data)
    assert p.is_file()
    assert p.read_bytes() == data


def test_brain_manifest_endpoint_for_obsidian_sync(tmp_path: Path, project_root: Path) -> None:
    import hashlib
    from fastapi.testclient import TestClient
    from app.container import AppContainer
    from app.main import create_app

    ctr = AppContainer.build(
        code_dir=project_root,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    app = create_app(ctr)
    with TestClient(app) as tc:
        put_res = tc.put(
            "/api/brain/file",
            json={"path": "wiki/notes/obsidian_sync_test.md", "content": "Привет Obsidian!"},
        )
        assert put_res.status_code == 200
        put_data = put_res.json()
        expected_hash = hashlib.sha256("Привет Obsidian!".encode("utf-8")).hexdigest()
        assert put_data["sha256"] == expected_hash

        man = tc.get("/api/brain/manifest")
        assert man.status_code == 200
        files = man.json()["files"]
        hit = next((f for f in files if f["path"] == "wiki/notes/obsidian_sync_test.md"), None)
        assert hit is not None
        assert hit["sha256"] == expected_hash
        assert hit["size"] > 0

