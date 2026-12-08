"""Unit tests for scripts/ego_bridge.py (mocked ego-browser runtime, no GUI dependency)."""

from __future__ import annotations

import json
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from ego_bridge import (  # noqa: E402
    _RESULT_MARKER,
    EgoBridgeError,
    EgoBrowserBridge,
    EgoNotInstalledError,
    EgoTimeoutError,
    resolve_ego_binary,
)


def _make_stub_binary(tmp_path: Path) -> Path:
    stub = tmp_path / "ego-browser"
    stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    return stub


def test_resolve_ego_binary_raises_when_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EGO_BROWSER_BIN", raising=False)
    monkeypatch.setattr("shutil.which", lambda _name: None)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "nohome"))

    with pytest.raises(EgoNotInstalledError, match="ego-browser executable not found"):
        resolve_ego_binary(tmp_path / "missing-ego-browser")


def test_bridge_lifecycle_snapshot_truncation_and_screenshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = _make_stub_binary(tmp_path)
    recorded_scripts: list[str] = []

    class _FakeProc:
        def __init__(self, script_out: str) -> None:
            self.pid = 4242
            self.returncode = 0
            self._out = script_out

        def poll(self):
            return self.returncode

        def communicate(self, input: str = "", timeout: float | None = None):
            recorded_scripts.append(input)
            if "page.snapshot()" in input:
                payload = {"snapshot": "LINE\n" * 50}
            elif "page.screenshot" in input:
                shot_file = tmp_path / "shots" / "ui.png"
                shot_file.parent.mkdir(parents=True, exist_ok=True)
                shot_file.write_bytes(b"\x89PNG\r\n\x1a\n")
                payload = {"path": str(shot_file)}
            elif "page.goto" in input:
                payload = {"url": "http://127.0.0.1:7777/", "title": "Jarvis OS", "event_count": 0, "events": []}
            elif "task.finish" in input:
                payload = {"closed": True}
            else:
                payload = {"space": "test-space", "tab_count": 1, "url": ""}
            return (f"{_RESULT_MARKER}{json.dumps(payload)}\n", "")

        def kill(self) -> None:
            self.returncode = -9

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: _FakeProc(""))

    with EgoBrowserBridge(space_name="test-space", binary_path=stub, max_snapshot_chars=40) as ego:
        nav = ego.navigate("http://127.0.0.1:7777")
        assert nav["title"] == "Jarvis OS"

        snap = ego.get_dom_snapshot()
        assert "[truncated " in snap
        assert len(snap) < 100

        shot = ego.take_screenshot(tmp_path / "shots" / "ui.png")
        assert shot.is_file()

    assert any("createTaskSpace" in s or "useTaskSpace" in s for s in recorded_scripts)
    assert any("task.finish" in s for s in recorded_scripts)


def test_bridge_handles_timeout_and_kills_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = _make_stub_binary(tmp_path)
    killed = {"flag": False}

    class _TimeoutProc:
        def __init__(self) -> None:
            self.pid = 9999
            self.returncode = None

        def poll(self):
            return self.returncode

        def communicate(self, input: str = "", timeout: float | None = None):
            if not killed["flag"]:
                raise subprocess.TimeoutExpired(cmd="ego-browser", timeout=timeout or 1.0)
            return ("", "")

        def kill(self) -> None:
            killed["flag"] = True
            self.returncode = -9

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: _TimeoutProc())

    ego = EgoBrowserBridge(space_name="timeout-space", binary_path=stub, default_timeout_s=0.5)
    with pytest.raises(EgoTimeoutError, match="timed out"):
        ego.start_session()
    assert killed["flag"] is True


def test_bridge_rejects_invalid_url_scheme(tmp_path: Path) -> None:
    stub = _make_stub_binary(tmp_path)
    ego = EgoBrowserBridge(space_name="bad-url", binary_path=stub)
    with pytest.raises(ValueError, match="Unsupported or invalid URL"):
        ego.navigate("file:///etc/passwd")


def test_bridge_raises_on_nonzero_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = _make_stub_binary(tmp_path)

    class _FailProc:
        pid = 5555
        returncode = 2

        def poll(self):
            return self.returncode

        def communicate(self, input: str = "", timeout: float | None = None):
            return ("", "ego lite daemon is not running")

        def kill(self) -> None:
            pass

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: _FailProc())

    ego = EgoBrowserBridge(space_name="fail-space", binary_path=stub)
    with pytest.raises(EgoBridgeError, match="daemon is not running"):
        ego.start_session()
