"""Offline PDF and OCR using fixed local workers. No cloud fallback."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path
from threading import BoundedSemaphore, Lock
from typing import Literal


class LocalDocumentsUnavailable(Exception):
    pass


class InvalidImage(Exception):
    pass


# A fresh private directory per server process. Never run a previously persisted
# binary from the vault, web uploads, or project state. The compiler sees no input data.
_BUILD = Lock()
_NATIVE_SLOTS = BoundedSemaphore(2)
_ENV = {key: os.environ[key] for key in ("HOME", "TMPDIR", "LANG") if key in os.environ}
_ENV["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"


@lru_cache(maxsize=1)
def _build() -> tempfile.TemporaryDirectory:
    if sys.platform != "darwin" or not Path("/usr/bin/swiftc").exists():
        raise LocalDocumentsUnavailable
    work = tempfile.TemporaryDirectory(prefix="jarvis-personal-")
    source = Path(__file__).with_suffix(".swift")
    try:
        subprocess.run(
            ["/usr/bin/swiftc", str(source), "-o", "documents"],
            env=_ENV, cwd=work.name, timeout=80, check=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        work.cleanup()
        raise LocalDocumentsUnavailable from None
    return work


def _linux_worker_env(action: Literal["ocr", "pdf"], work: str) -> dict[str, str]:
    env = {"PATH": _ENV["PATH"], "HOME": work, "TMPDIR": work, "LANG": "C.UTF-8"}
    if action == "ocr" and (directory := os.getenv("JARVIS_TESSDATA_DIR")):
        # Optional administrator-supplied model directory. Never forward any
        # provider keys or inherit the rest of the server's environment.
        path = Path(directory)
        if not path.is_absolute() or not path.is_dir():
            raise LocalDocumentsUnavailable
        env["TESSDATA_PREFIX"] = str(path)
    return env


def _run(action: Literal["ocr", "pdf"], data: bytes) -> bytes:
    try:
        if not _NATIVE_SLOTS.acquire(blocking=False):
            raise LocalDocumentsUnavailable
        try:
            if sys.platform.startswith("linux"):
                with tempfile.TemporaryDirectory(prefix="jarvis-documents-linux-") as work:
                    result = subprocess.run(
                        [sys.executable, "-I", "-B", str(Path(__file__).with_name("personal_documents_linux.py")), action],
                        cwd=work, env=_linux_worker_env(action, work),
                        timeout=60 if action == "ocr" else 35, input=data,
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    )
            else:
                with _BUILD:
                    work = _build()
                result = subprocess.run(
                    [str(Path(work.name) / "documents"), action],
                    cwd=work.name, env=_ENV, timeout=60 if action == "ocr" else 35, input=data,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                )
        finally:
            _NATIVE_SLOTS.release()
    except (OSError, subprocess.SubprocessError):
        raise LocalDocumentsUnavailable from None
    if action == "ocr" and result.returncode == 2:
        raise InvalidImage
    if result.returncode or not result.stdout:
        raise LocalDocumentsUnavailable
    return result.stdout


def recognize(data: bytes) -> list[dict]:
    return json.loads(_run("ocr", data))


def render(estimate: dict) -> bytes:
    data = _run("pdf", json.dumps(estimate, ensure_ascii=False).encode())
    if not data.startswith(b"%PDF-"):
        raise LocalDocumentsUnavailable
    return data
