"""Local per-project feedback. Store turn references and decisions, never transcripts."""

import re
import secrets
import sqlite3
import time
from pathlib import Path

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
        """)

    def open_turn(self, scope, session, turn):
        identity = (_text(scope, 4096), _text(session), _text(turn))
        with self.db:
            self.db.execute(
                """
                INSERT INTO turns(token,created,scope,session,turn) VALUES(?,?,?,?,?)
                ON CONFLICT(scope,session,turn) DO NOTHING
            """,
                (secrets.token_hex(16), time.time(), *identity),
            )
            return self.db.execute(
                """
                SELECT token FROM turns WHERE scope=? AND session=? AND turn=?
            """,
                identity,
            ).fetchone()[0]

    def pending(self, scope, session=None):
        return [
            dict(r)
            for r in self.db.execute(
                """
            SELECT token,session,turn,scope,created FROM turns
            WHERE done=0 AND scope=? AND (? IS NULL OR session=?) ORDER BY id DESC
        """,
                (scope, session, session),
            )
        ]

    def record(self, token, items):
        if not isinstance(items, list) or len(items) > 32:
            raise ValueError("一回に保存できるのは32件までです")
        rows = [_item(item) for item in items]
        if len({row[:2] for row in rows}) != len(rows):
            raise ValueError("同じ範囲でキーが重複しています")
        with self.db:
            if not self.db.execute(
                "UPDATE turns SET done=1 WHERE token=? AND done=0", (_text(token),)
            ).rowcount:
                raise ValueError("未処理の記録がありません")
            tid = self.db.execute(
                "SELECT id FROM turns WHERE token=?", (token,)
            ).fetchone()[0]
            self.db.executemany(
                "INSERT INTO revisions VALUES(?,?,?,?,?,?,?)",
                [(tid, *row) for row in rows],
            )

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
