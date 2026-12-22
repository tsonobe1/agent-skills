import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1]


class FeedbackInstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        for name in ("scripts", "runtime-templates", "vendor", "skills", "codex"):
            shutil.copytree(SOURCE / name, cls.root / name, symlinks=True)
        shutil.copy2(SOURCE / "pstack-source.json", cls.root)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.codex = self.home / ".codex"
        self.codex.mkdir()
        self.runtime = self.codex / "hooks/feedback"
        self.skill = self.codex / "skills/feedback-ledger"

    def sync(self, *args, success=True):
        env = dict(os.environ, HOME=str(self.home))
        for host in ("codex", "claude", "grok"):
            env[host.upper() + "_HOME"] = str(self.home / ("." + host))
        result = subprocess.run(
            ["bash", "scripts/sync-live.sh", *args], cwd=self.root, env=env,
            capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(result.returncode == 0, success, result.stderr or result.stdout)

    def test_opt_in_is_codex_only_and_preserves_local_data(self):
        self.sync("--feedback", "--check")
        self.assertEqual(list(self.codex.iterdir()), [])
        self.sync()
        self.assertFalse(self.runtime.exists())
        self.assertFalse(os.path.lexists(self.skill))

        self.runtime.mkdir(parents=True)
        saved = {
            self.runtime / "ledger.sqlite3": b"private ledger",
            self.codex / "hooks.json": b'{"hooks":{}}',
            self.codex / "AGENTS.md": b"local instructions",
        }
        for path, content in saved.items():
            path.write_bytes(content)
        for _ in range(2):
            self.sync("--feedback")
            for path, content in saved.items():
                self.assertEqual(path.read_bytes(), content)
            for name in ("feedback.py", "ledger.py", "verify_hooks.py"):
                target = self.runtime / name
                self.assertFalse(target.is_symlink())
                self.assertEqual(target.read_bytes(), (self.root / "codex/feedback" / name).read_bytes())
            self.assertTrue(self.skill.is_symlink())
            self.assertTrue((self.skill / "SKILL.md").is_file())
            for host in (".claude", ".grok"):
                self.assertFalse(os.path.lexists(self.home / host / "skills/feedback-ledger"))
                self.assertFalse((self.home / host / "hooks/feedback").exists())

    def test_unmanaged_file_is_not_replaced(self):
        self.runtime.mkdir(parents=True)
        target = self.runtime / "ledger.py"
        target.write_text("unmanaged")
        self.sync("--feedback", "--check", success=False)
        self.sync("--feedback", success=False)
        self.assertEqual(target.read_text(), "unmanaged")
        self.assertFalse((self.runtime / "feedback.py").exists())

    def test_local_changes_survive_sync(self):
        self.sync("--feedback")
        target = self.runtime / "feedback.py"
        target.write_text("local changes")
        self.sync("--feedback", success=False)
        self.assertEqual(target.read_text(), "local changes")

    def test_symlink_even_to_identical_runtime_is_rejected(self):
        self.runtime.mkdir(parents=True)
        target = self.runtime / "feedback.py"
        target.symlink_to(self.root / "codex/feedback/feedback.py")
        self.sync("--feedback", success=False)
        self.assertTrue(target.is_symlink())
        self.assertFalse(os.path.lexists(self.skill))

    def test_runtime_changes_require_explicit_sync(self):
        self.sync("--feedback")
        source = self.root / "codex/feedback/ledger.py"
        original = source.read_bytes()
        self.addCleanup(source.write_bytes, original)
        source.write_bytes(original + b"\n")
        self.sync()
        self.sync("--feedback", "--check")
        installed = self.runtime / source.name
        self.assertEqual(installed.read_bytes(), original)
        self.assertTrue(self.skill.is_symlink())
        self.sync("--feedback")
        self.assertEqual(installed.read_bytes(), source.read_bytes())
