"""Standalone: python3 -B -m unittest discover -s tests -p test_deploy_disk_guard.py"""
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("guard", ROOT / "scripts/deploy_disk_guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class DiskGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.app = self.path / "jarvis"
        self.app.mkdir()
        self.web = self.path / "web"
        self.web.mkdir()
        (self.web / "index.html").write_text("test")
        (self.app / ".venv").mkdir()
        (self.app / ".venv/pkg").write_bytes(b"v" * (1024**2))
        (self.app / "runtime-bin").mkdir()
        (self.app / "runtime-bin/tool").write_text("x")
        (self.app / ".env").write_text("dummy")
        (self.app / ".cutover").mkdir()
        os.symlink("/", self.app / ".venv/link")
        self.fs = SimpleNamespace(f_frsize=4096, f_bsize=4096, f_blocks=10_000_000,
                                  f_bavail=2_000_000, f_files=1_000_000, f_favail=500_000)

    def check(self, phase):
        with patch.object(guard.os, "statvfs", return_value=self.fs):
            return guard.check(phase, self.path, ROOT, "HEAD", self.web, self.app)

    def test_all_phases_pass_with_space_and_real_git_tree(self):
        start = self.check("stage")
        copy = self.check("copy")
        stop = self.check("cutover")
        self.assertGreater(start, copy)
        self.assertGreater(copy, stop + 1024**2)

    def test_no_reflink_or_sparse_discount(self):
        with (self.app / ".venv/pkg").open("ab") as f:
            f.truncate(9 * 1024**3)
        with self.assertRaisesRegex(ValueError, "insufficient"):
            self.check("stage")
        with self.assertRaisesRegex(ValueError, "insufficient"):
            self.check("copy")

    def test_inadequate_free_space_fails_all_phases(self):
        self.fs.f_bavail = 250_000
        for phase in ("stage", "copy", "cutover"):
            with self.subTest(phase=phase), self.assertRaisesRegex(ValueError, "insufficient"):
                self.check(phase)

    def test_large_volume_maintains_five_percent_floor(self):
        self.fs.f_blocks = 60_000_000
        self.fs.f_bavail = 2_500_000
        with self.assertRaisesRegex(ValueError, "insufficient"):
            self.check("cutover")

    def test_missing_inodes_fails(self):
        self.fs.f_favail = 1
        with self.assertRaisesRegex(ValueError, "inodes"):
            self.check("stage")

    def test_bad_filesystem_measurements_fail_closed(self):
        for key, value in (("f_frsize", 0), ("f_bavail", -1), ("f_favail", -1),
                           ("f_files", 0), ("f_bavail", self.fs.f_blocks + 1)):
            with self.subTest(key=key), patch.object(self.fs, key, value), self.assertRaises(ValueError):
                self.check("stage")

    def test_space_lost_during_scan_is_not_ignored(self):
        low = SimpleNamespace(**{**vars(self.fs), "f_bavail": 32})
        with patch.object(guard.os, "statvfs", side_effect=[self.fs, low]), self.assertRaisesRegex(
                ValueError, "insufficient"):
            guard.check("stage", self.path, ROOT, "HEAD", self.web, self.app)

    def test_invalid_git_estimate_refused(self):
        for data in (b"", b"100644 blob deadbeef -\ttracked\x00", b"incomplete", b"120000 mystery object 12\tfoo\x00"):
            with self.subTest(data=data), patch.object(guard.subprocess, "check_output", return_value=data):
                with self.assertRaises(ValueError):
                    self.check("stage")

    def test_missing_dashboard_cli_fails(self):
        proc = subprocess.run(["python3", "-I", "-B", str(ROOT / "scripts/deploy_disk_guard.py"),
                               "stage", str(self.path), str(ROOT), "HEAD", str(self.path/"missing"), str(self.app)],
                              capture_output=True)
        self.assertNotEqual(proc.returncode, 0)

    def test_guard_positions_precede_staging_copy_and_live_stop(self):
        script = (ROOT / "scripts/deploy.sh").read_text()
        positions = [script.index(s) for s in ("check_disk stage", "candidate=$(mktemp",
            "git -C \"$checkout\" archive", '[[ "$mode" == --apply ]] || exit 0', "check_disk copy",
            "cp -a --reflink", "check_disk cutover", "stopped=1\nsystemctl stop")]
        self.assertEqual(positions, sorted(positions))
