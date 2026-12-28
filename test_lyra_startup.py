"""Isolated login-toggle checks. No real login files or app processes."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core import lyra_startup as startup


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory(dir="."))).resolve()
        self.base = self.tmp / "xdg"
        self.enterContext(patch.dict(os.environ, HOME=str(self.tmp), XDG_CONFIG_HOME=str(self.base)))
        self.file = self.base / "autostart" / "lyra-hades.desktop"

    def test_toggle_and_undo(self):
        startup.set_enabled(False)
        self.assertFalse(startup.enabled())
        self.assertFalse(self.base.exists())
        startup.set_enabled(True)
        self.assertTrue(startup.enabled())
        entry = self.file.read_text()
        root = Path(__file__).resolve().parent
        self.assertIn(f'Exec="{sys.executable}" "{root}/main.py"\n', entry)
        self.assertIn(f"Path={root}\n", entry)
        self.assertIn("Terminal=false", entry)
        self.assertEqual(self.file.stat().st_mode & 0o077, 0)
        other = self.file.with_name("jarvis.desktop")
        other.write_text("keep")
        startup.set_enabled(True)
        startup.set_enabled(False)
        self.assertFalse(startup.enabled())
        self.assertEqual(list(self.file.parent.iterdir()), [other])
        self.assertEqual(other.read_text(), "keep")

    def test_no_xdg_override(self):
        os.environ.pop("XDG_CONFIG_HOME")
        startup.set_enabled(True)
        self.assertTrue((self.tmp / ".config" / "autostart" / self.file.name).exists())
        startup.set_enabled(False)
        self.assertFalse(startup.enabled())

    def test_no_clobber(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text("user entry")
        for action in (startup.enabled, lambda: startup.set_enabled(False), lambda: startup.set_enabled(True)):
            with self.assertRaises(OSError):
                action()
        self.assertEqual(self.file.read_text(), "user entry")
        self.file.unlink()
        startup.set_enabled(True)
        with patch.object(startup.os, "getuid", return_value=-1):
            with self.assertRaises(OSError):
                startup.set_enabled(False)
        self.assertTrue(self.file.exists())
        self.file.chmod(0o666)
        with self.assertRaises(OSError):
            startup.set_enabled(False)
        self.assertTrue(self.file.exists())

    def test_refuse_link_targets(self):
        self.file.parent.mkdir(parents=True)
        target = self.tmp / "other"
        target.write_bytes(startup._entry())
        self.file.symlink_to(target)
        with self.assertRaises(OSError):
            startup.set_enabled(False)
        self.assertTrue(self.file.is_symlink())
        self.file.unlink()
        self.file.parent.rmdir()
        self.file.parent.symlink_to(self.tmp)
        with self.assertRaises(OSError):
            startup.set_enabled(True)
        self.assertFalse((self.tmp / self.file.name).exists())

    def test_quoted_install_path(self):
        root = self.tmp / 'Space $test "quote" 20% back\\slash'
        root.mkdir()
        (root / "main.py").touch()
        with patch.object(startup, "_ROOT", root):
            startup.set_enabled(True)
            entry = self.file.read_text()
            self.assertIn(r'Space \\$test \\"quote\\" 20%% back\\\\slash/main.py"', entry)
            self.assertIn(r'Path=' + str(root).replace('\\', '\\\\'), entry)
            if shutil.which("desktop-file-validate"):
                result = subprocess.run(["desktop-file-validate", str(self.file)],
                                        capture_output=True, text=True, timeout=3)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            startup.set_enabled(False)

    def test_invalid_platform_or_location(self):
        with patch.object(sys, "platform", "unsupported"):
            with self.assertRaises(OSError):
                startup.set_enabled(True)
        with patch.dict(os.environ, XDG_CONFIG_HOME="relative"):
            with self.assertRaises(OSError):
                startup.set_enabled(True)
        with patch.object(startup, "_ROOT", self.tmp / "name\nExec=bad"):
            with self.assertRaises(OSError):
                startup.set_enabled(True)
        self.assertFalse(self.base.exists())


if __name__ == "__main__":
    unittest.main()
