"""Python bridge wrapper around citrolabs/ego-lite (`ego-browser nodejs` v2 TaskSpace API)."""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger("jarvis.ego_bridge")

_RESULT_MARKER = "__EGO_BRIDGE_JSON__:"


class EgoBridgeError(RuntimeError):
    """Base error raised by EgoBrowserBridge operations."""


class EgoNotInstalledError(EgoBridgeError):
    """Raised when the ego-browser binary / ego lite.app cannot be found."""


class EgoTimeoutError(EgoBridgeError):
    """Raised when an ego-browser invocation exceeds timeout_s."""


def resolve_ego_binary(explicit_bin: str | Path | None = None) -> Path:
    """Locate the `ego-browser` executable from explicit path, env, PATH, or macOS app bundle."""
    candidates: list[Path] = []
    if explicit_bin:
        candidates.append(Path(explicit_bin).expanduser())
    env_bin = os.getenv("EGO_BROWSER_BIN", "").strip()
    if env_bin:
        candidates.append(Path(env_bin).expanduser())

    local_bin = Path.home() / ".local" / "bin" / "ego-browser"
    candidates.append(local_bin)

    which_hit = shutil.which("ego-browser")
    if which_hit:
        candidates.append(Path(which_hit))

    for app_root in (Path("/Applications/ego lite.app"), Path.home() / "Applications" / "ego lite.app"):
        frameworks = app_root / "Contents" / "Frameworks"
        if frameworks.is_dir():
            candidates.extend(frameworks.glob("*.framework/Versions/Current/Helpers/ego-browser"))

    for cand in candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            return cand.resolve()

    raise EgoNotInstalledError(
        "ego-browser executable not found. Install ego lite via `./scripts/run_ego_browser.sh --install` "
        "(https://lite.ego.app/), finish GUI onboarding, or set EGO_BROWSER_BIN."
    )


def _validate_url(url: str) -> str:
    clean = (url or "").strip()
    parsed = urlparse(clean)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Unsupported or invalid URL for ego-browser: {url!r}")
    return clean


@dataclass
class EgoBridgeConfig:
    space_name: str = ""
    binary_path: str | Path | None = None
    default_timeout_s: float = 30.0
    max_snapshot_chars: int = 24_000


