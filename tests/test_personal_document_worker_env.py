import pytest

from app.brain.personal_documents import LocalDocumentsUnavailable, _linux_worker_env


def test_linux_ocr_uses_only_configured_local_language_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_TESSDATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")
    monkeypatch.setenv("TESSDATA_PREFIX", "/ignored")
    env = _linux_worker_env("ocr", "/work")
    assert set(env) == {"PATH", "HOME", "TMPDIR", "LANG", "TESSDATA_PREFIX"}
    assert env["TESSDATA_PREFIX"] == str(tmp_path)
    assert "TESSDATA_PREFIX" not in _linux_worker_env("pdf", "/work")


def test_linux_ocr_default_environment_and_invalid_admin_path(tmp_path, monkeypatch):
    monkeypatch.delenv("JARVIS_TESSDATA_DIR", raising=False)
    assert "TESSDATA_PREFIX" not in _linux_worker_env("ocr", "/work")
    monkeypatch.setenv("JARVIS_TESSDATA_DIR", str(tmp_path / "missing"))
    with pytest.raises(LocalDocumentsUnavailable):
        _linux_worker_env("ocr", "/work")
