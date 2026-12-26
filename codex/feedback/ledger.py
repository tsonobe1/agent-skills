"""Local per-project feedback. Store turn references and decisions, never transcripts."""

import hashlib
import json
import os
import re
import sqlite3
import time
from collections import Counter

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
        or item.get("area") not in ("ui", "code", "performance", "workflow", "other")
        or item.get("state") not in ("accepted", "trial", "withdrawn")
    ):
        raise ValueError("記録の項目を確認してください")
    check = item.get("check", "")
    if check != "":
        _text(check)
    return (
        *_key(item),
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
    items, skipped = payload.get("items", []), payload.get("skipped", {})
    if not isinstance(items, list) or len(items) > 512:
        raise ValueError("一回に保存できるのは512件までです")
    if not isinstance(skipped, dict) or any(
        k not in {"code", "ui", "workflow", "performance", "failure"} for k in skipped
    ):
        raise ValueError("skipped に分類別の除外理由を指定してください")
    for reason in skipped.values():
        _reason(reason)
    rows = [_item(item) for item in items]
    if len({row[:2] for row in rows}) != len(rows):
        raise ValueError("同じ範囲でキーが重複しています")
    return rows, skipped


def _key(item):
    key = _text(item.get("key"))
    shared = item.get("shared", False)
    if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,79}", key) or type(shared) is not bool:
        raise ValueError("key と shared を確認してください")
    return shared, key


def _by_id(actions):
    if not isinstance(actions, list):
        raise TypeError("指摘ごとの配列が必要です")
    by_id = {}
    for action in actions:
        i = action.get("id") if isinstance(action, dict) else None
        if type(i) is not int or i < 1 or i in by_id:
            raise ValueError("id は重複しない正の整数です")
        by_id[i] = action
    return by_id


def _specific(value):
    text = value.strip(" .。!！").lower()
    return len(text) >= 2 and text not in {
        "確認",
        "確認する",
        "確認済み",
        "検査",
        "検証",
        "テスト",
        "失敗",
        "成功",
        "ok",
        "check",
        "再現",
        "再現操作",
        "操作",
        "期待結果",
        "期待どおり",
        "未確認",
        "不明",
    }


def _reason(reason):
    if not _specific(_text(reason)):
        raise ValueError("保留、対象外、統合の理由を具体的に指定してください")


def _areas(row, *, existing=False):
    _, _, area, state, rule, check = row
    if state == "withdrawn" or not re.search(
        FAILURE, rule + " " + check, re.IGNORECASE
    ):
        return {area}
    steps = re.split(r"→|->|=>", check)
    if len(steps) >= 2 and all(_specific(step) for step in steps):
        return {area, "failure"}
    if existing:
        return {area}
    raise ValueError("failure の check は「再現操作→期待結果」で記録してください")


