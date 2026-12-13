import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.brain.vault import VaultConflictError, VaultManager, VaultPathError


class PersonalNotesTest(unittest.TestCase):
    def test_routes_creation_collision_and_date(self):
        with TemporaryDirectory() as tmp:
            vaults = VaultManager(Path(tmp))
            brain = "Brain Default"
            vaults.ensure_brain(brain, init_git=False)
            with patch("app.brain.vault.time.time", return_value=42.0):
                path = vaults.create_personal_note(brain, "План.md", "")
            self.assertEqual(path, "wiki/notes/План.md")
            self.assertEqual(vaults.read_text(brain, path), "# План\n\n")
            with self.assertRaises(VaultConflictError):
                vaults.create_personal_note(brain, "План", "overwrite")
            self.assertEqual(vaults.read_text(brain, path), "# План\n\n")
            vaults.write_text_safe(brain, path, "revised")
            st = (vaults.brain_path(brain) / path).stat()
            self.assertEqual(vaults.personal_note_date(brain, path, st), 42.0)
            self.assertIsNone(vaults.personal_note_date(brain, "memory/MEMORY.md", st))

    def test_rejects_path_and_internal_redirection(self):
        with TemporaryDirectory() as tmp:
            vaults = VaultManager(Path(tmp))
            brain = "Brain Default"
            root = vaults.ensure_brain(brain, init_git=False).path
            for name in ("../somewhere", "notes/test.md", ".hidden", r"notes\test", "CON"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    vaults.create_personal_note(brain, name, "sample")
            (root / "wiki/notes").rmdir()
            (root / "wiki/notes").symlink_to(root / "memory", target_is_directory=True)
            with self.assertRaises(VaultPathError):
                vaults.create_personal_note(brain, "title", "sample")
            self.assertFalse((root / "memory/title.md").exists())

    def test_public_application_route_reports_path_and_date(self):
        from types import SimpleNamespace

        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.api.deps import get_container
        from app.api.routes.studio import router

        with TemporaryDirectory() as tmp:
            vaults = VaultManager(Path(tmp))
            brain = "Brain Default"
            vaults.ensure_brain(brain, init_git=False)
            app = FastAPI()
            app.include_router(router)
            app.dependency_overrides[get_container] = lambda: SimpleNamespace(
                vaults=vaults, settings=SimpleNamespace(load_public=lambda: {"active_brain": brain}),
            )
            with TestClient(app) as client:
                spec = {"title": "Проверка", "content": "example"}
                response = client.post("/api/brain/notes", json=spec)
                self.assertEqual(response.status_code, 201, response.text)
                path = response.json()["path"]
                self.assertEqual(client.post("/api/brain/notes", json=spec).status_code, 409)
                graph = client.get("/api/brain/graph").json()["nodes"]
                library = client.get("/api/storage/files").json()["files"]
                date = next(x["created_at"] for x in graph if x["id"] == path)
                self.assertEqual(date, next(x["created_at"] for x in library if x["path"] == path))
                self.assertGreater(date, 0)
