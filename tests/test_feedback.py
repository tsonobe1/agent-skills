import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class Feedback(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("feedback.py", "ledger.py"):
            shutil.copy(Path(__file__).resolve().parents[1] / "codex" / "feedback" / name, self.root)
        self.a = self.root / "a"
        self.b = self.root / "b"
        self.a.mkdir()
        self.b.mkdir()
        self.e = {"session_id": "s1", "turn_id": "1", "cwd": str(self.a)}
        self.item = {
            "key": "reply",
            "rule": "下端に揃える",
            "area": "ui",
            "state": "accepted",
            "check": "短文も確認",
        }

    def cli(self, *args, data=None, cwd=None, fail=False):
        r = subprocess.run(
            ["/usr/bin/python3", "-I", str(self.root / "feedback.py"), *args],
            input=json.dumps(data),
            text=True,
            capture_output=True,
            check=False,
            cwd=cwd or self.a,
        )
        if fail:
            self.assertNotEqual(r.returncode, 0)
            return
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def prompt(self, p="今後は下端に揃えて", **kwargs):
        return (
            self.cli(
                "hook",
                data=dict(
                    self.e, hook_event_name="UserPromptSubmit", prompt=p, **kwargs
                ),
            )
            .get("hookSpecificOutput", {})
            .get("additionalContext", "")
        )

    def stop(self, **kwargs):
        return self.cli("hook", data=dict(self.e, hook_event_name="Stop", **kwargs))

    def test_retry(self):
        self.prompt()
        self.prompt()
        (token,) = self.cli("pending")
        retry = self.stop()
        self.assertEqual(retry["decision"], "block")
        self.assertIn(token["token"], retry["reason"])
        self.assertFalse(self.stop(stop_hook_active=True))
        self.assertFalse(self.prompt(retry["reason"], turn_id="2"))
        self.cli("record", token["token"], data=[])
        self.assertFalse(self.stop())
        self.assertFalse(self.cli("pending"))

    def test_interrupted_and_reversed(self):
        self.prompt()
        token = self.cli("pending")[0]["token"]
        self.assertIn(token, self.prompt("続き", turn_id="2"))
        self.assertNotIn(token, self.prompt("続き", session_id="s2"))
        self.cli("save", data=[dict(self.item, rule="改訂後")])
        self.cli("record", token, data=[self.item])
        self.assertIn("改訂後", self.prompt("返信", session_id="s2"))
        self.assertNotIn("下端", self.prompt("返信", session_id="s2"))
        self.cli("save", data=[dict(self.item, state="withdrawn")])
        self.assertFalse(self.cli("list"))

    def test_cross_project(self):
        self.cli(
            "save",
            data=[
                self.item,
                dict(self.item, shared=True, key="repeat", rule="目印を保つ"),
            ],
        )
        out = self.prompt("返信", cwd=str(self.b))
        self.assertIn("目印", out)
        self.assertNotIn("下端", out)

    def test_no_raw_prompt_or_secret(self):
        self.prompt("今後は ghp_notarealtoken123 をログに書かないで")
        self.assertNotIn(b"notarealtoken", (self.root / "ledger.sqlite3").read_bytes())
        token = self.cli("pending")[0]["token"]
        self.cli(
            "record",
            token,
            data=[self.item, dict(self.item, key="bad", rule="password=bad")],
            fail=True,
        )
        self.assertFalse(self.cli("list"))
        self.assertTrue(self.cli("pending"))
        self.assertEqual((self.root / "ledger.sqlite3").stat().st_mode & 0o777, 0o600)

    def test_four_areas(self):
        for i, (area, p) in enumerate(
            zip(
                ("ui", "code", "performance", "workflow"),
                (
                    "ボタンがズレる",
                    "コードの重複はやめて",
                    "入力が遅い",
                    "先に確認してほしい",
                ),
            )
        ):
            self.assertIn("record", self.prompt(p, turn_id=str(i)))
            token = self.cli("pending")[0]["token"]
            self.cli(
                "record", token, data=[dict(self.item, key=area, area=area, rule=p)]
            )
        self.assertEqual(len(self.cli("list")), 4)
        self.assertFalse(self.cli("pending"))

    def test_private(self):
        self.assertFalse(self.prompt("これは記録しないで。毎回遅い。"))
        self.assertFalse(self.cli("pending"))
        self.assertFalse(self.stop())

    def test_trial_repeat_and_withdraw(self):
        trial = dict(self.item, key="optional", state="trial")
        self.cli("save", data=[self.item, trial])
        self.assertIn("trial", self.prompt("返信"))
        self.cli("save", data=[self.item, dict(trial, state="withdrawn")])
        (row,) = self.cli("list")
        self.assertEqual(row["count"], 2)
        self.assertEqual(row["state"], "accepted")

    def test_question(self):
        self.assertFalse(self.prompt("今日は何日？"))
        self.assertFalse(self.stop())


if __name__ == "__main__":
    unittest.main()
