"""Second Brain vault scaffolding, git initialization, and path-jail file safety.

Why this exists: Every user brain is a standalone Obsidian-compatible folder inside
BRAINS_DIR. All file operations performed by Jarvis or its tools must pass through
safe_resolve() so neither path traversal ('..') nor symlinks can escape the active brain.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

PERSONAL_NOTES_DIR = "wiki/notes"

BRAIN_DIRECTORIES: tuple[str, ...] = (
    "memory",
    "memory/facts",
    "memory/conversations",
    "wiki",
    PERSONAL_NOTES_DIR,
    "sources",
    "agents",
    "workflows",
    "skills",
    "attachments",
    "Javis",
    "Javis/loops",
)

INITIAL_MEMORY_MD = """# Long-Term Memory Index

<!-- One concise line per durable fact in memory/facts/<slug>.md -->
"""

INITIAL_JAVIS_README = """# Jarvis Operations Folder

- `loops/<slug>.md` - user-editable recurring loop definitions.
- `loop-state.json` - runtime loop state owned by the server (never edit by hand).
- `reminders.json` - scheduled reminders and cron jobs.
"""

INITIAL_VAULT_GITIGNORE = """attachments/
Javis/loop-state.json
.DS_Store
"""

_NOTE_TRASH = ".jarvis-note-trash"
_PROTECTED_NOTES = {"memory/memory.md", "memory/core_memory.md", "memory/character.md"}
_PROTECTED_FOLDERS = {"attachments", "uploads", "javis", "agents", "workflows", "skills", "plugins"}


def is_trashable_note_path(rel_path: str) -> bool:
    parts = rel_path.split("/")
    return (
        bool(rel_path) and rel_path == rel_path.strip() and "\\" not in rel_path and "\x00" not in rel_path
        and not any(not part or part.startswith(".") for part in parts)
        and parts[0].lower() not in _PROTECTED_FOLDERS
        and rel_path.lower() not in _PROTECTED_NOTES
        and Path(rel_path).suffix.lower() in {".md", ".markdown"}
    )


_VALID_BRAIN_NAME_RE = re.compile(r"^[A-Za-z0-9А-Яа-яЁё][A-Za-z0-9А-Яа-яЁё _-]{0,63}$")


class VaultPathError(ValueError):
    """Raised when a requested path attempts to escape the vault root."""


class VaultConflictError(ValueError):
    """Raised when a note was modified externally since it was last read."""


@dataclass(frozen=True)
class BrainInfo:
    name: str
    path: Path
    is_git_repo: bool
    note_count: int


def validate_brain_name(name: str) -> str:
    clean = (name or "").strip()
    if not clean or ".." in clean or "/" in clean or "\\" in clean:
        raise ValueError("Invalid brain name")
    if not _VALID_BRAIN_NAME_RE.match(clean):
        raise ValueError("Brain name may contain letters, numbers, spaces, hyphens, and underscores (1-64 chars)")
    return clean


def safe_resolve(vault_root: Path, rel_path: str) -> Path:
    """Resolve rel_path strictly inside vault_root, blocking traversal and symlink escapes."""
    root = vault_root.resolve()
    raw = (rel_path or "").strip()
    if not raw:
        return root

    candidate = Path(raw)
    if candidate.is_absolute():
        raise VaultPathError(f"Absolute paths are not allowed: {rel_path}")

    resolved = (root / candidate).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise VaultPathError(f"Path escapes vault root: {rel_path}") from exc

    # Also verify no existing intermediate symlink points outside root
    cur = root
    for part in candidate.parts:
        cur = cur / part
        if cur.is_symlink():
            target = cur.resolve()
            try:
                target.relative_to(root)
            except ValueError as exc:
                raise VaultPathError(f"Symlink escapes vault root: {rel_path}") from exc

    return resolved


class VaultManager:
    """Manages multiple user brains inside BRAINS_DIR."""

    def __init__(self, brains_dir: Path) -> None:
        self._brains_dir = brains_dir.resolve()
        self._brains_dir.mkdir(parents=True, exist_ok=True)
        self._note_write_lock = threading.RLock()

    @property
    def brains_dir(self) -> Path:
        return self._brains_dir

    def brain_path(self, name: str) -> Path:
        clean = validate_brain_name(name)
        return safe_resolve(self._brains_dir, clean)

    def ensure_brain(self, name: str, init_git: bool = True) -> BrainInfo:
        """Create standard Second Brain folders and seed files without overwriting user edits."""
        root = self.brain_path(name)
        root.mkdir(parents=True, exist_ok=True)

        for rel in BRAIN_DIRECTORIES:
            (root / rel).mkdir(parents=True, exist_ok=True)

        seed_files = {
            "memory/MEMORY.md": INITIAL_MEMORY_MD,
            "Javis/README.md": INITIAL_JAVIS_README,
            ".gitignore": INITIAL_VAULT_GITIGNORE,
        }
        created_any = False
        for rel, content in seed_files.items():
            target = root / rel
            if not target.exists():
                target.write_text(content, encoding="utf-8")
                created_any = True

        is_git = (root / ".git").exists()
        if init_git and not is_git:
            is_git = self._init_git_repo(root)
        elif init_git and is_git and created_any:
            self._commit_if_dirty(root, "chore: ensure brain scaffold")

        return self._inspect(root)

    def list_brains(self) -> list[BrainInfo]:
        if not self._brains_dir.exists():
            return []
        items: list[BrainInfo] = []
        for entry in sorted(self._brains_dir.iterdir(), key=lambda p: p.name.lower()):
            if entry.is_dir() and not entry.name.startswith("."):
                items.append(self._inspect(entry))
        return items

    def read_text(self, brain_name: str, rel_path: str) -> str:
        root = self.brain_path(brain_name)
        target = safe_resolve(root, rel_path)
        return target.read_text(encoding="utf-8")

    def _note_trash_bucket(self, brain_name: str, rel_path: str) -> Path:
        name = validate_brain_name(brain_name)
        digest = hashlib.sha256(rel_path.encode("utf-8")).hexdigest()
        relative = f"{_NOTE_TRASH}/{name}/{digest}"
        bucket = safe_resolve(self._brains_dir, relative)
        if bucket != self._brains_dir / relative:
            raise VaultPathError("Note trash must not contain symbolic links")
        return bucket

    def _guard_note_recreation(self, brain_name: str, root: Path, target: Path) -> None:
        canonical = target.relative_to(root).as_posix()
        if is_trashable_note_path(canonical) and not target.exists():
            bucket = self._note_trash_bucket(brain_name, canonical)
            if bucket.is_dir() and any(bucket.iterdir()):
                raise VaultConflictError("This note is in the trash. Stale edits and sync cannot recreate it.")

    def can_trash_note(self, brain_name: str, rel_path: str) -> bool:
        if not is_trashable_note_path(rel_path):
            return False
        root = self.brain_path(brain_name)
        return (
            root == self._brains_dir / validate_brain_name(brain_name)
            and safe_resolve(root, rel_path) == root / rel_path
        )

    def trash_note(self, brain_name: str, rel_path: str, expected_sha256: str) -> str:
        """Move precisely the reviewed note version out of the vault into recoverable storage."""
        with self._note_write_lock:
            if not self.can_trash_note(brain_name, rel_path):
                raise VaultPathError("Only ordinary Markdown notes can be moved to trash")
            root = self.brain_path(brain_name)
            target = root / rel_path
            if not target.is_file():
                raise FileNotFoundError(rel_path)
            with os.fdopen(os.open(target, os.O_RDONLY | os.O_NOFOLLOW), "rb") as handle:
                before = os.fstat(handle.fileno())
                actual_sha256 = hashlib.file_digest(handle, "sha256").hexdigest()
                after = target.lstat()
            stamp = lambda st: (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            if (actual_sha256 != expected_sha256 or stamp(before) != stamp(after)
                    or not self.can_trash_note(brain_name, rel_path)):
                raise VaultConflictError("This note changed. Reopen it before deleting.")
            trash_root = safe_resolve(self._brains_dir, _NOTE_TRASH)
            if trash_root != self._brains_dir / _NOTE_TRASH:
                raise VaultPathError("Note trash must not contain symbolic links")
            trash_root.mkdir(mode=0o700, exist_ok=True)
            version = self._note_trash_bucket(brain_name, rel_path) / uuid.uuid4().hex
            # Preserve the original relative path in this independent recovery copy.
            destination = version / rel_path
            destination.parent.mkdir(parents=True, mode=0o700, exist_ok=False)
            try:
                target.rename(destination)
            except OSError:
                import shutil
                shutil.rmtree(version, ignore_errors=True)
                raise
            return version.name

    def write_text(self, brain_name: str, rel_path: str, content: str) -> Path:
        with self._note_write_lock:
            root = self.brain_path(brain_name)
            target = safe_resolve(root, rel_path)
            self._guard_note_recreation(brain_name, root, target)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            return target

    def _personal_note_date_path(self, brain_name: str, rel_path: str) -> Path:
        digest = hashlib.sha256(rel_path.encode("utf-8")).hexdigest()
        return safe_resolve(self._brains_dir, f".jarvis-note-dates/{validate_brain_name(brain_name)}/{digest}")

    def personal_note_date(self, brain_name: str, rel_path: str, st: os.stat_result) -> float | None:
        if not rel_path.startswith(f"{PERSONAL_NOTES_DIR}/") or Path(rel_path).suffix.lower() not in {".md", ".markdown"}:
            return None
        try:
            value = float(self._personal_note_date_path(brain_name, rel_path).read_text(encoding="ascii"))
            if 0 < value < float("inf"):
                return value
        except (OSError, ValueError):
            pass
        return getattr(st, "st_birthtime", st.st_mtime)

    def create_personal_note(self, brain_name: str, title: str, content: str) -> str:
        """Create one Markdown note in the active vault; never replace an existing file."""
        title = title.strip()
        if title.lower().endswith((".md", ".markdown")):
            title = title.rsplit(".", 1)[0].strip()
        if (
            not title or title.startswith(".") or title.endswith(".")
            or len(title.encode("utf-8")) > 200
            or re.search(r'[<>:"/\\|?*\x00-\x1f\x7f]', title)
            or re.fullmatch(r"(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])", title.split(".")[0])
        ):
            raise ValueError("Use a note title, not a folder or file path.")
        rel_path = f"{PERSONAL_NOTES_DIR}/{title}.md"
        with self._note_write_lock:
            root = self.brain_path(brain_name).resolve()
            target = safe_resolve(root, rel_path)
            if target != root / rel_path or any(
                (root / part).is_symlink() for part in ("wiki", PERSONAL_NOTES_DIR, rel_path)
            ):
                raise VaultPathError("Personal notes folder must not be redirected.")
            self._guard_note_recreation(brain_name, root, target)
            if target.exists():
                raise VaultConflictError("A note with this title already exists.")
            date_path = self._personal_note_date_path(brain_name, rel_path)
            date_path.parent.mkdir(parents=True, exist_ok=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent,
                                             prefix=".jarvis-note-", delete=False) as handle:
                tmp = Path(handle.name)
                try:
                    handle.write(content or f"# {title}\n\n")
                    handle.close()
                    date_path.write_text(str(time.time()), encoding="ascii")
                    try:
                        os.link(tmp, target)
                    except OSError as exc:
                        date_path.unlink(missing_ok=True)
                        if not isinstance(exc, FileExistsError):
                            raise
                        raise VaultConflictError("A note with this title already exists.") from exc
                finally:
                    tmp.unlink(missing_ok=True)
        return rel_path

    def write_text_safe(
        self,
        brain_name: str,
        rel_path: str,
        content: str,
        *,
        expected_mtime: float | None = None,
        expected_sha256: str | None = None,
        preserve_note_date: bool = False,
        expected_missing: bool = False,
    ) -> Path:
        """Conflict-safe write that rejects overwriting external Obsidian edits."""
        with self._note_write_lock:
            return self._write_text_checked(brain_name, rel_path, content, expected_mtime, expected_sha256,
                                            preserve_note_date, expected_missing)

    def _write_text_checked(self, brain_name, rel_path, content, expected_mtime, expected_sha256,
                            preserve_note_date=False, expected_missing=False) -> Path:
        root = self.brain_path(brain_name)
        target = safe_resolve(root, rel_path)
        self._guard_note_recreation(brain_name, root, target)
        if expected_missing and (expected_mtime is not None or expected_sha256 is not None):
            raise ValueError("Specify either expected missing or an existing version")
        if expected_missing and (target.exists() or target != root / rel_path):
            raise VaultConflictError("The note already exists. No file was overwritten.")
        if (expected_mtime is not None or expected_sha256 is not None) and not target.exists():
            raise VaultConflictError(
                f"Conflict detected for '{rel_path}': file was deleted or moved externally."
            )
        if target.exists():
            if expected_mtime is not None:
                actual_mtime = target.stat().st_mtime
                if abs(actual_mtime - float(expected_mtime)) > 1e-3:
                    raise VaultConflictError(
                        f"Conflict detected for '{rel_path}': file modified externally (mtime {actual_mtime:.3f} != {expected_mtime:.3f})."
                    )
            if expected_sha256 is not None:
                actual_sha = hashlib.sha256(target.read_bytes()).hexdigest()
                if actual_sha != expected_sha256:
                    raise VaultConflictError(
                        f"Conflict detected for '{rel_path}': file content changed externally."
                    )
        if preserve_note_date and target.is_file():
            created = self.personal_note_date(brain_name, rel_path, target.stat())
            if created is not None:
                date_path = self._personal_note_date_path(brain_name, rel_path)
                date_path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with date_path.open("x", encoding="ascii") as handle:
                        handle.write(str(created))
                except FileExistsError:
                    pass
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent,
                                         prefix=".jarvis-note-", delete=False) as handle:
            tmp = Path(handle.name)
            try:
                handle.write(content)
                if target.is_file():
                    os.fchmod(handle.fileno(), target.stat().st_mode & 0o777)
                handle.close()
                if expected_missing:
                    try:
                        os.link(tmp, target)
                    except FileExistsError as exc:
                        raise VaultConflictError("The note already exists. No file was overwritten.") from exc
                else:
                    tmp.replace(target)
            finally:
                tmp.unlink(missing_ok=True)
        return target

    def write_bytes(self, brain_name: str, rel_path: str, data: bytes) -> Path:
        root = self.brain_path(brain_name)
        target = safe_resolve(root, rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    def _inspect(self, root: Path) -> BrainInfo:
        note_count = sum(1 for p in root.rglob("*.md") if ".git" not in p.parts)
        return BrainInfo(
            name=root.name,
            path=root,
            is_git_repo=(root / ".git").exists(),
            note_count=note_count,
        )

    def _init_git_repo(self, root: Path) -> bool:
        try:
            subprocess.run(["git", "init", "-q"], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Jarvis OS"], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "jarvis@local"], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "add", "."], cwd=root, check=True, capture_output=True)
            subprocess.run(
                ["git", "commit", "-q", "-m", "chore: initialize Second Brain vault"],
                cwd=root,
                check=True,
                capture_output=True,
            )
            return True
        except (OSError, subprocess.CalledProcessError):
            return (root / ".git").exists()

    def _commit_if_dirty(self, root: Path, message: str) -> None:
        try:
            status = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
            )
            if not status.stdout.strip():
                return
            subprocess.run(["git", "add", "."], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-q", "-m", message], cwd=root, check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            pass

    def get_git_remote_status(self, brain_name: str) -> dict[str, Any]:
        """Check the status of the remote origin for the specified brain vault."""
        root = self.brain_path(brain_name)
        if not (root / ".git").exists():
            return {
                "is_git": False,
                "configured": False,
                "remote_url": "",
                "branch": "",
                "ahead": 0,
                "behind": 0,
                "clean": True,
            }

        remote_url = ""
        try:
            res = subprocess.run(
                ["git", "remote", "get-url", "origin"],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=5.0,
            )
            if res.returncode == 0:
                remote_url = res.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass

        branch = "main"
        try:
            res_branch = subprocess.run(
                ["git", "branch", "--show-current"],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=5.0,
            )
            if res_branch.returncode == 0 and res_branch.stdout.strip():
                branch = res_branch.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass

        is_clean = True
        try:
            res_status = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=5.0,
            )
            is_clean = not bool(res_status.stdout.strip())
        except (OSError, subprocess.SubprocessError):
            pass

        ahead, behind = 0, 0
        if remote_url:
            try:
                res_counts = subprocess.run(
                    ["git", "rev-list", "--left-right", "--count", f"origin/{branch}...HEAD"],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                )
                if res_counts.returncode == 0 and res_counts.stdout.strip():
                    parts = res_counts.stdout.strip().split()
                    if len(parts) >= 2:
                        behind = int(parts[0])
                        ahead = int(parts[1])
            except (OSError, subprocess.SubprocessError, ValueError):
                pass

        return {
            "is_git": True,
            "configured": bool(remote_url),
            "remote_url": remote_url,
            "branch": branch,
            "ahead": ahead,
            "behind": behind,
            "clean": is_clean,
        }

    def configure_git_remote(self, brain_name: str, remote_url: str) -> dict[str, Any]:
        """Set or update origin remote URL for the brain vault."""
        root = self.brain_path(brain_name)
        if not (root / ".git").exists():
            self._init_git_repo(root)

        clean_url = (remote_url or "").strip()
        if not clean_url:
            try:
                subprocess.run(["git", "remote", "remove", "origin"], cwd=root, capture_output=True, timeout=5.0)
            except (OSError, subprocess.SubprocessError):
                pass
            return self.get_git_remote_status(brain_name)

        if (
            clean_url.startswith("-")
            or any(ch in clean_url for ch in ("\n", "\r", "\x00"))
            or not (
                clean_url.startswith(("https://", "http://", "ssh://"))
                or re.match(r"^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+:[A-Za-z0-9_./-]+$", clean_url)
            )
        ):
            raise ValueError("Unsupported or unsafe Git remote URL (only https://, http://, ssh://, or git@host:path allowed)")

        set_res = subprocess.run(
            ["git", "remote", "set-url", "origin", "--", clean_url],
            cwd=root,
            capture_output=True,
            timeout=5.0,
        )
        if set_res.returncode != 0:
            subprocess.run(
                ["git", "remote", "add", "origin", "--", clean_url],
                cwd=root,
                capture_output=True,
                timeout=5.0,
            )

        return self.get_git_remote_status(brain_name)

    def sync_git_remote(self, brain_name: str, action: str = "all") -> dict[str, Any]:
        """Pull and/or push notes to the remote Git origin."""
        root = self.brain_path(brain_name)
        status = self.get_git_remote_status(brain_name)
        if not status["configured"]:
            return {
                "ok": False,
                "error": "No remote origin configured for this brain vault.",
                "status": status,
            }

        branch = status["branch"] or "main"
        self._commit_if_dirty(root, "sync(remote): auto-commit before sync")

        outputs: list[str] = []
        if action in ("pull", "all"):
            try:
                pull_res = subprocess.run(
                    ["git", "pull", "--rebase", "origin", branch],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    timeout=30.0,
                )
                if pull_res.stdout.strip():
                    outputs.append(f"Pull: {pull_res.stdout.strip()}")
                if pull_res.returncode != 0:
                    err = pull_res.stderr.strip() or "Pull failed"
                    return {"ok": False, "error": f"Git pull error: {err}", "status": self.get_git_remote_status(brain_name)}
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": f"Git pull failed: {exc}", "status": self.get_git_remote_status(brain_name)}

        if action in ("push", "all"):
            try:
                push_res = subprocess.run(
                    ["git", "push", "-u", "origin", branch],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    timeout=30.0,
                )
                if push_res.stdout.strip():
                    outputs.append(f"Push: {push_res.stdout.strip()}")
                if push_res.returncode != 0:
                    err = push_res.stderr.strip() or "Push failed"
                    return {"ok": False, "error": f"Git push error: {err}", "status": self.get_git_remote_status(brain_name)}
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": f"Git push failed: {exc}", "status": self.get_git_remote_status(brain_name)}

        return {
            "ok": True,
            "action": action,
            "message": " | ".join(outputs) or "Sync complete up-to-date",
            "status": self.get_git_remote_status(brain_name),
        }
