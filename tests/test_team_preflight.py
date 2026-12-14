"""Run from repository root: python3 -B -m unittest discover -s tests -p test_team_preflight.py"""

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "deploy/team"
spec = importlib.util.spec_from_file_location("team_preflight", ROOT / "preflight.py")
preflight = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preflight)
EXAMPLE = ROOT / "inventory.example.json"


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def test_off_by_default_from_cli(self):
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "preflight.py"), str(EXAMPLE), "--preview", "qa-a"],
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "JARVIS_ENV=production",
                "JARVIS_REQUIRE_LOGIN=1",
                "JARVIS_ALLOWED_HOSTS=jarvis.office-a.example",
                "JARVIS_TEAM_WORKSPACE_URL=",
            ],
        )

    def test_explicit_chat_only(self):
        for name in ("qa-a", "qa-b"):
            text = preflight.preview(self.plan, name, with_chat=True)
            self.assertIn("JARVIS_TEAM_WORKSPACE_URL=https://chat.team.example", text)
            self.assertNotIn("meet.calls.example", text)
        for name in ("qa-chat", "qa-meet", "other"):
            with self.assertRaises(ValueError):
                preflight.preview(self.plan, name, with_chat=True)

    def test_shared_resources(self):
        for field in preflight.FIELDS:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "shared " + field):
                plan = dict(self.plan)
                plan["zulip"] = dict(self.plan["zulip"], **{field: self.plan["jarvis"][0][field]})
                preflight.validate(plan)

    def test_unsafe_hosts(self):
        for host in (
            "localhost", "a.localhost", "127.0.0.1", "abc:443", "a.example:443", "https://chat.example",
            "chat.example/invite", "user@chat.example", "xn--a.example", "chat.example?key=value",
            "chat.example#fragment", "chat.example\nEXTRA=true", "*.example", "chat..example", None,
        ):
            with self.subTest(host=host), self.assertRaises(ValueError):
                self.plan["zulip"]["host"] = host
                preflight.preview(self.plan, "qa-a", with_chat=True)

    def test_reject_extra_or_ambiguous_settings(self):
        with self.assertRaises(ValueError):
            json.loads('{"vm": "a", "vm": "b"}', object_pairs_hook=preflight.unique_object)
        with self.assertRaises(ValueError):
            preflight.validate(dict(self.plan, calls_enabled=True))
        self.plan["jarvis"][0]["password"] = "not-an-inventory-field"
        with self.assertRaises(ValueError):
            preflight.validate(self.plan)

    def test_capacity_limits(self):
        users = self.plan["jarvis"]
        with self.assertRaises(ValueError):
            preflight.validate(dict(self.plan, jarvis=users[:1]))
        for number in range(3, 12):
            users.append({
                field: f"demo-{number}.example" if field == "host" else f"{field}-{number}"
                for field in preflight.FIELDS
            })
            if number <= 10:
                preflight.validate(self.plan)
        with self.assertRaises(ValueError):
            preflight.validate(self.plan)
