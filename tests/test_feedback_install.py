import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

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

    def test_installed_hooks_keep_both_points_through_retry_and_sync(self):
        self.sync("--feedback")

        def invoke(*args, payload=None, fail=False):
            process = subprocess.run(
                ["/usr/bin/python3", "-I", str(self.runtime / "feedback.py"), *args],
                input=json.dumps(payload),
                cwd=self.home,
                text=True,
                capture_output=True,
                env=dict(
                    os.environ, HOME=str(self.home), CODEX_THREAD_ID="local-probe"
                ),
                timeout=15,
                check=False,
            )
            self.assertEqual(process.returncode != 0, fail, process.stderr)
            if not fail:
                return json.loads(process.stdout)

        turn = {"session_id": "local-probe", "turn_id": "t", "cwd": str(self.home)}
        prompt = dict(
            turn,
            hook_event_name="UserPromptSubmit",
            prompt="今後は返信欄を固定して。後ろのボタンも押せないようにして。",
        )
        invoke("hook", payload=prompt)
        (pending,) = invoke("pending")
        self.assertEqual([p["area"] for p in pending["points"]], ["ui", "ui"])
        token = pending["token"]
        first = {
            "key": "position",
            "rule": "入力位置を保つ",
            "area": "ui",
            "state": "accepted",
        }
        second = dict(first, key="click", rule="背後への押下を止める")
        invoke("record", token, payload=[first], fail=True)
        self.assertEqual(invoke("list"), [])
        stop = dict(turn, hook_event_name="Stop")
        self.assertEqual(invoke("hook", payload=stop)["decision"], "block")
        self.sync("--feedback")
        payload = {
            "items": [first, second],
            "points": [{"id": 1, "key": "position"}, {"id": 2, "key": "click"}],
        }
        self.assertEqual(invoke("record", token, payload=payload), {"recorded": 2})
        self.assertEqual(invoke("hook", payload=dict(stop, stop_hook_active=True)), {})
        self.assertEqual(invoke("pending"), [])
        context = invoke(
            "hook", payload=dict(prompt, session_id="next", prompt="返信欄の仕様は？")
        )
        notes = context["hookSpecificOutput"]["additionalContext"]
        for item in [first, second]:
            self.assertIn(item["rule"], notes)
        invoke(
            "hook",
            payload=dict(
                prompt, turn_id="private", prompt="記録しないで。今後はボタンを消して。"
            ),
        )
        self.assertEqual(invoke("pending"), [])
        self.assertCountEqual(
            [row["key"] for row in invoke("list")], ["position", "click"]
        )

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
