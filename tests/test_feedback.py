import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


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

    def cli(self, *args, data=None, cwd=None, fail=False, session="s1"):
        r = subprocess.run(
            ["/usr/bin/python3", "-I", str(self.root / "feedback.py"), *args],
            input=json.dumps(data),
            text=True,
            capture_output=True,
            check=False,
            cwd=cwd or self.a,
            env=dict(os.environ, CODEX_THREAD_ID=session),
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
        self.cli("record", token, data=[self.item], fail=True)
        self.assertEqual(len(self.cli("pending")), 1)
        (row,) = self.cli("list")
        self.assertEqual(row["count"], 1)
        self.cli("track", token, data=[{"id": 1, "key": "reply", "area": "ui"}])
        self.cli(
            "record",
            token,
            data={"points": [{"id": 1, "key": "reply", "version": row["version"]}]},
        )
        self.assertEqual(self.cli("list"), [row])
        self.assertFalse(self.cli("pending"))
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
        payload["items"][1]["check"] = "失敗した入力を再送→一度だけ保存"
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
                "INSERT INTO turns(token,scope,session,turn) VALUES('old',?,'s1','old')",
                (hashlib.sha256(os.fsencode(self.a.resolve())).hexdigest(),),
            )
        db.close()
        self.cli("record", "old", cwd=self.b, data=[], fail=True)
        self.cli("record", "old", session="s2", data=[], fail=True)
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
                    check="短文を送信→全件再計算は0回",
                )
            ],
        )
        self.assertFalse(self.stop(last_assistant_message=msg, stop_hook_active=True))

    def test_private_report_never_reopens(self):
        self.prompt("記録しないで。直して")
        self.assertFalse(self.stop(last_assistant_message="テストが失敗した。"))

    def test_initial_optout_covers_later_messages_only_in_that_turn(self):
        self.assertFalse(self.prompt("このターンは記録しないで"))
        follow_up = "今後は返信欄を画面の下端に固定して"
        self.assertFalse(self.prompt(follow_up, message_id="later"))
        self.assertFalse(self.stop(last_assistant_message="テストが失敗した。"))
        self.assertFalse(self.cli("pending"))
        self.assertNotIn(b"later", (self.root / "ledger.sqlite3").read_bytes())
        self.prompt(follow_up, turn_id="next")
        (next_turn,) = self.cli("pending")
        self.assertEqual(next_turn["turn"], "next")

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

    def test_two_points_need_individual_coverage_and_replay_is_safe(self):
        prompt = "返信欄は下端に置いて。後ろのボタンも押せないようにして"
        self.prompt(prompt)
        self.prompt(prompt)
        (p,) = self.cli("pending")
        self.assertEqual(
            [(x["id"], x["area"], x["part"]) for x in p["points"]],
            [(1, "ui", 1), (2, "ui", 2)],
        )
        record = ("record", p["token"])
        second = dict(self.item, key="back", rule="背面への押下を止める")
        points = [{"id": 1, "key": "reply"}, {"id": 2, "key": "back"}]
        payload = {"items": [self.item, second], "points": points}
        for bad in (
            [self.item],
            [self.item, second],
            {"items": [], "skipped": {"ui": "対象外"}},
            dict(payload, points=points[:1]),
            dict(payload, points=[points[0], {"id": 2, "skip": "単発"}]),
            dict(payload, points=[points[0], points[0]]),
            dict(payload, points=[points[0], dict(points[0], id=2)]),
            dict(payload, points=[points[0], dict(points[1], id=True)]),
        ):
            self.cli(*record, data=bad, fail=True)
        self.assertFalse(self.cli("list"))
        self.assertIn("2", self.stop()["reason"])
        self.assertFalse(self.stop(stop_hook_active=True))
        self.assertEqual(self.cli(*record, data=payload), {"recorded": 2})
        self.cli(*record, data=payload)
        self.cli(*record, data=[self.item], fail=True)
        self.prompt(prompt)
        self.assertFalse(self.cli("pending"))
        self.assertEqual([r["count"] for r in self.cli("list")], [1, 1])

    def test_added_point_can_be_skipped_deferred_or_linked(self):
        self.prompt("返信欄を下に固定して")
        self.prompt("ボタンを下端に揃えて")
        (p,) = self.cli("pending")
        self.assertEqual([x["source"] for x in p["points"]], [1, 2])
        record = ("record", p["token"])
        payload = {"items": [self.item], "points": [{"id": 1, "key": "reply"}]}
        for bad in (
            {"same_as": 1},
            {"same_as": 2, "reason": "重複"},
            {"defer": ""},
            {"skip": "token=secret"},
        ):
            self.cli(
                *record,
                data=dict(payload, points=payload["points"] + [dict(bad, id=2)]),
                fail=True,
            )
        payload["points"].append({"id": 2, "same_as": 1, "reason": "位置の言い換え"})
        self.cli(*record, data=payload)
        self.prompt("ボタンを合わせて。表示を統一して")
        (next_turn,) = self.cli("pending")
        self.cli(
            "record",
            next_turn["token"],
            data={
                "items": [],
                "points": [
                    {"id": 1, "skip": "引用だけ"},
                    {"id": 2, "defer": "対象端末が未確認"},
                ],
            },
        )
        self.assertFalse(self.cli("pending"))
        self.assertEqual(len(self.cli("list")), 1)

    def test_track_binds_keys_and_validates_intermediate_save(self):
        self.prompt("返信欄と背面操作を直して")
        (p,) = self.cli("pending")
        track = ("track", p["token"])
        record = ("record", p["token"])
        bindings = [
            {"id": 1, "area": "ui", "key": "reply"},
            {"id": 2, "area": "ui", "key": "back"},
        ]
        self.cli(*track, data=bindings)
        self.cli(*track, data=bindings)
        self.cli(*track, data=[dict(bindings[0], area="code")], fail=True)
        self.assertEqual(
            [x["key"] for x in self.cli("pending")[0]["points"]], ["reply", "back"]
        )
        self.assertFalse(self.cli("pending", session="s2"))
        self.cli(*track, data=bindings, session="s2", fail=True)
        self.cli(*record, data=[self.item], cwd=self.b, fail=True)
        self.cli("save", data=[self.item, dict(self.item, key="other")])
        before = self.cli("search", "reply")[0]["version"]
        self.assertIs(type(before), int)
        self.cli("save", data=[dict(self.item, rule="下端を維持")])
        (row,) = self.cli("search", "reply")
        first = {"id": 1, "key": "reply", "version": row["version"]}
        second = {"id": 2, "key": "back"}
        payload = {"items": [dict(self.item, key="back")], "points": [first, second]}
        for change in (
            {"version": before},
            {"version": True},
            {"version": 98765},
            {"key": "other", "version": before},
            {"shared": True},
        ):
            self.cli(
                *record,
                data=dict(payload, points=[dict(first, **change), second]),
                fail=True,
            )
        self.cli(
            *record,
            data=dict(payload, items=[dict(self.item, key="back", area="code")]),
            fail=True,
        )
        self.cli(*record, data=payload, session="s2", fail=True)
        self.cli(*record, data=payload, cwd=self.b, fail=True)
        self.assertEqual(self.cli(*record, data=payload), {"recorded": 1})
        self.assertEqual(self.cli("search", "reply"), [row])

    def test_reference_cannot_reuse_another_project_or_withdrawn_revision(self):
        self.cli("save", data=[self.item], cwd=self.b)
        (foreign,) = self.cli("list", cwd=self.b)
        self.prompt("今後は返信の位置を固定して")
        token = self.cli("pending")[0]["token"]
        self.cli("track", token, data=[{"id": 1, "key": "reply", "area": "ui"}])
        point = {"id": 1, "key": "reply", "version": foreign["version"]}
        self.cli("record", token, data={"items": [], "points": [point]}, fail=True)
        self.cli("save", data=[self.item])
        (local,) = self.cli("list")
        point["version"] = local["version"]
        self.cli("save", data=[dict(self.item, state="withdrawn")])
        self.cli("record", token, data={"items": [], "points": [point]}, fail=True)
        self.cli("record", token, data=[self.item], fail=True)
        self.cli(
            "record",
            token,
            data={"items": [], "points": [{"id": 1, "defer": "撤回の扱いを再確認"}]},
        )
        self.assertFalse(self.cli("list"))

    def test_new_report_failure_needs_its_own_reproduction(self):
        self.prompt("ボタンで失敗した。直して")
        first = self.cli("pending")[0]["token"]
        failed = dict(self.item, rule="連打時の失敗を防ぐ")
        for vague in ("確認", "→位置不変", "連打→確認", "確認→確認"):
            self.cli("record", first, data=[dict(failed, check=vague)], fail=True)
        self.cli("record", first, data=[dict(failed, check="連打→移動しない")])
        msg = "別のボタンの押下に失敗した。"
        self.assertEqual(self.stop(last_assistant_message=msg)["decision"], "block")
        (p,) = self.cli("pending")
        self.assertNotEqual(first, p["token"])
        self.cli(
            "record",
            p["token"],
            data=[dict(failed, key="back", check="閉じる→背面押下は0回")],
        )
        self.assertFalse(self.stop(last_assistant_message=msg))

    def test_private_removes_points_and_bindings(self):
        original = "返信欄を直して。ボタンも直して"
        self.prompt(original, message_id="first")
        token = self.cli("pending")[0]["token"]
        self.cli("track", token, data=[{"id": 1, "area": "ui", "key": "private-badge"}])
        self.prompt("記録しないで")
        self.assertFalse(self.cli("pending"))
        self.assertFalse(self.stop(last_assistant_message="ボタンが失敗した。"))
        self.assertFalse(self.prompt(original, message_id="first"))
        self.prompt("続けて")
        self.assertFalse(self.stop(last_assistant_message="ボタンが失敗した。"))
        self.assertFalse(self.cli("pending"))
        with sqlite3.connect(self.root / "ledger.sqlite3") as db:
            for table in (
                "turns",
                "reviews",
                "deliveries",
                "expected_areas",
                "watched_tasks",
            ):
                self.assertFalse(db.execute("SELECT 1 FROM " + table).fetchone())
        self.assertNotIn(b"private-badge", (self.root / "ledger.sqlite3").read_bytes())
        self.prompt(original, turn_id="next", message_id="first")
        (new,) = self.cli("pending")
        self.assertEqual(new["turn"], "next")
        self.assertEqual(len(new["points"]), 2)

    def test_private_removes_superseded_pages_of_long_pending_lists(self):
        self.prompt("今後はボタンの位置を固定して。" * 120)
        token = self.cli("pending")[0]["token"]
        marker = "local-uncommitted-binding-"
        self.cli(
            "track",
            token,
            data=[
                {"id": i, "area": "ui", "key": f"{marker}{i}"} for i in range(1, 121)
            ],
        )
        path = self.root / "ledger.sqlite3"
        self.assertIn(marker.encode(), path.read_bytes())
        self.prompt("画面の位置も直して。" * 50)
        self.prompt("ここまでの指摘を記録しないで。")
        self.assertFalse(self.cli("pending"))
        self.assertEqual(path.read_bytes().count(marker.encode()), 0)

    def test_failed_save_leaves_no_orphan_review(self):
        self.cli(
            "save",
            data=[dict(self.item, rule="二重押下の失敗", check="確認")],
            fail=True,
        )
        self.cli(
            "save",
            data=[dict(self.item, rule="二重押下の失敗", check="再現操作→期待結果")],
            fail=True,
        )
        self.assertFalse(self.cli("pending"))
        self.assertFalse(self.cli("list"))

    def test_existing_decision_needs_the_expected_key_and_scope(self):
        self.cli("save", data=[self.item, dict(self.item, shared=True, key="guard")])
        rows = {x["key"]: x for x in self.cli("list")}
        self.prompt("今後はボタンを直して")
        token = self.cli("pending")[0]["token"]
        ref = {"id": 1, "key": "reply", "version": rows["reply"]["version"]}
        self.cli("record", token, data={"items": [], "points": [ref]}, fail=True)
        self.cli(
            "track",
            token,
            data=[{"id": 1, "key": "guard", "area": "ui", "shared": True}],
        )
        ref.update(key="guard", version=rows["guard"]["version"])
        self.cli("record", token, data={"items": [], "points": [ref]}, fail=True)
        ref.update(shared=True)
        self.assertEqual(
            self.cli("record", token, data={"items": [], "points": [ref]}),
            {"recorded": 0},
        )
        self.assertFalse(self.cli("pending"))
        self.assertEqual({x["key"]: x for x in self.cli("list")}, rows)

    def test_missing_or_inapplicable_evidence_does_not_close_a_report(self):
        self.prompt("実装して")
        first = self.cli("pending")[0]["token"]
        self.cli("record", first, data=[dict(self.item, key="code", area="code")])
        msg = "ボタンが失敗した。画面が失敗した。"
        self.assertEqual(self.stop(last_assistant_message=msg)["decision"], "block")
        (p,) = self.cli("pending")
        self.assertEqual(
            [x["area"] for x in p["points"]], ["failure", "ui", "failure", "ui"]
        )
        self.assertTrue(all(x.get("report") for x in p["points"]))
        self.cli(
            "record",
            p["token"],
            data=[dict(self.item, rule="二重押下で失敗", check="連打→移動しない")],
            fail=True,
        )
        self.assertFalse(self.stop(stop_hook_active=True, last_assistant_message=msg))
        self.assertEqual(self.cli("pending"), [p])

    def test_long_list_keeps_the_full_review_outside_the_hook(self):
        text = "\n".join(f"- ボタン{i}を直して" for i in range(150))
        context = self.prompt(text)
        (p,) = self.cli("pending")
        self.assertEqual(len(p["points"]), 150)
        self.assertIn("pending", context)
        self.assertLess(len(context), 1000)

    def test_unclassified_message_and_numbered_addition_keep_source_order(self):
        self.prompt("今後はこれにして")
        self.prompt("①返信欄は下端に置いて②後ろのボタンを押せないようにして")
        (p,) = self.cli("pending")
        self.assertEqual(
            [(x["source"], x["part"]) for x in p["points"]], [(2, 1), (2, 2)]
        )

    def test_report_comma_preserves_the_failure_signal(self):
        self.prompt("続けて")
        self.assertEqual(
            self.stop(last_assistant_message="ボタン押下に失敗し、調べました。").get(
                "decision"
            ),
            "block",
        )

    def test_independent_expectations_catch_an_unsplit_pair(self):
        expected = ["reply", "behind"]
        self.prompt("今後は返信欄の位置と背後の操作を直して")
        (review,) = self.cli("pending")
        self.assertEqual(len(review["points"]), 1)
        token = review["token"]
        bindings = [
            {"id": i, "area": "ui", "key": key} for i, key in enumerate(expected, 1)
        ]
        self.cli("track", token, data=bindings)
        self.cli("record", token, data=[self.item], fail=True)
        self.assertEqual(self.cli("list"), [])
        self.cli(
            "record",
            token,
            data={
                "items": [
                    self.item,
                    dict(self.item, key="behind", rule="背後は反応させない"),
                ],
                "points": bindings,
            },
        )
        self.assertCountEqual([r["key"] for r in self.cli("list")], expected)

    def test_another_delivery_of_the_same_words_has_its_own_message_id(self):
        for message in ("one", "one", "two"):
            self.prompt("今後はボタンの位置を固定して", message_id=message)
        (review,) = self.cli("pending")
        self.assertEqual([p["source"] for p in review["points"]], [1, 2])

    def test_followup_without_an_area_word_is_still_a_separate_directive(self):
        self.prompt("今後は返信欄の位置を固定して。背後も反応しないようにして。")
        (review,) = self.cli("pending")
        self.assertEqual([p["area"] for p in review["points"]], ["ui", "ui"])
        self.cli("record", review["token"], data=[self.item], fail=True)

    def test_filler_is_not_a_reason_or_a_reproduction(self):
        self.prompt("今後はボタンの位置を固定して")
        token = self.cli("pending")[0]["token"]
        for payload in (
            {"points": [{"id": 1, "defer": "確認"}]},
            {"points": [{"id": 1, "skip": "確認。"}]},
            {"skipped": {"ui": "確認"}},
            [dict(self.item, rule="押し間違いの再発防止", check="x→y")],
            [dict(self.item, rule="押し間違いの再発防止", check="押下→確認する")],
        ):
            self.cli("record", token, data=payload, fail=True)
        self.assertEqual(self.cli("list"), [])
        self.assertEqual(len(self.cli("pending")), 1)

    def test_shared_and_project_keys_have_independent_revisions(self):
        self.cli(
            "save",
            data=[self.item, dict(self.item, shared=True, rule="入力位置を保つ")],
        )
        self.prompt("今後はボタンの位置を固定して")
        token = self.cli("pending")[0]["token"]
        (shared,) = self.cli("list", cwd=self.b)
        self.cli(
            "track",
            token,
            data=[{"id": 1, "area": "ui", "key": "reply", "shared": True}],
        )
        point = {"id": 1, "key": "reply", "version": shared["version"]}
        self.cli("record", token, data={"points": [point]}, fail=True)
        self.cli("record", token, data={"points": [dict(point, shared=True)]})
        self.assertEqual(self.cli("list", cwd=self.b), [shared])

    def test_git_subdirectory_and_another_repository_have_different_boundaries(self):
        for project in (self.a, self.b):
            subprocess.run(["/usr/bin/git", "init", "-q"], cwd=project, check=True, timeout=20)
        nested = self.a / "subdirectory"
        nested.mkdir()
        self.cli("save", data=[self.item])
        with patch.dict(
            os.environ, GIT_DIR=str(self.b / ".git"), GIT_WORK_TREE=str(self.b)
        ):
            (item,) = self.cli("list", cwd=nested)
            self.assertEqual(item["key"], self.item["key"])
        self.assertEqual(self.cli("list", cwd=self.b), [])

    def test_database_link_is_rejected_without_touching_its_target(self):
        target = self.root / "untouched"
        (self.root / "ledger.sqlite3").symlink_to(target)
        self.cli("save", data=[self.item], fail=True)
        self.assertFalse(target.exists())

    def test_question(self):
        self.assertFalse(self.prompt("今日は何日？"))
        self.assertFalse(self.prompt("どうして処理が遅いの？"))
        self.assertFalse(self.prompt("What failed in the review?"))
        self.assertFalse(self.stop())


if __name__ == "__main__":
    unittest.main()
