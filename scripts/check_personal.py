"""Offline Linux readiness for Personal. No credentials, live accounts or downloads."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FONTS = Path("/usr/share/fonts/truetype/dejavu")
LANGUAGES = {"rus", "eng", "bel", "pol"}


def check_ocr():
    import io

    from PIL import Image, ImageDraw, ImageFont
    from app.brain.personal_documents import _linux_worker_env, recognize

    languages = subprocess.check_output(
        ["/usr/bin/tesseract", "--list-langs"], text=True, timeout=15,
        stderr=subprocess.DEVNULL, env=_linux_worker_env("ocr", "/tmp"),
    ).splitlines()
    if LANGUAGES.difference(languages):
        raise RuntimeError("Tesseract languages are missing")
    image = Image.new("RGB", (840, 160), "white")
    ImageDraw.Draw(image).text((40, 40), "ИТОГО 246.00 BYN", fill="black",
                               font=ImageFont.truetype(str(FONTS / "DejaVuSans.ttf"), 42))
    raw = io.BytesIO()
    image.save(raw, "PNG")
    if not any("246" in line["text"] for line in recognize(raw.getvalue())):
        raise RuntimeError("OCR worker did not recognize the synthetic amount")


def check_pdf():
    from app.brain.personal_documents import render

    if not all((FONTS / name).is_file() for name in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf")):
        raise RuntimeError("Required fonts missing")
    # Use the same isolated worker (python -I), not packages in the operator's user site.
    render({"client": "Тест", "currency": "BYN", "total": "1.00",
            "items": [{"name": "Замер", "quantity": "1", "price": "1.00", "total": "1.00"}]})


def check_whisper(model: str):
    from app.voice.stt import _cached_whisper

    _cached_whisper(model)


def main() -> int:
    if sys.platform != "linux":
        print("Personal client delivery requires Linux.", file=sys.stderr)
        return 1
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", PYTHON_DOTENV_DISABLED="1")
    sys.path.insert(0, str(ROOT / "backend"))
    checks = {
        "ffmpeg": lambda: subprocess.run(["ffmpeg", "-version"], capture_output=True, timeout=10, check=True),
        "Pillow, Tesseract (rus, eng, bel, pol)": check_ocr,
        "ReportLab, DejaVu Sans (regular + bold)": check_pdf,
        "Whisper base (offline cache)": lambda: check_whisper("base"),
        "Whisper tiny (offline cache)": lambda: check_whisper("tiny"),
    }
    failed = False
    for name, check in checks.items():
        try:
            check()
        except Exception as exc:
            # No package exception strings: they can contain paths, URLs or installation secrets.
            print(f"FAIL: {name} ({type(exc).__name__})", file=sys.stderr, flush=True)
            failed = True
        else:
            print(f"OK: {name}", flush=True)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
