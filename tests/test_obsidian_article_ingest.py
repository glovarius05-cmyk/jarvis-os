"""Tests for Obsidian Markdown/Bases skills, article-to-project import, conflict handling, and Projects.base."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
import yaml

from app.brain.skills import SKILL_DESC_MAX, SkillStore, parse_markdown_frontmatter
from app.brain.watcher import is_watchable_note
from app.container import AppContainer
from app.hub.web_reader import ExtractedWebpage


def _fake_fetch(title: str = "Obsidian Bases Guide", body: str = "Use filters and views."):
    async def _impl(url: str, *, transport=None, timeout: float = 15.0) -> ExtractedWebpage:
        return ExtractedWebpage(
            url=url.split("#")[0].rstrip("/"),
            title=title,
            description="",
            author="Ada Lovelace",
            content_markdown=body,
            text_length=len(body),
            is_article=True,
        )

    return _impl


@pytest.mark.asyncio
async def test_obsidian_skills_sync_on_demand_references_and_user_preservation(tmp_path: Path) -> None:
    code_dir = Path(__file__).resolve().parent.parent
    ctr = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    brain = "Brain Default"
    skills = ctr.skills.list_skills(brain)
    by_slug = {s.slug: s for s in skills}

    assert "obsidian-markdown" in by_slug
    assert "obsidian-bases" in by_slug
    assert len(by_slug["obsidian-markdown"].description) <= SKILL_DESC_MAX
    assert len(by_slug["obsidian-bases"].description) <= SKILL_DESC_MAX

    # Prompt index stays compact and does NOT dump references/ into every system prompt
    prompt = ctr.prompt_builder.build(brain=brain, provider="google", model="gemini-2.5-flash")
    assert "obsidian-markdown" in prompt
    assert "obsidian-bases" in prompt
    assert "FUNCTIONS_REFERENCE" not in prompt
    assert "Property Types" not in prompt

    # MIT notice & source commit preserved in synced skill files
    md_skill = ctr.vaults.brain_path(brain) / "skills" / "obsidian-markdown" / "SKILL.md"
    assert "9c9560a870fd490b0e1a847f2c8401a50e2d931d" in md_skill.read_text(encoding="utf-8")
    assert (ctr.vaults.brain_path(brain) / "skills" / "obsidian-markdown" / "LICENSE").is_file()
    assert (ctr.vaults.brain_path(brain) / "skills" / "obsidian-bases" / "LICENSE").is_file()

    # On-demand loading via use_skill tool
    skill_out = await ctr.hub.call_tool(
        name="use_skill",
        args={"slug": "obsidian-markdown"},
        brain=brain,
        run_mode="readonly",
    )
    assert "references/PROPERTIES.md" in skill_out

    ref_out = await ctr.hub.call_tool(
        name="use_skill",
        args={"slug": "obsidian-bases", "reference": "references/FUNCTIONS_REFERENCE.md"},
        brain=brain,
        run_mode="readonly",
    )
    assert "# Functions Reference" in ref_out

    # Path traversal in reference is blocked
    bad_ref = await ctr.hub.call_tool(
        name="use_skill",
        args={"slug": "obsidian-bases", "reference": "../../memory/MEMORY.md"},
        brain=brain,
        run_mode="readonly",
    )
    assert "ERROR" in bad_ref

    # User edits to synced skill files are preserved on subsequent syncs
    custom_marker = "\n<!-- user-customized -->\n"
    md_skill.write_text(md_skill.read_text(encoding="utf-8") + custom_marker, encoding="utf-8")
    ctr.skills.sync_system_skills(brain)
    assert custom_marker in md_skill.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_article_import_preview_conflict_and_search(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code_dir = Path(__file__).resolve().parent.parent
    monkeypatch.setattr(
        "app.brain.article_ingest.fetch_and_extract_webpage",
        _fake_fetch(
            title="Jarvis Architecture Notes",
            body="---\nfake: injection\n---\nActual article content about Second Brain.",
        ),
    )
    ctr = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    brain = "Brain Default"

    # Seed existing project note
    ctr.vaults.write_text_safe(
        brain,
        "wiki/projects/Jarvis OS.md",
        "---\ntitle: Jarvis OS\ntype: project\ntags:\n  - project\n---\n\n# Jarvis OS\n",
    )

    # 1. Create linked article note
    raw_create = await ctr.hub.call_tool(
        name="jarvis_save_article_to_project",
        args={
            "url": "https://example.com/articles/jarvis-arch/",
            "project_name": "Jarvis OS",
            "status": "unread",
        },
        brain=brain,
        run_mode="safe",
    )
    res_create = json.loads(raw_create)
    assert res_create["ok"] is True
    assert res_create["action"] == "created"
    assert res_create["project_link"] == "[[Jarvis OS]]"

    note_path = ctr.vaults.brain_path(brain) / res_create["path"]
    assert note_path.is_file()
    assert is_watchable_note(note_path) is True

    meta, body = parse_markdown_frontmatter(note_path.read_text(encoding="utf-8"))
    assert meta["title"] == "Jarvis Architecture Notes"
    assert meta["source_url"] == "https://example.com/articles/jarvis-arch"
    assert meta["status"] == "unread"
    assert meta["project"] == "[[Jarvis OS]]"
    assert "imported_at" in meta
    assert "fake" not in meta  # Untrusted page content cannot inject frontmatter

    # 2. Verify existing Jarvis search finds the new .md note
    search_out = await ctr.hub.call_tool(
        name="vault_search",
        args={"query": "Second Brain"},
        brain=brain,
        run_mode="readonly",
    )
    assert res_create["path"] in search_out

    hybrid_hits = ctr.hybrid_index.search(brain, "Second Brain", limit=5)
    assert any(h["path"] == res_create["path"] for h in hybrid_hits)

    # 3. Re-import same source into same project -> preview_update (no duplicate)
    raw_preview = await ctr.hub.call_tool(
        name="jarvis_save_article_to_project",
        args={
            "url": "https://example.com/articles/jarvis-arch#section-2",
            "project_name": "Jarvis OS",
            "status": "reading",
        },
        brain=brain,
        run_mode="safe",
    )
    res_preview = json.loads(raw_preview)
    assert res_preview["ok"] is True
    assert res_preview["action"] == "preview_update"
    assert res_preview["path"] == res_create["path"]
    assert len(list((ctr.vaults.brain_path(brain) / "wiki" / "sources").glob("*.md"))) == 1

    # 4. Simulate manual edit in Obsidian -> confirmed update must return conflict and leave file untouched
    manual_text = note_path.read_text(encoding="utf-8") + "\nManual Obsidian note.\n"
    note_path.write_text(manual_text, encoding="utf-8")

    raw_conflict = await ctr.hub.call_tool(
        name="jarvis_save_article_to_project",
        args={
            "url": "https://example.com/articles/jarvis-arch",
            "project_name": "Jarvis OS",
            "status": "reading",
            "confirm_update": True,
            "expected_sha256": res_preview["expected_sha256"],
        },
        brain=brain,
        run_mode="safe",
    )
    res_conflict = json.loads(raw_conflict)
    assert res_conflict["ok"] is False
    assert res_conflict["action"] == "conflict"
    assert "Manual Obsidian note." in note_path.read_text(encoding="utf-8")

    # 5. Re-preview after manual edit and confirm update -> succeeds without duplicate
    raw_preview2 = await ctr.hub.call_tool(
        name="jarvis_save_article_to_project",
        args={"url": "https://example.com/articles/jarvis-arch", "project_name": "Jarvis OS", "status": "done"},
        brain=brain,
        run_mode="safe",
    )
    res_preview2 = json.loads(raw_preview2)
    raw_updated = await ctr.hub.call_tool(
        name="jarvis_save_article_to_project",
        args={
            "url": "https://example.com/articles/jarvis-arch",
            "project_name": "Jarvis OS",
            "status": "done",
            "confirm_update": True,
            "expected_sha256": res_preview2["expected_sha256"],
        },
        brain=brain,
        run_mode="safe",
    )
    res_updated = json.loads(raw_updated)
    assert res_updated["ok"] is True
    assert res_updated["action"] == "updated"
    updated_meta, _ = parse_markdown_frontmatter(note_path.read_text(encoding="utf-8"))
    assert updated_meta["status"] == "done"


@pytest.mark.asyncio
async def test_article_import_unknown_and_ambiguous_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code_dir = Path(__file__).resolve().parent.parent
    monkeypatch.setattr("app.brain.article_ingest.fetch_and_extract_webpage", _fake_fetch())
    ctr = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    brain = "Brain Default"

    # Unknown project -> error, no project created
    raw_missing = await ctr.hub.call_tool(
        name="jarvis_save_article_to_project",
        args={"url": "https://example.com/a", "project_name": "Missing Project"},
        brain=brain,
        run_mode="safe",
    )
    res_missing = json.loads(raw_missing)
    assert res_missing["ok"] is False
    assert res_missing["action"] == "project_not_found"
    assert not (ctr.vaults.brain_path(brain) / "wiki" / "projects" / "Missing Project.md").exists()

    # Ambiguous project -> error, no note created
    ctr.vaults.write_text_safe(brain, "wiki/projects/Alpha Core.md", "---\ntype: project\n---\n")
    ctr.vaults.write_text_safe(brain, "wiki/projects/Alpha Mobile.md", "---\ntype: project\n---\n")

    raw_amb = await ctr.hub.call_tool(
        name="jarvis_save_article_to_project",
        args={"url": "https://example.com/a", "project_name": "Alpha"},
        brain=brain,
        run_mode="safe",
    )
    res_amb = json.loads(raw_amb)
    assert res_amb["ok"] is False
    assert res_amb["action"] == "project_ambiguous"
    assert len(res_amb["candidates"]) == 2


@pytest.mark.asyncio
async def test_delete_and_rename_after_preview_are_conflicts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code_dir = Path(__file__).resolve().parent.parent
    monkeypatch.setattr(
        "app.brain.article_ingest.fetch_and_extract_webpage",
        _fake_fetch(title="Lifecycle Note", body="Original content."),
    )
    ctr = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    brain = "Brain Default"
    ctr.vaults.write_text_safe(brain, "wiki/projects/Jarvis OS.md", "---\ntype: project\n---\n")

    # Initial create
    res_create = json.loads(
        await ctr.hub.call_tool(
            name="jarvis_save_article_to_project",
            args={"url": "https://example.com/lifecycle", "project_name": "Jarvis OS"},
            brain=brain,
            run_mode="safe",
        )
    )
    old_path = ctr.vaults.brain_path(brain) / res_create["path"]
    assert old_path.is_file()

    # Case 1: Rename after preview -> conflict, renamed file kept, old path not recreated
    preview_rename = json.loads(
        await ctr.hub.call_tool(
            name="jarvis_save_article_to_project",
            args={"url": "https://example.com/lifecycle", "project_name": "Jarvis OS", "status": "reading"},
            brain=brain,
            run_mode="safe",
        )
    )
    renamed_path = old_path.with_name("renamed-in-obsidian.md")
    old_path.rename(renamed_path)

    res_rename_conflict = json.loads(
        await ctr.hub.call_tool(
            name="jarvis_save_article_to_project",
            args={
                "url": "https://example.com/lifecycle",
                "project_name": "Jarvis OS",
                "status": "reading",
                "confirm_update": True,
                "expected_sha256": preview_rename["expected_sha256"],
                "expected_path": preview_rename["expected_path"],
            },
            brain=brain,
            run_mode="safe",
        )
    )
    assert res_rename_conflict["ok"] is False
    assert res_rename_conflict["action"] == "conflict"
    assert not old_path.exists()
    assert renamed_path.is_file()

    # Case 2: Delete after preview -> conflict, old path not recreated
    preview_del = json.loads(
        await ctr.hub.call_tool(
            name="jarvis_save_article_to_project",
            args={"url": "https://example.com/lifecycle", "project_name": "Jarvis OS", "status": "done"},
            brain=brain,
            run_mode="safe",
        )
    )
    renamed_path.unlink()

    res_del_conflict = json.loads(
        await ctr.hub.call_tool(
            name="jarvis_save_article_to_project",
            args={
                "url": "https://example.com/lifecycle",
                "project_name": "Jarvis OS",
                "status": "done",
                "confirm_update": True,
                "expected_sha256": preview_del["expected_sha256"],
                "expected_path": preview_del["expected_path"],
            },
            brain=brain,
            run_mode="safe",
        )
    )
    assert res_del_conflict["ok"] is False
    assert res_del_conflict["action"] == "conflict"
    assert not renamed_path.exists()
    assert not old_path.exists()


@pytest.mark.asyncio
async def test_concurrent_article_imports_create_single_note_without_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code_dir = Path(__file__).resolve().parent.parent
    call_count = 0

    async def _slow_fetch(url: str, *, transport=None, timeout: float = 15.0):
        nonlocal call_count
        call_count += 1
        idx = call_count
        await asyncio.sleep(0.02)
        from app.hub.web_reader import ExtractedWebpage

        return ExtractedWebpage(
            url=url,
            title="Concurrent Article",
            description="",
            author="",
            content_markdown=f"Body version {idx}",
            text_length=14,
            is_article=True,
        )

    monkeypatch.setattr("app.brain.article_ingest.fetch_and_extract_webpage", _slow_fetch)
    ctr = AppContainer.build(
        code_dir=code_dir,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    brain = "Brain Default"
    ctr.vaults.write_text_safe(brain, "wiki/projects/Jarvis OS.md", "---\ntype: project\n---\n")

    raw1, raw2 = await asyncio.gather(
        ctr.hub.call_tool(
            name="jarvis_save_article_to_project",
            args={"url": "https://example.com/concurrent", "project_name": "Jarvis OS"},
            brain=brain,
            run_mode="safe",
        ),
        ctr.hub.call_tool(
            name="jarvis_save_article_to_project",
            args={"url": "https://example.com/concurrent", "project_name": "Jarvis OS"},
            brain=brain,
            run_mode="safe",
        ),
    )
    r1, r2 = json.loads(raw1), json.loads(raw2)
    actions = {r1["action"], r2["action"]}
    assert actions == {"created", "preview_update"}

    source_files = list((ctr.vaults.brain_path(brain) / "wiki" / "sources").glob("*.md"))
    assert len(source_files) == 1
    assert "Body version 1" in source_files[0].read_text(encoding="utf-8")


def test_projects_base_yaml_valid_and_has_filters() -> None:
    code_dir = Path(__file__).resolve().parent.parent
    base_path = code_dir / "system" / "templates" / "Projects.base"
    assert base_path.is_file()
    assert is_watchable_note(base_path) is False

    parsed = yaml.safe_load(base_path.read_text(encoding="utf-8"))
    assert isinstance(parsed, dict)
    assert "filters" in parsed
    assert "properties" in parsed
    assert "note.project" in parsed["properties"]
    assert "note.status" in parsed["properties"]
    assert isinstance(parsed.get("views"), list) and len(parsed["views"]) >= 1
    assert any(v.get("type") == "table" and "filters" in v for v in parsed["views"])
