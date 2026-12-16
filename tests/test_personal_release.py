"""Release acceptance: only reviewed runtime paths, stable hashes, no private state."""
import hashlib
import importlib.util
import io
import json
import subprocess
import zipfile
from pathlib import Path

import pytest


def load(name):
    path = Path(__file__).resolve().parents[1] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pack = load("package_personal")
check = load("check_personal")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(pack, "ROOT", tmp_path)
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    for file in pack.REQUIRED | {
        ".env", "backend/app/.env", "backend/app/brains/private.py", "dashboard/dist/index.js",
        "scripts/local_oauth_relay.py", "state/app.db", "system/skills/debug/config.json",
        "backend/app/credentials.json", "dashboard/src/.hidden.ts", "mobile/key.keystore",
    }:
        path = tmp_path / file
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(file)
    (tmp_path / "scripts/install.sh").chmod(0o755)
    return tmp_path


def commit(root):
    subprocess.run(["git", "add", "-A", "-f"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=QA", "-c", "user.email=test@example.invalid",
                    "commit", "-qm", "fixture"], cwd=root, check=True)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()


def test_reproducible_package_uses_only_allowed_blobs_from_commit(repo):
    revision = commit(repo)
    candidate = pack.package(revision)
    (repo / "backend/app/main.py").write_text("local changes")
    assert pack.package(revision) == candidate
    with zipfile.ZipFile(io.BytesIO(candidate)) as archive:
        assert set(archive.namelist()) == pack.REQUIRED | {"release.json"}
        manifest = json.loads(archive.read("release.json"))
        assert manifest["commit"] == revision
        assert manifest["sha256"] == {p: hashlib.sha256(archive.read(p)).hexdigest() for p in pack.REQUIRED}
        assert archive.getinfo("scripts/install.sh").external_attr >> 16 & 0o111


@pytest.mark.parametrize("problem", ["missing", "link", "secret"])
def test_missing_current_feature_symlink_and_embedded_secret_stop_build(repo, problem):
    path = repo / "backend/app/brain/personal_receipts.py"
    if problem == "secret":
        path.write_text("PRIVATE = 'user@gmail.com'")
    else:
        path.unlink()
        if problem == "link":
            path.symlink_to(repo / ".env")
    with pytest.raises(ValueError):
        pack.package(commit(repo))


def test_missing_whisper_blocks_linux_without_network_or_logging_secrets(monkeypatch, capsys):
    monkeypatch.setattr(check.sys, "platform", "linux")
    monkeypatch.setattr(check.subprocess, "run", lambda *a, **kw: None)
    monkeypatch.setattr(check, "check_ocr", lambda: None)
    monkeypatch.setattr(check, "check_pdf", lambda: None)
    seen = []

    def load_model(size):
        seen.append(size)
        assert check.os.environ["HF_HUB_OFFLINE"] == "1"
        if size == "base":
            raise FileNotFoundError("test-secret")

    for key in ("HF_HUB_OFFLINE", "HF_HUB_DISABLE_TELEMETRY", "PYTHON_DOTENV_DISABLED"):
        monkeypatch.setenv(key, "0")
    monkeypatch.setattr(check, "check_whisper", load_model)
    monkeypatch.setattr(check.sys, "path", list(check.sys.path))
    assert check.main() == 1 and seen == ["base", "tiny"]
    error = capsys.readouterr().err
    assert "base" in error and "test-secret" not in error


def test_missing_language_rejected_even_when_binary_is_present(monkeypatch):
    monkeypatch.setattr(check.subprocess, "check_output", lambda *a, **kw: "eng\nrus\npol\n")
    with pytest.raises(RuntimeError, match="languages"):
        check.check_ocr()
