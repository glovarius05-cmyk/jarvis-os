"""Import web articles into linked Second Brain project notes using VaultManager.write_text_safe."""

from __future__ import annotations

import asyncio
import datetime
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

import httpx
import yaml

from app.brain.skills import parse_markdown_frontmatter
from app.brain.vault import VaultConflictError, VaultManager, safe_resolve
from app.hub.web_reader import ExtractedWebpage, fetch_and_extract_webpage

_SKIP_DIRS = {".git", ".obsidian", ".jarvis", "skills", ".trash", "attachments"}
_SLUG_BAD_RE = re.compile(r"[^a-z0-9а-яё_-]+", re.IGNORECASE)
_INGEST_LOCKS: dict[tuple[str, str, str], asyncio.Lock] = {}


def _get_ingest_lock(brain: str, canon_url: str, project_wikilink: str) -> asyncio.Lock:
    key = (brain, canon_url, project_wikilink)
    lock = _INGEST_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _INGEST_LOCKS[key] = lock
    return lock


def canonicalize_url(url: str) -> str:
    """Normalize a URL by stripping fragments and trailing slashes for duplicate detection."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    path = parsed.path.rstrip("/") or "/"
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, parsed.params, parsed.query, ""))


def _slugify(text: str, *, fallback: str = "article") -> str:
    low = (text or "").strip().lower().replace(" ", "-")
    cleaned = _SLUG_BAD_RE.sub("-", low).strip("-_")
    return (cleaned[:64] or fallback)


def _sanitize_untrusted_body(markdown: str) -> str:
    """Treat fetched webpage markdown strictly as data: strip leading frontmatter fences."""
    text = (markdown or "").strip()
    if text.startswith("---"):
        text = "\\---" + text[3:]
    return text


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class ProjectCandidate:
    rel_path: str
    stem: str
    title: str
    wikilink: str


@dataclass
class ProjectResolution:
    status: str  # "found" | "not_found" | "ambiguous"
    project: ProjectCandidate | None = None
    candidates: list[ProjectCandidate] = field(default_factory=list)


def resolve_project_note(vaults: VaultManager, brain: str, project_query: str) -> ProjectResolution:
    """Find a unique existing project note in the vault without creating new projects."""
    query = (project_query or "").strip()
    if not query:
        return ProjectResolution(status="not_found")
    q_low = query.lower()
    root = vaults.brain_path(brain)

    exact_matches: list[ProjectCandidate] = []
    partial_matches: list[ProjectCandidate] = []

    for md_path in sorted(root.rglob("*.md")):
        rel_parts = md_path.relative_to(root).parts
        if any(part in _SKIP_DIRS or part.startswith(".") for part in rel_parts):
            continue
        # Skip imported source articles when looking for project notes
        if len(rel_parts) >= 2 and rel_parts[0] == "wiki" and rel_parts[1] == "sources":
            continue

        rel_str = md_path.relative_to(root).as_posix()
        raw = md_path.read_text(encoding="utf-8", errors="replace")
        meta, _ = parse_markdown_frontmatter(raw)

        title = str(meta.get("title") or md_path.stem).strip()
        aliases = meta.get("aliases") or []
        alias_list = [str(a).strip().lower() for a in aliases if isinstance(a, str)] if isinstance(aliases, list) else []

        stem_low = md_path.stem.lower()
        title_low = title.lower()
        cand = ProjectCandidate(
            rel_path=rel_str,
            stem=md_path.stem,
            title=title,
            wikilink=f"[[{md_path.stem}]]",
        )

        if q_low in {stem_low, title_low} or q_low in alias_list:
            exact_matches.append(cand)
            continue

        tags = meta.get("tags") or []
        tag_set = {str(t).strip().lower().lstrip("#") for t in tags} if isinstance(tags, list) else set()
        is_project_note = (
            str(meta.get("type") or "").strip().lower() == "project"
            or "project" in tag_set
            or rel_parts[0].lower() == "projects"
            or (len(rel_parts) >= 2 and rel_parts[0] == "wiki" and rel_parts[1].lower() == "projects")
        )
        if is_project_note and (q_low in stem_low or q_low in title_low or any(q_low in a for a in alias_list)):
            partial_matches.append(cand)

    if len(exact_matches) == 1:
        return ProjectResolution(status="found", project=exact_matches[0], candidates=exact_matches)
    if len(exact_matches) > 1:
        return ProjectResolution(status="ambiguous", candidates=exact_matches)
    if len(partial_matches) == 1:
        return ProjectResolution(status="found", project=partial_matches[0], candidates=partial_matches)
    if len(partial_matches) > 1:
        return ProjectResolution(status="ambiguous", candidates=partial_matches)
    return ProjectResolution(status="not_found")


def _find_existing_article(
    vaults: VaultManager,
    brain: str,
    *,
    canonical_url: str,
    project_wikilink: str,
) -> Path | None:
    root = vaults.brain_path(brain)
    sources_dir = root / "wiki" / "sources"
    search_root = sources_dir if sources_dir.is_dir() else root
    for md_path in sorted(search_root.rglob("*.md")):
        rel_parts = md_path.relative_to(root).parts
        if any(part in _SKIP_DIRS or part.startswith(".") for part in rel_parts):
            continue
        raw = md_path.read_text(encoding="utf-8", errors="replace")
        meta, _ = parse_markdown_frontmatter(raw)
        existing_url = canonicalize_url(str(meta.get("source_url") or meta.get("url") or ""))
        existing_proj = str(meta.get("project") or "").strip()
        if existing_url and existing_url == canonical_url and existing_proj == project_wikilink:
            return md_path
    return None


def render_article_markdown(
    *,
    title: str,
    source_url: str,
    imported_at: str,
    status: str,
    project_wikilink: str,
    body_markdown: str,
    author: str = "",
) -> str:
    """Render an Obsidian Flavored Markdown article note with YAML properties."""
    meta: dict[str, Any] = {
        "title": title,
        "source_url": source_url,
        "imported_at": imported_at,
        "status": status,
        "project": project_wikilink,
        "type": "article",
        "tags": ["article", "source"],
    }
    if author:
        meta["author"] = author

    yaml_header = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True).strip()
    safe_body = _sanitize_untrusted_body(body_markdown)
    callout_lines = [
        "> [!info] Источник",
        f"> - Проект: {project_wikilink}",
        f"> - URL: [{source_url}]({source_url})",
        f"> - Импортировано: {imported_at}",
        f"> - Статус: `{status}`",
    ]
    if author:
        callout_lines.append(f"> - Автор: {author}")

    return (
        f"---\n{yaml_header}\n---\n\n"
        f"# {title}\n\n"
        + "\n".join(callout_lines)
        + "\n\n## Содержание\n\n"
        + f"{safe_body}\n"
    )


async def import_article_to_project(
    *,
    vaults: VaultManager,
    brain: str,
    url: str,
    project_name: str,
    status: str = "unread",
    confirm_update: bool = False,
    expected_sha256: str | None = None,
    expected_mtime: float | None = None,
    expected_path: str | None = None,
    http_transport: httpx.AsyncBaseTransport | None = None,
    hybrid_index: Any = None,
) -> dict[str, Any]:
    """Fetch an article via jarvis_browse_url's extractor and save/update a linked vault note."""
    res = resolve_project_note(vaults, brain, project_name)
    if res.status == "not_found":
        return {
            "ok": False,
            "action": "project_not_found",
            "error": f"Проект '{project_name}' не найден в vault. Новый проект автоматически не создаётся.",
        }
    if res.status == "ambiguous" or res.project is None:
        return {
            "ok": False,
            "action": "project_ambiguous",
            "error": f"Найдено несколько подходящих заметок для проекта '{project_name}'. Уточните название.",
            "candidates": [c.rel_path for c in res.candidates],
        }

    page: ExtractedWebpage = await fetch_and_extract_webpage(url, transport=http_transport, timeout=15.0)
    canon_url = canonicalize_url(page.url or url)
    today_iso = datetime.date.today().isoformat()
    clean_title = (page.title or canon_url).strip()
    clean_status = (status or "unread").strip()

    new_content = render_article_markdown(
        title=clean_title,
        source_url=canon_url,
        imported_at=today_iso,
        status=clean_status,
        project_wikilink=res.project.wikilink,
        body_markdown=page.content_markdown,
        author=page.author,
    )

    root = vaults.brain_path(brain)
    lock = _get_ingest_lock(str(root), canon_url, res.project.wikilink)
    async with lock:
        existing = _find_existing_article(
            vaults,
            brain,
            canonical_url=canon_url,
            project_wikilink=res.project.wikilink,
        )

        if existing is not None:
            rel_path = existing.relative_to(root).as_posix()
            cur_sha = _file_sha256(existing)
            cur_mtime = existing.stat().st_mtime

            if not confirm_update:
                existing_raw = existing.read_text(encoding="utf-8", errors="replace")
                existing_meta, _ = parse_markdown_frontmatter(existing_raw)
                return {
                    "ok": True,
                    "action": "preview_update",
                    "path": rel_path,
                    "expected_path": rel_path,
                    "project": res.project.rel_path,
                    "project_link": res.project.wikilink,
                    "expected_sha256": cur_sha,
                    "expected_mtime": cur_mtime,
                    "existing_meta": existing_meta,
                    "proposed_meta": {
                        "title": clean_title,
                        "source_url": canon_url,
                        "imported_at": today_iso,
                        "status": clean_status,
                        "project": res.project.wikilink,
                    },
                    "preview": new_content[:600],
                }

            if expected_path and rel_path != expected_path:
                return {
                    "ok": False,
                    "action": "conflict",
                    "path": rel_path,
                    "expected_path": expected_path,
                    "error": (
                        f"Конфликт: заметка была переименована или перемещена "
                        f"('{expected_path}' -> '{rel_path}') после предпросмотра."
                    ),
                }

            if expected_sha256 is None and expected_mtime is None:
                return {
                    "ok": False,
                    "action": "missing_version",
                    "path": rel_path,
                    "error": "Для подтверждения обновления требуется expected_sha256 или expected_mtime из предпросмотра.",
                }

            try:
                written = vaults.write_text_safe(
                    brain,
                    rel_path,
                    new_content,
                    expected_sha256=expected_sha256,
                    expected_mtime=expected_mtime,
                )
            except VaultConflictError as exc:
                return {
                    "ok": False,
                    "action": "conflict",
                    "path": rel_path,
                    "error": str(exc),
                }
        else:
            if confirm_update:
                return {
                    "ok": False,
                    "action": "conflict",
                    "path": expected_path or "",
                    "error": "Конфликт: заметка была удалена или перемещена после предпросмотра. Новый файл по старому пути не создаётся.",
                }
            base_slug = _slugify(clean_title)
            proj_slug = _slugify(res.project.stem, fallback="proj")
            rel_path = f"wiki/sources/{proj_slug}-{base_slug}.md"
            candidate = safe_resolve(root, rel_path)
            if candidate.exists():
                short_hash = hashlib.sha256(canon_url.encode("utf-8")).hexdigest()[:6]
                rel_path = f"wiki/sources/{proj_slug}-{base_slug}-{short_hash}.md"
            written = vaults.write_text_safe(brain, rel_path, new_content)

        if hybrid_index is not None:
            try:
                hybrid_index.index_file(brain, rel_path, new_content, written.stat().st_mtime)
            except Exception:  # noqa: BLE001
                pass

        return {
            "ok": True,
            "action": "updated" if existing is not None else "created",
            "path": rel_path,
            "project": res.project.rel_path,
            "project_link": res.project.wikilink,
            "source_url": canon_url,
            "sha256": _file_sha256(written),
            "mtime": written.stat().st_mtime,
        }
