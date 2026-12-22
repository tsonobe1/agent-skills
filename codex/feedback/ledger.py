"""Local per-project feedback. Store turn references and decisions, never transcripts."""

import re
import secrets
import sqlite3
import time
from pathlib import Path

FAILURE = r"失敗|不具合|再発|やらか|見落と|漏れ|ミス|壊れ|回帰|フリーズ|クラッシュ|fail|regression|crash|mistake"
_SECRET = re.compile(
    r"(?i)(?:\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|AKIA)[\w-]{8,}"
    r"|-----BEGIN .*PRIVATE KEY|Bearer\s+\S+|://[^/\s]+:[^/\s]+@"
    r"|(?:password|passwd|secret|token|api[_-]?key|パスワード)\s*['\"]?\s*[:=：]\s*\S+)"
)


def _text(value, limit=400):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or not value.isprintable()
        or _SECRET.search(value)
    ):
        raise ValueError(
            "空欄、長すぎる文字列、制御文字、秘密情報の疑いがある値は保存できません"
        )
    return value


def _item(item):
    if (
        not isinstance(item, dict)
        or item.keys() - {"key", "area", "state", "rule", "shared", "check"}
        or not re.fullmatch("[a-z0-9][a-z0-9_-]{0,79}", _text(item.get("key")))
        or item.get("area") not in ("ui", "code", "performance", "workflow", "other")
        or item.get("state") not in ("accepted", "trial", "withdrawn")
        or not isinstance(item.get("shared", False), bool)
    ):
        raise ValueError("記録の項目を確認してください")
    check = item.get("check", "")
    if check != "":
        _text(check)
    return (
        item.get("shared", False),
        item["key"],
        item["area"],
        item["state"],
        _text(item.get("rule")),
        check,
    )


def batch(payload):
    if isinstance(payload, list):
        payload = {"items": payload}
    if not isinstance(payload, dict) or payload.keys() - {"items", "skipped"}:
        raise ValueError("JSON配列または items と skipped を指定してください")
    items, skipped = payload.get("items"), payload.get("skipped", {})
    if not isinstance(items, list) or len(items) > 512:
        raise ValueError("一回に保存できるのは512件までです")
    if not isinstance(skipped, dict) or any(
        k not in {"code", "ui", "workflow", "performance", "failure"} for k in skipped
    ):
        raise ValueError("skipped に分類別の除外理由を指定してください")
    for reason in skipped.values():
        _text(reason)
    rows = [_item(item) for item in items]
    if len({row[:2] for row in rows}) != len(rows):
        raise ValueError("同じ範囲でキーが重複しています")
    return rows, skipped