class EgoBrowserBridge:
    """Managed session bridge to `ego-browser nodejs` using persistent TaskSpaces."""

    def __init__(
        self,
        *,
        space_name: str = "",
        binary_path: str | Path | None = None,
        default_timeout_s: float = 30.0,
        max_snapshot_chars: int = 24_000,
    ) -> None:
        self.space_name = space_name.strip() or f"jarvis-dev-{uuid.uuid4().hex[:8]}"
        self._explicit_bin = binary_path
        self._binary: Path | None = None
        self.default_timeout_s = float(default_timeout_s)
        self.max_snapshot_chars = int(max_snapshot_chars)
        self._session_started = False
        self._closed = False
        self._active_procs: set[subprocess.Popen[str]] = set()

    def __enter__(self) -> "EgoBrowserBridge":
        self.start_session()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _ensure_binary(self) -> Path:
        if self._binary is None:
            self._binary = resolve_ego_binary(self._explicit_bin)
        return self._binary

    def _run_js(self, js_body: str, *, timeout_s: float | None = None) -> dict[str, Any]:
        binary = self._ensure_binary()
        timeout = float(timeout_s or self.default_timeout_s)
        script = (
            "const __out = async () => {\n"
            f"{js_body}\n"
            "};\n"
            "__out().then((res) => {\n"
            f"  console.log({json.dumps(_RESULT_MARKER)} + JSON.stringify(res ?? {{}}));\n"
            "}).catch((err) => {\n"
            "  console.error(err && err.stack ? err.stack : String(err));\n"
            "  process.exit(1);\n"
            "});\n"
        )

        proc = subprocess.Popen(
            [str(binary), "nodejs"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self._active_procs.add(proc)
        try:
            stdout, stderr = proc.communicate(input=script, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            logger.error("ego-browser timed out after %.1fs; killing process pid=%s", timeout, proc.pid)
            proc.kill()
            proc.communicate()
            raise EgoTimeoutError(f"ego-browser timed out after {timeout:.1f}s") from exc
        except BaseException:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
            raise
        finally:
            self._active_procs.discard(proc)

        if proc.returncode != 0:
            err_msg = (stderr or stdout or "").strip()
            logger.error("ego-browser exited with code %s: %s", proc.returncode, err_msg[:400])
            raise EgoBridgeError(f"ego-browser failed (exit={proc.returncode}): {err_msg[:400]}")

        for line in reversed((stdout or "").splitlines()):
            if line.startswith(_RESULT_MARKER):
                raw_json = line[len(_RESULT_MARKER) :]
                parsed = json.loads(raw_json)
                return parsed if isinstance(parsed, dict) else {"value": parsed}

        return {"raw_stdout": (stdout or "").strip()}

    def start_session(self, *, reuse_existing: bool = True) -> dict[str, Any]:
        """Initialize or attach to an ego-lite TaskSpace inheriting the user's logged-in browser profile."""
        logger.info("Starting ego-browser session (space=%s, reuse=%s)", self.space_name, reuse_existing)
        open_fn = "useTaskSpace" if reuse_existing else "createTaskSpace"
        js = f"""
let task;
try {{
  task = await {open_fn}({json.dumps(self.space_name)});
}} catch (_) {{
  task = await createTaskSpace({json.dumps(self.space_name)});
}}
const page = task.page("p1");
const tabs = await task.tabs();
return {{ space: {json.dumps(self.space_name)}, tab_count: Array.isArray(tabs) ? tabs.length : 1, url: page.url ? page.url() : "" }};
"""
        res = self._run_js(js)
        self._session_started = True
        self._closed = False
        return res

    def navigate(self, url: str, *, page_label: str = "p1", timeout_s: float | None = None) -> dict[str, Any]:
        """Navigate the active TaskSpace Page to `url` (supports localhost:PORT and https://...)."""
        clean_url = _validate_url(url)
        if not self._session_started:
            self.start_session()
        logger.info("Navigating space=%s page=%s -> %s", self.space_name, page_label, clean_url)
        js = f"""
const task = await useTaskSpace({json.dumps(self.space_name)});
const page = task.page({json.dumps(page_label)});
await page.goto({json.dumps(clean_url)});
const title = await page.evaluate(() => document.title || "");
const currentUrl = await page.evaluate(() => window.location.href || "");
let events = [];
if (typeof page.events === "function") {{
  try {{ events = await page.events(); }} catch (_) {{ events = []; }}
}}
return {{ url: currentUrl, title, event_count: Array.isArray(events) ? events.length : 0, events: (events || []).slice(-25) }};
"""
        return self._run_js(js, timeout_s=timeout_s)

    def get_dom_snapshot(self, *, page_label: str = "p1", max_chars: int | None = None) -> str:
        """Capture ego-browser's lightweight structured DOM + text snapshot, bounded for AI token efficiency."""
        if not self._session_started:
            self.start_session()
        limit = int(max_chars or self.max_snapshot_chars)
        logger.info("Capturing DOM snapshot (space=%s, page=%s, max_chars=%d)", self.space_name, page_label, limit)
        js = f"""
const task = await useTaskSpace({json.dumps(self.space_name)});
const page = task.page({json.dumps(page_label)});
const snap = await page.snapshot();
return {{ snapshot: typeof snap === "string" ? snap : JSON.stringify(snap) }};
"""
        res = self._run_js(js)
        snap = str(res.get("snapshot") or "")
        if len(snap) > limit:
            return snap[:limit] + f"\n...[truncated {len(snap) - limit} chars]"
        return snap

    def get_console_and_page_errors(self, *, page_label: str = "p1") -> dict[str, Any]:
        """Collect console/page errors and root render telemetry from the active page."""
        if not self._session_started:
            self.start_session()
        logger.info("Inspecting page events and render metrics (space=%s, page=%s)", self.space_name, page_label)
        js = f"""
const task = await useTaskSpace({json.dumps(self.space_name)});
const page = task.page({json.dumps(page_label)});
let events = [];
if (typeof page.events === "function") {{
  try {{ events = await page.events(); }} catch (_) {{ events = []; }}
}}
const domStats = await page.evaluate(() => ({{
  title: document.title || "",
  url: window.location.href || "",
  bodyTextLen: (document.body?.innerText || "").trim().length,
  rootHtmlLen: (document.querySelector("#root, main, #app")?.innerHTML || "").length,
  scrollOverflowX: document.documentElement.scrollWidth > window.innerWidth,
}}));
return {{ dom: domStats, events: (events || []).slice(-50) }};
"""
        return self._run_js(js)

    def take_screenshot(self, path: str | Path, *, page_label: str = "p1") -> Path:
        """Capture a visual screenshot of `page_label` to an absolute path and verify it was written."""
        if not self._session_started:
            self.start_session()
        abs_path = Path(path).expanduser().resolve()
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        logger.info("Taking screenshot -> %s (space=%s, page=%s)", abs_path, self.space_name, page_label)
        js = f"""
const task = await useTaskSpace({json.dumps(self.space_name)});
const page = task.page({json.dumps(page_label)});
const saved = await page.screenshot({{ path: {json.dumps(str(abs_path))} }});
return {{ path: String(saved || {json.dumps(str(abs_path))}) }};
"""
        res = self._run_js(js)
        out = Path(str(res.get("path") or abs_path)).expanduser().resolve()
        if not out.is_file():
            raise EgoBridgeError(f"Screenshot command completed, but file was not created at {out}")
        return out

    def close(self, *, keep_pages: list[str] | tuple[str, ...] = ()) -> None:
        """Finish the ego-lite TaskSpace cleanly and terminate any dangling subprocesses."""
        if self._closed:
            return
        try:
            if self._session_started and self._binary is not None:
                logger.info("Closing ego-browser session (space=%s, keep=%s)", self.space_name, list(keep_pages))
                js = f"""
const task = await useTaskSpace({json.dumps(self.space_name)});
await task.finish({{ keep: {json.dumps(list(keep_pages))} }});
return {{ closed: true }};
"""
                self._run_js(js, timeout_s=10.0)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to cleanly finish ego TaskSpace %s: %s", self.space_name, exc)
        finally:
            for proc in list(self._active_procs):
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()
                self._active_procs.discard(proc)
            self._closed = True
            self._session_started = False


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Smoke check a URL via EgoBrowserBridge")
    parser.add_argument("--url", default="http://127.0.0.1:7777", help="Target URL to inspect")
    parser.add_argument("--space", default="jarvis-ui-check", help="TaskSpace name")
    parser.add_argument("--screenshot", default="", help="Optional PNG path for visual capture")
    parser.add_argument("--timeout", type=float, default=30.0, help="Per-command timeout in seconds")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    try:
        with EgoBrowserBridge(space_name=args.space, default_timeout_s=args.timeout) as ego:
            nav = ego.navigate(args.url)
            stats = ego.get_console_and_page_errors()
            snap = ego.get_dom_snapshot(max_chars=4000)
            shot_path = str(ego.take_screenshot(args.screenshot)) if args.screenshot else ""
        print(
            json.dumps(
                {
                    "ok": True,
                    "url": nav.get("url"),
                    "title": nav.get("title"),
                    "dom": stats.get("dom"),
                    "events_count": len(stats.get("events", [])),
                    "snapshot_preview": snap[:500],
                    "screenshot": shot_path,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    except EgoBridgeError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(_main())
