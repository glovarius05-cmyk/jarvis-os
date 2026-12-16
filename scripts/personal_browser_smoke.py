"""Run existing synthetic browser acceptance against a fresh Personal installation."""

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1] / "tests"


def run(root: Path, dist: Path, chromium: str):
    def node(test, *args):
        subprocess.run(["node", TESTS / f"personal_{test}.cjs", *args], check=True, timeout=180)

    with tempfile.TemporaryDirectory(prefix="personal-browser-") as tmp:
        folder = Path(tmp)
        images, state, audio = folder / "images", folder / "qa", folder / "silence.wav"
        # No microphone in the Linux browser gate. The existing test launcher expects a WAV.
        with wave.open(str(audio), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "NONE"))
            wav.writeframes(bytes(32000))
        node("workbench_assets", images, chromium)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = str(sock.getsockname()[1])
        cmd = [sys.executable, TESTS / "personal_voice_row_qa.py", state, dist,
               "--backend", root / "backend", "--workbench", "--port", port]
        # Never use system HTTP proxies even for the fixture's health check.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        server = subprocess.Popen(cmd)
        try:
            deadline = time.monotonic() + 50
            while server.poll() is None and time.monotonic() < deadline:
                if (state / "fixture.json").is_file():
                    try:
                        with opener.open(f"http://127.0.0.1:{port}/api/health", timeout=1) as response:
                            if response.headers.get("X-Personal-Row-QA") == json.loads(
                                (state / "fixture.json").read_text()
                            )["marker"]:
                                break
                    except (OSError, ValueError):
                        pass
                time.sleep(.25)
            else:
                raise RuntimeError("Isolated browser fixture did not start")
            node("dictation_navigation_browser", port, state, chromium)
            node("voice_row_currencies_browser", port, state, chromium, "comma-review")
            for case in ("estimate-prices", "knowledge", "receipt"):
                node("workbench_browser", port, state, images, audio, chromium, case)
            text = subprocess.check_output(["pdftotext", "-layout", state / "Смета-300-BYN.pdf", "-"],
                                           encoding="utf-8", timeout=15)
            if not all(word in text for word in ("Север", "монтаж", "выезд", "300.00 BYN")):
                raise RuntimeError("Missing Cyrillic text or total in downloaded PDF")
            print("PASS downloaded 300 BYN PDF contains client, both items and exact total")
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Source tree extracted from the candidate archive")
    parser.add_argument("--dist", type=Path, help="Default: ROOT/dashboard/dist")
    parser.add_argument("--chromium", default=os.getenv("CHROMIUM"))
    args = parser.parse_args()
    executable = args.chromium or subprocess.check_output(
        ["node", "-p", "require('playwright').chromium.executablePath()"], text=True
    ).strip()
    run(args.root.resolve(), args.dist or args.root / "dashboard/dist", executable)
