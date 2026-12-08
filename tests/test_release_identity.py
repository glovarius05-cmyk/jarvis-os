from types import SimpleNamespace

from app.api.routes.health import health, version


def test_release_identity_only_exposes_a_full_git_sha(monkeypatch):
    runtime = SimpleNamespace(sessions=SimpleNamespace(fts_enabled=True))
    for invalid in ("", "bad-value", "9" * 41):
        monkeypatch.setenv("JARVIS_RELEASE_SHA", invalid)
        assert "revision" not in health(runtime)
        assert "revision" not in version()

    revision = "c0ffee" * 6 + "1234"
    monkeypatch.setenv("JARVIS_RELEASE_SHA", revision)
    assert health(runtime)["revision"] == revision
    assert version()["revision"] == revision
