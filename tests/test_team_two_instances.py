"""Exercise two separate Jarvis data roots with one common team directory link."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.container import AppContainer
from app.main import create_app


def test_team_link_does_not_join_personal_installs(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    origin = "https://team.example.test"
    monkeypatch.setenv("JARVIS_TEAM_WORKSPACE_URL", origin)
    monkeypatch.delenv("JARVIS_ADMIN_USER", raising=False)
    monkeypatch.delenv("JARVIS_ADMIN_PASSWORD", raising=False)

    def instance(name: str) -> AppContainer:
        return AppContainer.build(
            code_dir=project_root,
            state_dir=tmp_path / name / "state",
            brains_dir=tmp_path / name / "brains",
            host="127.0.0.1",
            port=7777,
            force_login=True,
        )

    apps = [create_app(instance(name), enable_scheduler=False) for name in ("alpha", "beta")]
    with TestClient(apps[0]) as a, TestClient(apps[1]) as b:
        assert a.get("/api/system/status").status_code == 401
        assert b.get("/api/system/status").status_code == 401

        for name, client in (("alpha", a), ("beta", b)):
            response = client.post(
                "/api/auth/setup", json={"username": name, "password": f"Pilot-fixture-{name}-123"},
            )
            assert response.status_code == 200, response.text
            client.headers["Authorization"] = f"Bearer {response.json()['token']}"

        for client in (a, b):
            result = client.get("/api/system/status")
            assert result.status_code == 200
            assert result.json()["team"] == {"workspace_url": origin}

        assert a.headers["Authorization"] != b.headers["Authorization"]
        assert b.get(
            "/api/system/status", headers={"Authorization": a.headers["Authorization"]},
        ).status_code == 401

        sessions: dict[str, str] = {}
        notes: dict[str, str] = {}
        for name, client in (("alpha", a), ("beta", b)):
            note = client.post(
                "/api/brain/notes", json={"title": f"Pilot {name} note", "content": f"Fixture {name}"},
            )
            assert note.status_code == 201, note.text
            notes[name] = note.json()["path"]
            session = client.post("/api/sessions", json={"title": f"Pilot {name} session"})
            assert session.status_code == 200, session.text
            sessions[name] = session.json()["id"]

        assert a.get(f"/api/sessions/{sessions['alpha']}").status_code == 200
        assert b.get(f"/api/sessions/{sessions['beta']}").status_code == 200
        assert a.get(f"/api/sessions/{sessions['beta']}").status_code == 404
        assert b.get(f"/api/sessions/{sessions['alpha']}").status_code == 404

        for name, other, client in (("alpha", "beta", a), ("beta", "alpha", b)):
            result = client.get("/api/brain/notes")
            assert result.status_code == 200
            visible = {row["path"] for row in result.json()["notes"]}
            assert notes[name] in visible
            assert notes[other] not in visible