def _resolve(points, actions, rows, skipped, existing):
    by_id = _by_id(actions)
    if by_id.keys() - {p["id"] for p in points}:
        raise ValueError("未知の id です。追加の指摘は先に track で登録してください")
    incoming = {row[:2]: _areas(row) for row in rows}
    covered = set().union(*incoming.values(), skipped)
    counts = Counter(p["area"] for p in points)
    used = set()
    missing = []
    for p in points:
        i, area = p["id"], p["area"]
        a = by_id.get(i)
        if area in skipped and (counts[area] > 1 or a or "key" in p):
            raise ValueError(f"指摘 {i} は points に個別の処理を指定してください")
        if not a:
            choices = [k for k, areas in incoming.items() if area in areas]
            if counts[area] == 1 and "key" not in p:
                if area in skipped:
                    a = {"skip": skipped[area]}
                elif len(choices) == 1:
                    shared, key = choices[0]
                    a = {"key": key, "shared": shared}
            if not a:
                missing.append(f"{i} {area}")
                continue
        if a.get("area", area) != area:
            raise ValueError(f"指摘 {i} と分類が違います")
        fields = a.keys() - {"id", "area"}
        if fields == {"skip"} or fields == {"defer"}:
            _reason(a.get("skip", a.get("defer")))
        elif fields == {"same_as", "reason"}:
            _reason(a["reason"])
            target = a["same_as"]
            if type(target) is not int or not 1 <= target < i:
                raise ValueError("same_as には先の指摘の番号が必要です")
            original = points[target - 1]
            prior = original.get("result", {})
            if (
                original["area"] != area
                or "key" not in prior
                or ("key" in p and _key(p) != _key(prior))
            ):
                raise ValueError("同じ分類の判断にだけ統合できます")
        elif "key" in fields and fields <= {"key", "shared", "version"}:
            ref = _key(a)
            if "key" in p and ref != _key(p):
                raise ValueError(f"指摘 {i} の予定キーまたは範囲が違います")
            if (area, ref) in used:
                raise ValueError("同じ判断にまとめるときは same_as と理由が必要です")
            used.add((area, ref))
            if "version" in a:
                if "key" not in p:
                    raise ValueError(
                        f"指摘 {i} は先に track で既存のキーと範囲を指定してください"
                    )
                if ref in incoming or type(a["version"]) is not int:
                    raise ValueError("既存の版と新規登録は別々に指定してください")
                areas = existing(ref, a["version"])
            else:
                areas = incoming.get(ref, set())
            if area not in areas:
                raise ValueError(f"指摘 {i} {area} に対応する判断または版がありません")
        else:
            raise ValueError(
                "指摘ごとに判断、除外、保留、統合のどれかを指定してください"
            )
        p["result"] = a
        covered.add(area)
    if missing:
        raise ValueError(
            "未保存。points に未処理の指摘があります " + ", ".join(missing)
        )
    if actions and incoming.keys() - {ref for _, ref in used}:
        raise ValueError("どの指摘にも対応しない items があります")
    return covered


