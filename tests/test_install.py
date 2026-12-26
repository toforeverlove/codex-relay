"""Exercise the actual Python installer and platform launchers without any user projects."""
import importlib.util
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("relay_installer", ROOT / "install.py")
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)


class InstallationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.project = self.base / "项目 with spaces"
        self.project.mkdir()
        self.dest = self.project / ".agents" / "skills" / "codex-relay"
        self.cmd = [sys.executable, "-I", "-X", "utf8", ROOT / "install.py"]

    def launch(self, *extra, ok=True):
        result = subprocess.run([*self.cmd, "--project", self.project, *extra],
                                cwd=self.base, capture_output=True, encoding="utf-8",
                                errors="replace", timeout=30)
        self.assertEqual(result.returncode == 0, ok, (result.stdout, result.stderr))

    def assert_files(self):
        files = {p.relative_to(self.dest).as_posix() for p in self.dest.rglob("*") if p.is_file()}
        self.assertEqual(files, {"SKILL.md", "scripts/relay.py", "scripts/runtime_support.py",
                                 "scripts/selection.py"})
        for rel in files:
            self.assertEqual((self.dest / rel).read_bytes(), (ROOT / "codex-relay" / rel).read_bytes())

    def test_install_repeat_and_conflict(self):
        self.launch()
        self.assert_files()
        self.assertFalse((self.project / ".git").exists())
        self.launch()
        original = self.dest / "SKILL.md"
        original.write_bytes(b"my changes")
        self.launch("--upgrade", ok=False)
        self.assertEqual(original.read_bytes(), b"my changes")

    def test_native_launcher(self):
        if os.name == "nt":
            self.cmd = [os.environ["COMSPEC"], "/d", "/c", "call", ROOT / "install-windows.cmd"]
        elif sys.platform == "darwin":
            self.cmd = ["/bin/bash", ROOT / "安装到项目.command"]
        else:
            self.skipTest("No native launcher for this OS")
        self.launch()
        self.assert_files()
        self.launch()

    def check_upgrade(self, version):
        # Use substitute byte fixtures so source archives need no Git history.
        (self.dest / "scripts").mkdir(parents=True)
        old = {"SKILL.md": b"old guide", "scripts/relay.py": b"old script"}
        if version == "v1.1.0":
            old["scripts/runtime_support.py"] = b"old runtime"
        self.assertEqual(set(old), set(installer.LEGACY[version]))
        for rel, data in old.items():
            (self.dest / rel).write_bytes(data)
        root = self.project / ".codex-relay-backups"
        if version == "v1.1.0":
            root.mkdir()
            (root / ".gitignore").write_bytes(b"# keep this\n*\n")
        hashes = {rel: hashlib.sha256(data).hexdigest() for rel, data in old.items()}
        with patch.dict(installer.LEGACY, {version: hashes}):
            with self.assertRaises(installer.LegacyInstall) as detected:
                installer.install(self.project)
            self.assertEqual(detected.exception.version, version)
            for extra in (self.dest / ".gitignore", self.dest / "scripts" / "notes.txt"):
                extra.write_bytes(b"preserve")
                with self.assertRaises(ValueError):
                    installer.install(self.project, upgrade=True)
                self.assertEqual(extra.read_bytes(), b"preserve")
                extra.unlink()
            installer.install(self.project, upgrade=True)
        self.assert_files()
        backups = list(root.glob(version + "-*/codex-relay"))
        self.assertEqual(len(backups), 1)
        for rel, data in old.items():
            self.assertEqual((backups[0] / rel).read_bytes(), data)
        expected = "# keep this\n*\n" if version == "v1.1.0" else "*\n"
        self.assertEqual((root / ".gitignore").read_text(encoding="utf-8"), expected)

    def test_upgrade_v1_0(self):
        self.check_upgrade("v1.0.0")

    def test_upgrade_v1_1(self):
        self.check_upgrade("v1.1.0")

    def test_unknown_three_file_version_is_preserved(self):
        (self.dest / "scripts").mkdir(parents=True)
        for name in installer.LEGACY["v1.1.0"]:
            (self.dest / name).write_bytes(b"local changes")
        self.launch("--upgrade", ok=False)
        self.assertFalse((self.project / ".codex-relay-backups").exists())
        self.assertFalse((self.dest / "scripts" / "selection.py").exists())
        for name in installer.LEGACY["v1.1.0"]:
            self.assertEqual((self.dest / name).read_bytes(), b"local changes")

    def test_reject_redirected_target(self):
        outside = self.base / "outside"
        outside.mkdir()
        link = self.project / ".agents"
        if os.name == "nt":
            subprocess.run([os.environ["COMSPEC"], "/d", "/c", "mklink", "/J", link, outside],
                           capture_output=True, check=True)
        else:
            link.symlink_to(outside, target_is_directory=True)
        self.launch(ok=False)
        self.assertEqual(list(outside.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
