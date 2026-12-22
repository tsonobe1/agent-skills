import json
import shutil
import sqlite3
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
            shutil.copy(
                Path(__file__).resolve().parents[1] / "codex" / "feedback" / name,
                self.root,
            )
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
            return r.stderr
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

    def test_mixed_feedback_cannot_close_with_only_ui(self):
        self.prompt(
            "今後はUIとコードとパフォーマンスと作業の進め方、失敗したことも全部蓄積して"
        )
        (p,) = self.cli("pending")
        self.assertEqual(
            p["expected"], ["code", "failure", "performance", "ui", "workflow"]
        )
        token = p["token"]
        error = self.cli("record", token, data=[self.item], fail=True)
        for area in ("code", "performance", "workflow", "failure"):
            self.assertIn(area, error)
            self.assertIn(area, self.stop()["reason"])
        self.assertFalse(self.cli("list"))
        self.assertIn("performance", self.prompt("続き", turn_id="2"))
        payload = {
            "items": [
                self.item,
                dict(self.item, area="code", key="cost"),
                dict(self.item, area="performance", key="speed"),
            ],
            "skipped": {"workflow": "今回の手順は単発"},
        }
        self.assertIn("failure", self.cli("record", token, data=payload, fail=True))
        payload["items"][1]["check"] = "失敗した入力で再発を検査"
        self.assertEqual(self.cli("record", token, data=payload), {"recorded": 3})
        self.assertFalse(self.stop())
        with sqlite3.connect(self.root / "ledger.sqlite3") as db:
            self.assertEqual(
                db.execute("SELECT area,reason FROM excluded_areas").fetchall(),
                [("workflow", "今回の手順は単発")],
            )
        db.close()

    def test_late_feedback_unions_and_reopens(self):
        self.prompt("Always keep this layout")
        self.prompt("Avoid code duplication and slow rendering failures")
        (row,) = self.cli("pending")
        self.assertEqual(row["expected"], ["code", "failure", "performance", "ui"])
        payload = {
            "items": [self.item],
            "skipped": {"code": "既存", "performance": "単発", "failure": " "},
        }
        self.cli("record", row["token"], data=payload, fail=True)
        payload["skipped"]["failure"] = "未確認の仮説"
        self.cli("record", row["token"], data=payload)
        self.prompt("今後は報告方法を統一して")
        (fresh,) = self.cli("pending")
        self.assertNotEqual(fresh["token"], row["token"])
        self.assertEqual(fresh["expected"], ["workflow"])
        self.assertEqual(len(self.cli("list")), 1)

    def test_legacy_pending_and_large_batch(self):
        path = self.root / "ledger.sqlite3"
        with sqlite3.connect(path) as db:
            db.execute(
                "CREATE TABLE turns (id INTEGER PRIMARY KEY,token TEXT UNIQUE,created REAL,scope TEXT,session TEXT,turn TEXT,done INTEGER DEFAULT 0,UNIQUE(scope,session,turn))"
            )
            db.execute(
                "INSERT INTO turns(token,scope,session,turn) VALUES('old','a','s','old')"
            )
        db.close()
        self.assertEqual(self.cli("record", "old", data=[]), {"recorded": 0})
        rows = [dict(self.item, key=f"item-{i}") for i in range(45)]
        self.assertEqual(self.cli("save", data=rows), {"recorded": 45})
        self.assertEqual(len(self.cli("list")), 45)

    def test_many_records_still_find_older_cross_area_decisions(self):
        items = [
            dict(self.item, key=f"filler-{n}", rule="表示位置を保つ。" * 5)
            for n in range(60)
        ]
        items += [
            dict(
                self.item,
                key="pdf-anchor",
                rule="ページ境界を保つ",
                check="PDFの選択範囲で試す",
            ),
            dict(
                self.item, key="layout-cost", area="performance", rule="再計算を減らす"
            ),
        ]
        self.cli("save", data=items)
        msg = self.prompt("PDFの選択範囲と表示速度")
        self.assertIn("pdf-anchor", msg)
        self.assertIn("layout-cost", msg)
        self.assertIn("search", msg)
        self.assertLess(len(msg), 2600)
        self.assertEqual(self.cli("search", "ページ境界")[0]["key"], "pdf-anchor")
        self.assertFalse(self.cli("search", "unrelatedzzz"))

    def test_report_can_reveal_a_failure_missing_from_initial_request(self):
        self.prompt("今後は下端に揃えて")
        token = self.cli("pending")[0]["token"]
        self.cli("record", token, data=[self.item])
        msg = "再計算が原因で送信が遅い。"
        self.assertEqual(self.stop(last_assistant_message=msg)["decision"], "block")
        (p,) = self.cli("pending")
        self.assertEqual(p["expected"], ["failure", "performance"])
        self.cli(
            "record",
            p["token"],
            data=[
                dict(
                    self.item,
                    key="cache",
                    area="performance",
                    rule="全件再計算の再発を防ぐ",
                )
            ],
        )
        self.assertFalse(self.stop(last_assistant_message=msg, stop_hook_active=True))

    def test_private_report_never_reopens(self):
        self.prompt("記録しないで。直して")
        self.assertFalse(self.stop(last_assistant_message="テストが失敗した。"))

    def test_optout_cancels_only_the_current_pending_review(self):
        self.prompt("今後はUIと性能を確認して", turn_id="other")
        self.prompt("今後はUIと性能を確認して")
        self.assertFalse(self.prompt("ここまでの指摘は記録しないで。"))
        self.assertFalse(self.stop(last_assistant_message="テストが失敗した。"))
        (row,) = self.cli("pending")
        self.assertEqual(row["turn"], "other")

    def test_steering_question_preserves_task_watch(self):
        self.prompt("実装を続けて")
        self.prompt("どうなった？")
        self.assertIn(
            "failure", self.stop(last_assistant_message="テストが失敗した。")["reason"]
        )

    def test_question(self):
        self.assertFalse(self.prompt("今日は何日？"))
        self.assertFalse(self.prompt("どうして処理が遅いの？"))
        self.assertFalse(self.prompt("What failed in the review?"))
        self.assertFalse(self.stop())


if __name__ == "__main__":
    unittest.main()