class Ledger:
    def __init__(self):
        path = Path(__file__).resolve().with_name("ledger.sqlite3")
        if path.is_symlink():
            raise ValueError("保存先がシンボリックリンクです")
        path.touch(mode=0o600, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=3)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS turns (
                id INTEGER PRIMARY KEY, token TEXT UNIQUE, created REAL,
                scope TEXT, session TEXT, turn TEXT, done INTEGER DEFAULT 0,
                UNIQUE(scope,session,turn));
            CREATE INDEX IF NOT EXISTS open_turns ON turns(scope,id) WHERE done=0;
            CREATE TABLE IF NOT EXISTS revisions (
                turn_id INTEGER, shared INTEGER, key TEXT, area TEXT, state TEXT,
                rule TEXT, "check" TEXT, PRIMARY KEY(turn_id,shared,key));
            CREATE TABLE IF NOT EXISTS excluded_areas (
                turn_id INTEGER, area TEXT, reason TEXT, PRIMARY KEY(turn_id,area));
            CREATE TABLE IF NOT EXISTS watched_tasks (
                scope TEXT, session TEXT, turn TEXT, PRIMARY KEY(scope,session));
            CREATE TABLE IF NOT EXISTS expected_areas (
                turn_id INTEGER, area TEXT, PRIMARY KEY(turn_id,area));
        """)

    def open_turn(self, scope, session, turn, expected=()):
        identity = (_text(scope, 4096), _text(session), _text(turn))
        with self.db:
            # A further user message may arrive after recording but before Stop.
            self.db.execute(
                "UPDATE turns SET turn=turn || '/' || token WHERE scope=? AND session=? AND turn=? AND done=1",
                identity,
            )
            self.db.execute(
                """
                INSERT INTO turns(token,created,scope,session,turn) VALUES(?,?,?,?,?)
                ON CONFLICT(scope,session,turn) DO NOTHING
            """,
                (secrets.token_hex(16), time.time(), *identity),
            )
            tid, token = self.db.execute(
                "SELECT id,token FROM turns WHERE scope=? AND session=? AND turn=?",
                identity,
            ).fetchone()
            self.db.executemany(
                "INSERT OR IGNORE INTO expected_areas VALUES(?,?)",
                [(tid, area) for area in expected],
            )
            return token

    def cancel_pending(self, scope, session, turn):
        identity = (scope, session, turn)
        with self.db:
            self.db.execute(
                "DELETE FROM watched_tasks WHERE scope=? AND session=? AND turn=?",
                identity,
            )
            self.db.execute(
                """DELETE FROM expected_areas WHERE turn_id IN
                (SELECT id FROM turns WHERE scope=? AND session=? AND turn=? AND done=0)""",
                identity,
            )
            self.db.execute(
                "DELETE FROM turns WHERE scope=? AND session=? AND turn=? AND done=0",
                identity,
            )

    def watch(self, scope, session, turn):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO watched_tasks VALUES(?,?,?)",
                (scope, session, turn),
            )

    def review_report(self, scope, session, turn, topics):
        identity = (scope, session, turn)
        with self.db:
            watched = self.db.execute(
                "DELETE FROM watched_tasks WHERE scope=? AND session=? AND turn=?",
                identity,
            ).rowcount
        if not watched or not topics:
            return
        covered = set()
        for row in self.db.execute(
            """
            SELECT r.area,r.rule,r."check" FROM turns t JOIN revisions r ON r.turn_id=t.id
            WHERE t.scope=? AND t.session=? AND (t.turn=? OR t.turn=?||'/'||t.token)
        """,
            (*identity, turn),
        ):
            covered.add(row[0])
            if row[2] and re.search(FAILURE, row[1] + " " + row[2], re.IGNORECASE):
                covered.add("failure")
        covered.update(
            row[0]
            for row in self.db.execute(
                """
            SELECT e.area FROM turns t JOIN excluded_areas e ON e.turn_id=t.id
            WHERE t.scope=? AND t.session=? AND (t.turn=? OR t.turn=?||'/'||t.token)
        """,
                (*identity, turn),
            )
        )
        if topics - covered:
            self.open_turn(*identity, expected=topics - covered)

    def pending(self, scope, session=None):
        return [
            dict(r, expected=sorted(r["expected"].split(",")) if r["expected"] else [])
            for r in self.db.execute(
                """
            SELECT token,session,turn,scope,created,
                   (SELECT group_concat(area) FROM expected_areas WHERE turn_id=turns.id) AS expected
            FROM turns
            WHERE done=0 AND scope=? AND (? IS NULL OR session=?) ORDER BY id DESC
        """,
                (scope, session, session),
            )
        ]

    def record(self, token, payload):
        rows, skipped = batch(payload)
        with self.db:
            if not self.db.execute(
                "UPDATE turns SET done=1 WHERE token=? AND done=0", (_text(token),)
            ).rowcount:
                raise ValueError("未処理の記録がありません")
            tid = self.db.execute(
                "SELECT id FROM turns WHERE token=?", (token,)
            ).fetchone()[0]
            expected = {
                r[0]
                for r in self.db.execute(
                    "SELECT area FROM expected_areas WHERE turn_id=?", (tid,)
                )
            }
            covered = {row[2] for row in rows}
            if any(
                row[5] and re.search(FAILURE, row[4] + " " + row[5], re.IGNORECASE)
                for row in rows
            ):
                covered.add("failure")
            if skipped.keys() - expected:
                raise ValueError("skipped は対象の分類だけに指定してください")
            missing = expected - covered - skipped.keys()
            if missing:
                raise ValueError(
                    "未保存。未確認の分類 "
                    + ", ".join(sorted(missing))
                    + "。全件と除外理由をまとめて再送してください。failure は「失敗」等の明記と再発防止の check が必要です"
                )
            self.db.executemany(
                "INSERT INTO excluded_areas VALUES(?,?,?)",
                [(tid, area, reason) for area, reason in skipped.items()],
            )
            self.db.executemany(
                "INSERT INTO revisions VALUES(?,?,?,?,?,?,?)",
                [(tid, *row) for row in rows],
            )

        return len(rows)

    def rules(self, scope):
        rows = self.db.execute(
            """
            WITH ranked AS (
                SELECT r.*, ROW_NUMBER() OVER (
                    PARTITION BY shared,key ORDER BY turn_id DESC) AS pos,
                    COUNT(*) OVER (PARTITION BY shared,key,state) AS count
                FROM revisions r JOIN turns t ON t.id=r.turn_id
                WHERE r.shared=1 OR t.scope=?
            )
            SELECT shared,key,area,state,rule,"check",count FROM ranked
            WHERE pos=1 AND state!='withdrawn' ORDER BY turn_id DESC,key
        """,
            (scope,),
        )
        return [dict(row, shared=bool(row["shared"])) for row in rows]