class Ledger:
    def __init__(self):
        path = os.path.join(
            os.path.dirname(os.path.realpath(__file__)), "ledger.sqlite3"
        )
        if os.path.islink(path):
            raise ValueError("保存先がシンボリックリンクです")
        os.close(os.open(path, os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600))
        self.db = sqlite3.connect(path, timeout=3)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS cancelled_turns (digest BLOB PRIMARY KEY);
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
            CREATE TABLE IF NOT EXISTS reviews (
                turn_id INTEGER PRIMARY KEY, points TEXT, receipt BLOB);
            CREATE TABLE IF NOT EXISTS deliveries (
                digest BLOB PRIMARY KEY, turn_id INTEGER);
            CREATE INDEX IF NOT EXISTS turn_deliveries ON deliveries(turn_id);
        """)

    def _put(self, tid, points, receipt=None):
        self.db.execute(
            "INSERT OR REPLACE INTO reviews VALUES(?,?,?)",
            (tid, json.dumps(points, ensure_ascii=False), receipt),
        )
        self.db.executemany(
            "INSERT OR IGNORE INTO expected_areas VALUES(?,?)",
            [(tid, p["area"]) for p in points],
        )

    def open_turn(
        self, scope, session, turn, expected=(), parts=(), delivery=None, report=False
    ):
        identity = (_text(scope, 4096), _text(session), _text(turn))
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.cancelled(*identity):
                return
            if report:
                watched = self.db.execute(
                    "DELETE FROM watched_tasks WHERE scope=? AND session=? AND turn=?",
                    identity,
                ).rowcount
                if not watched or not parts:
                    return
            if (
                delivery
                and self.db.execute(
                    "SELECT 1 FROM deliveries WHERE digest=?", (delivery,)
                ).fetchone()
            ):
                return
            if not report:
                self.db.execute(
                    "INSERT OR REPLACE INTO watched_tasks VALUES(?,?,?)", identity
                )
            self.db.execute(
                "UPDATE turns SET turn=turn || '/' || token WHERE scope=? AND session=? AND turn=? AND done=1",
                identity,
            )
            self.db.execute(
                """
                INSERT INTO turns(token,created,scope,session,turn) VALUES(?,?,?,?,?)
                ON CONFLICT(scope,session,turn) DO NOTHING
            """,
                (os.urandom(16).hex(), time.time(), *identity),
            )
            tid, token, stored = self.db.execute(
                """SELECT id,token,points FROM turns
                LEFT JOIN reviews ON reviews.turn_id=turns.id
                WHERE scope=? AND session=? AND turn=?""",
                identity,
            ).fetchone()
            if delivery:
                self.db.execute("INSERT INTO deliveries VALUES(?,?)", (delivery, tid))
            points = json.loads(stored or "[]")
            source = self.db.execute(
                "SELECT COUNT(*) FROM deliveries WHERE turn_id=?", (tid,)
            ).fetchone()[0]
            for part, area in parts:
                points.append(
                    {
                        "id": len(points) + 1,
                        "area": area,
                        "source": source,
                        "part": part,
                        "report": report,
                    }
                )
            for area in sorted(set(expected) - {a for _, a in parts}):
                points.append(
                    {"id": len(points) + 1, "area": area, "source": source, "part": 0}
                )
            self._put(tid, points)
            return token

    @staticmethod
    def _turn_digest(scope, session, turn):
        return hashlib.sha256(json.dumps([scope, session, turn]).encode()).digest()

    def cancelled(self, scope, session, turn):
        return bool(
            self.db.execute(
                "SELECT 1 FROM cancelled_turns WHERE digest=?",
                (self._turn_digest(scope, session, turn),),
            ).fetchone()
        )

    def cancel_pending(self, scope, session, turn):
        identity = (scope, session, turn)
        with self.db:
            watched = self.db.execute(
                "DELETE FROM watched_tasks WHERE scope=? AND session=? AND turn=?",
                identity,
            ).rowcount
            row = self.db.execute(
                "SELECT id FROM turns WHERE scope=? AND session=? AND turn=? AND done=0",
                identity,
            ).fetchone()
            if row or watched:
                self.db.execute(
                    "INSERT OR IGNORE INTO cancelled_turns VALUES(?)",
                    (self._turn_digest(*identity),),
                )
            if row:
                self.db.execute("DELETE FROM deliveries WHERE turn_id=?", (row[0],))
                self.db.execute("DELETE FROM reviews WHERE turn_id=?", (row[0],))
                self.db.execute("DELETE FROM expected_areas WHERE turn_id=?", (row[0],))
                self.db.execute("DELETE FROM turns WHERE id=?", (row[0],))

    def watch(self, scope, session, turn):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.cancelled(scope, session, turn):
                return
            self.db.execute(
                "INSERT OR REPLACE INTO watched_tasks VALUES(?,?,?)",
                (scope, session, turn),
            )

    def pending(self, scope, session=None):
        return [
            dict(
                r,
                expected=sorted(r["expected"].split(",")) if r["expected"] else [],
                points=json.loads(r["points"] or "[]"),
            )
            for r in self.db.execute(
                """
            SELECT token,session,turn,scope,created,points,
                   (SELECT group_concat(area) FROM expected_areas WHERE turn_id=turns.id) AS expected
            FROM turns LEFT JOIN reviews ON reviews.turn_id=turns.id
            WHERE done=0 AND scope=? AND (? IS NULL OR session=?) ORDER BY id DESC
        """,
                (scope, session, session),
            )
        ]

    def _turn(self, token, scope, session):
        self.db.execute("BEGIN IMMEDIATE")
        row = self.db.execute(
            """SELECT id,done,receipt,points FROM turns
            LEFT JOIN reviews ON reviews.turn_id=turns.id
            WHERE token=? AND scope=? AND (? IS NULL OR session=?)""",
            (_text(token), scope, session, session),
        ).fetchone()
        if not row:
            raise ValueError("この案件と会話の記録番号を指定してください")
        return row

    def track(self, token, bindings, scope, session):
        with self.db:
            turn = self._turn(token, scope, session)
            if turn["done"]:
                raise ValueError("処理済みの番号です")
            points = json.loads(turn["points"] or "[]")
            for i, binding in sorted(_by_id(bindings).items()):
                shared, key = _key(binding)
                area = binding.get("area")
                if (
                    binding.keys() - {"id", "area", "shared", "key"}
                    or area
                    not in ("ui", "code", "performance", "workflow", "failure", "other")
                    or i > len(points) + 1
                ):
                    raise ValueError("id は連番で、分類とキーを指定してください")
                if i == len(points) + 1:
                    points.append({"id": i, "area": area, "source": 0, "part": 0})
                p = points[i - 1]
                if area != p["area"] or "key" in p and _key(p) != (shared, key):
                    raise ValueError(f"指摘 {i} の分類、範囲、キーが一致しません")
                p.update(key=key, shared=shared)
            self._put(turn["id"], points)
            return points

    def _existing(self, scope, ref, version):
        row = self.db.execute(
            """SELECT shared,key,area,state,rule,"check",turn_id FROM revisions r
            JOIN turns t ON t.id=r.turn_id WHERE shared=? AND key=? AND (shared=1 OR scope=?)
            ORDER BY turn_id DESC LIMIT 1""",
            (*ref, scope),
        ).fetchone()
        if not row or version != row["turn_id"] or row["state"] == "withdrawn":
            raise ValueError("同じ範囲の有効な最新のキーと版を確認してください")
        return _areas(row[:6], existing=True)

    def _insert(self, tid, rows):
        self.db.executemany(
            "INSERT INTO revisions VALUES(?,?,?,?,?,?,?)",
            [(tid, *row) for row in rows],
        )

    def save(self, payload, scope, session):
        rows, skipped = batch(payload)
        if skipped or not rows:
            raise ValueError("save には判断だけを1件以上指定してください")
        for row in rows:
            _areas(row)
        with self.db:
            tid = self.db.execute(
                "INSERT INTO turns(token,created,scope,session,turn,done) VALUES(?,?,?,?,?,1)",
                (
                    os.urandom(16).hex(),
                    time.time(),
                    scope,
                    _text(session),
                    os.urandom(16).hex(),
                ),
            ).lastrowid
            self._insert(tid, rows)
        return len(rows)

    def record(self, token, payload, scope, session):
        receipt = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).digest()
        actions = []
        if isinstance(payload, dict):
            payload = dict(payload)
            actions = payload.pop("points", [])
        rows, skipped = batch(payload)
        with self.db:
            turn = self._turn(token, scope, session)
            if turn["done"]:
                if turn["receipt"] == receipt:
                    return 0
                raise ValueError("処理済みの番号です")
            tid = turn["id"]
            points = json.loads(turn["points"] or "[]")
            expected = {
                r[0]
                for r in self.db.execute(
                    "SELECT area FROM expected_areas WHERE turn_id=?", (tid,)
                )
            }
            if skipped.keys() - expected:
                raise ValueError("skipped は対象の分類だけに指定してください")
            covered = _resolve(
                points,
                actions,
                rows,
                skipped,
                lambda ref, version: self._existing(scope, ref, version),
            )
            missing = expected - covered
            if missing:
                raise ValueError("未保存。未確認の分類 " + ", ".join(sorted(missing)))
            self.db.executemany(
                "INSERT INTO excluded_areas VALUES(?,?,?)",
                [(tid, area, reason) for area, reason in skipped.items()],
            )
            for shared, key, *_ in rows:
                if self.db.execute(
                    """SELECT 1 FROM revisions r JOIN turns t ON t.id=r.turn_id
                    WHERE turn_id>? AND shared=? AND key=? AND (shared=1 OR scope=?) LIMIT 1""",
                    (tid, shared, key, scope),
                ).fetchone():
                    raise ValueError(
                        f"{key} は更新済みです。最新の判断を確認し、訂正は save して版を参照してください"
                    )
            self._insert(tid, rows)
            self._put(tid, points, receipt)
            self.db.execute("UPDATE turns SET done=1 WHERE id=?", (tid,))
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
            SELECT shared,key,area,state,rule,"check",count,turn_id AS version FROM ranked
            WHERE pos=1 AND state!='withdrawn' ORDER BY turn_id DESC,key
        """,
            (scope,),
        )
        return [dict(row, shared=bool(row["shared"])) for row in rows]
