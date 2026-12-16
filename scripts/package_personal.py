"""Build a deterministic Personal Linux source candidate from HEAD, never the work tree."""

import argparse
import hashlib
import io
import json
import re
import subprocess
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
CORE = {
    "LICENSE", "run.sh", "cli/jarvis_mcp_bridge.py", "backend/requirements.txt",
    "dashboard/index.html", "dashboard/package.json", "dashboard/package-lock.json",
    "dashboard/tsconfig.json", "dashboard/vite.config.ts",
    "scripts/backup_cron.py", "scripts/install.sh", "scripts/check_personal.py",
    "deploy/systemd/jarvis.service", "deploy/systemd/jarvis-backup.service", "deploy/systemd/jarvis-backup.timer",
    "prompts/kernel.md", "prompts/voice_kernel.md", "system/mcp-catalog.json", "system/templates/Projects.base",
    "docs/production/PERSONAL_RELEASE.md",
}
REQUIRED = CORE | {
    "backend/app/main.py", "backend/app/brain/voice_rows.py", "backend/app/brain/calc_rows.py",
    "backend/app/brain/personal_finance.py", "backend/app/brain/personal_knowledge.py",
    "backend/app/brain/personal_receipts.py", "backend/app/brain/personal_documents_linux.py",
    "dashboard/src/components/personal/PersonalWorkbench.tsx",
    "dashboard/src/components/personal/EstimateReceipt.tsx", "dashboard/src/components/VoiceRowReview.tsx",
}
RUNTIME = re.compile(
    r"backend/app/(?:[a-zA-Z0-9_]+/)*[a-zA-Z0-9_]+\.py"
    r"|backend/plugins_bundled/[a-z0-9-]+/plugin\.(?:py|yaml)"
    r"|dashboard/src/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_.-]+\.(?:ts|tsx|css)"
    r"|dashboard/src/i18n/(?:en|pl|ru|ui-labels)\.json"
    r"|dashboard/public/brand/[a-z-]+\.svg"
    r"|system/skills/[a-z0-9-]+/(?:LICENSE|SKILL\.md|references/[A-Z_]+\.md)"
)
# Defense in depth for accidentally committed material, not a substitute for CI Gitleaks.
PRIVATE = re.compile(
    rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"
    rb"|(?:gh[pousr]_|github_pat_|sk-(?:proj-)?|AIza|AKIA)[A-Za-z0-9_-]{24,}"
    rb"|(?<![\w.])(?!your\.email@)[\w.+-]+@(?:gmail|yandex|mail|outlook)\.(?:com|ru)\b"
    rb"|https?://[^/\s]+\.duckdns\.org\b|/(?-i:Users)/[^/\s]+/", re.I,
)


def allowed(path: str) -> bool:
    if any(part.startswith(".") or part in {"state", "brains", "backups", "node_modules", "__pycache__"}
           for part in PurePosixPath(path).parts):
        return False
    return path in CORE or RUNTIME.fullmatch(path) is not None


def source(revision: str) -> dict[str, tuple[int, bytes]]:
    raw = subprocess.check_output(["git", "archive", "--format=tar", revision], cwd=ROOT)
    files = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        for item in archive:
            if item.isdir() or not allowed(item.name):
                continue
            if not item.isfile():
                raise ValueError(f"Unexpected link in Personal runtime: {item.name}")
            content = archive.extractfile(item).read()
            if PRIVATE.search(content):
                raise ValueError(f"Private material detected: {item.name}")
            files[item.name] = (0o755 if item.mode & 0o111 else 0o644, content)
    if missing := REQUIRED.difference(files):
        raise ValueError(f"Missing Personal runtime files: {sorted(missing)}")
    return files


def package(revision: str) -> bytes:
    files = source(revision)
    manifest = {
        "product": "Jarvis Personal", "platform": "linux", "format": 1, "commit": revision,
        "sha256": {name: hashlib.sha256(data).hexdigest() for name, (_, data) in files.items()},
    }
    files["release.json"] = (0o644, (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode())
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w") as archive:
        for name, (mode, data) in sorted(files.items()):
            info = zipfile.ZipInfo(name)  # fixed ZIP epoch
            info.create_system = 3
            info.external_attr = (0o100000 | mode) << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    return target.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="NEW output directory")
    args = parser.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    data = package(revision)
    args.output.mkdir(parents=True, exist_ok=False)
    path = args.output / f"Jarvis-Personal-{revision}.zip"
    path.write_bytes(data)
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_suffix(".zip.sha256").write_text(f"{checksum}  {path.name}\n")
    print(f"{checksum}  {path}")


if __name__ == "__main__":
    main()
