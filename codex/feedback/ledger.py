"""Local per-project feedback. Store turn references and decisions, never transcripts."""

import hashlib
import json
import os
import re
import sqlite3
import time
import unicodedata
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


def normalized(text):
    return unicodedata.normalize("NFKC", text).casefold()


def _value(text, limit=400):
    _text(normalized(_text(text, limit)), limit)
    return text


def identifier(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", _value(value, 80)):
        raise ValueError(
            "作業名と操作名は英数字で始め、英数字と . _ - で指定してください"
        )
    return value


def relative_path(value):
    for part in normalized(_value(value)).split("/"):
        if (
            part in ("", ".", "..")
            or part != part.strip()
            or not re.fullmatch(r"[\w .+@()\-]+", part)
        ):
            raise ValueError("案件内のファイルを / 区切りの相対パスで指定してください")
    return value


def reference(row):
    return row["shared"], row["key"], row["version"]


def _entries(payload):
    if not isinstance(payload, list) or not 1 <= len(payload) <= 512:
        raise ValueError("1〜512件の配列を指定してください")
    for item in payload:
        if not isinstance(item, dict):
            raise TypeError("各項目をオブジェクトで指定してください")
        version = item.get("version")
        if type(version) is not int or not 0 < version < 2**63:
            raise ValueError("version は有効な版の整数で指定してください")
        yield (*_key(item), version), item


def _link(item):
    if item.keys() - {"key", "shared", "version", "cases", "paths", "signals"}:
        raise ValueError("link の項目を確認してください")

    def array(values, validate):
        if not isinstance(values, list) or len(values) > 32:
            raise ValueError(
                "関連する操作、ファイル、語句は各32件以内の配列で指定してください"
            )
        return sorted({validate(value) for value in values})

    def group(words):
        if not words or not isinstance(words, list) or len(words) > 8:
            raise ValueError("一致条件は1〜8個の語句の配列で指定してください")
        return tuple(array(words, lambda w: normalized(_value(w, 80)).strip()))

    return {
        "cases": array(item.get("cases", []), identifier),
        "paths": array(item.get("paths", []), relative_path),
        "signals": array(item.get("signals", []), group),
    }


_STAGES = {
    "shown": set(),
    "applied": {"check", "remaining"},
    "procedure": {"check", "remaining"},
    "test": {"name"},
    "run": {"name", "revision", "status", "evidence", "remaining"},
    "human": {"source", "evidence", "remaining"},
}
_EMPTY_CLAIMS = {
    "正しい",
    "候補は正しい",
    "正解",
    "済み",
    "完了",
    "問題なし",
    "pass",
    "passed",
    "yes",
    "done",
    "success",
    "unknown",
    "null",
    "true",
    "false",
}


def _note(item, state):
    stage = item.get("stage")
    extras = item.keys() - {"key", "shared", "version", "case", "stage", "detail"}
    if not isinstance(stage, str) or extras != _STAGES.get(stage):
        raise ValueError("段階ごとの記録項目を確認してください")
    if stage == "applied" and state != "accepted":
        raise ValueError("採用済みの判断だけを反映済みとして記録できます")
    if stage == "run" and item["status"] not in ("passed", "failed", "blocked"):
        raise ValueError(
            "実行結果は passed、failed、blocked のいずれかを指定してください"
        )
    if stage == "human" and item["source"] != "user":
        raise ValueError("本人が明示した体験だけを source=user で記録してください")
    identifier(item.get("case"))
    if stage == "run":
        identifier(item["revision"])
        if normalized(item["revision"]) in {"head", "latest", "main"}:
            raise ValueError("実行した時点の版を指定してください")
    if "evidence" in extras:
        relative_path(item["evidence"])
    for field in (extras - {"source", "status"}) | {"detail"}:
        value = normalized(_value(item.get(field))).strip(" .。!?,、")
        if (
            not _specific(value)
            or not any(c.isalnum() for c in value)
            or value in _EMPTY_CLAIMS
            or (
                field != "remaining"
                and value in {"なし", "none", "n/a", "未実施", "未検証", "not run"}
            )
        ):
            raise ValueError(f"{field} に具体的な内容を指定してください")
    return json.dumps(
        dict(item, shared=item.get("shared", False)), sort_keys=True, ensure_ascii=False
    )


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
            CREATE TABLE IF NOT EXISTS seen_turns (digest BLOB PRIMARY KEY) WITHOUT ROWID;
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
                "SELECT 1 FROM cancelled_turns WHERE digest IN (?,?)",
                (
                    self._turn_digest(scope, session, turn),
                    self._turn_digest(None, session, turn),
                ),
            ).fetchone()
        )

    def cancel_pending(self, scope, session, turn):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.cancelled(None, session, turn):
                return
            self.db.execute(
                "DELETE FROM watched_tasks WHERE session=? AND turn=?", (session, turn)
            )
            pending = self.db.execute(
                "SELECT id FROM turns WHERE session=? AND turn=? AND done=0",
                (session, turn),
            ).fetchall()
            self.db.executemany(
                "INSERT OR IGNORE INTO cancelled_turns VALUES(?)",
                [
                    (self._turn_digest(scope, session, turn),),
                    (self._turn_digest(None, session, turn),),
                    (self._turn_digest(None, session, None),),
                ],
            )
            for (tid,) in pending:
                self.db.execute("DELETE FROM deliveries WHERE turn_id=?", (tid,))
                self.db.execute("DELETE FROM reviews WHERE turn_id=?", (tid,))
                self.db.execute("DELETE FROM expected_areas WHERE turn_id=?", (tid,))
                self.db.execute("DELETE FROM turns WHERE id=?", (tid,))

    def accept_input(self, scope, session, turn):
        # A replay from another directory must not re-enable writes for a CLI
        # that only receives the session ID. Remember no prompt or directory.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.cancelled(scope, session, turn):
                return False
            fresh = self.db.execute(
                "INSERT OR IGNORE INTO seen_turns VALUES(?)",
                (self._turn_digest(None, session, turn),),
            ).rowcount
            if fresh:
                self.db.execute(
                    "DELETE FROM cancelled_turns WHERE digest=?",
                    (self._turn_digest(None, session, None),),
                )
                return True
            return not self.cancelled(None, session, None)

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
            self._begin_write(scope, session)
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

    def _current(self, scope, ref, version):
        row = self.db.execute(
            """SELECT shared,key,area,state,rule,"check",turn_id FROM revisions r
            JOIN turns t ON t.id=r.turn_id WHERE shared=? AND key=? AND (shared=1 OR scope=?)
            ORDER BY turn_id DESC LIMIT 1""",
            (*ref, scope),
        ).fetchone()
        if not row or version != row["turn_id"] or row["state"] == "withdrawn":
            raise ValueError("同じ範囲の有効な最新のキーと版を確認してください")
        return row

    def _existing(self, scope, ref, version):
        return _areas(self._current(scope, ref, version)[:6], existing=True)

    def _has_table(self, name):
        return self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()

    def links(self, scope):
        if not self._has_table("decision_links"):
            return {}
        return {
            reference(r): json.loads(r["aliases"])
            for r in self.db.execute(
                "SELECT * FROM decision_links WHERE scope=?", (scope,)
            )
        }

    def linked(self, scope, key, shared):
        ref = _key({"key": key, "shared": shared})
        with self.db:
            self.db.execute("BEGIN")
            links = self.links(scope)
            return [
                dict(key=key, shared=shared, version=v, **links[(shared, key, v)])
                for flag, name, v in map(reference, self.rules(scope))
                if (flag, name) == ref and (flag, name, v) in links
            ]

    def _begin_write(self, scope, session):
        self.db.execute("BEGIN IMMEDIATE")
        turn = os.getenv("CODEX_TURN_ID")
        if session and (
            self.cancelled(scope, session, None)
            or turn
            and self.cancelled(scope, session, turn)
        ):
            raise ValueError("このターンでは記録しません")

    def link(self, payload, scope, session):
        with self.db:
            self._begin_write(scope, session)
            self.db.execute("""CREATE TABLE IF NOT EXISTS decision_links (
                scope TEXT, shared INTEGER, key TEXT, version INTEGER, aliases TEXT,
                PRIMARY KEY(scope,shared,key))""")
            seen = set()
            changed = 0
            for (shared, key, version), item in _entries(payload):
                if (shared, key) in seen:
                    raise ValueError("同じ範囲でキーが重複しています")
                seen.add((shared, key))
                self._current(scope, (shared, key), version)
                aliases = _link(item)
                if any(aliases.values()):
                    changed += self.db.execute(
                        """INSERT INTO decision_links VALUES(?,?,?,?,?)
                        ON CONFLICT(scope,shared,key) DO UPDATE SET
                            version=excluded.version, aliases=excluded.aliases
                        WHERE version!=excluded.version OR aliases!=excluded.aliases""",
                        (
                            scope,
                            shared,
                            key,
                            version,
                            json.dumps(aliases, ensure_ascii=False),
                        ),
                    ).rowcount
                else:
                    changed += self.db.execute(
                        "DELETE FROM decision_links WHERE scope=? AND shared=? AND key=?",
                        (scope, shared, key),
                    ).rowcount
            return changed

    def note(self, task, payload, scope, session):
        identifier(task)
        with self.db:
            self._begin_write(scope, session)
            self.db.execute("""CREATE TABLE IF NOT EXISTS work_notes (
                scope TEXT, task TEXT, body TEXT, UNIQUE(scope,task,body))""")
            links = self.links(scope)
            attempts = {
                (n["name"], n["evidence"]): (n["revision"], n["status"])
                for n in self._notes(task, scope)
                if n["stage"] == "run"
            }
            recorded = 0
            for ref, item in _entries(payload):
                row = self._current(scope, ref[:2], ref[2])
                cases = links.get(ref, {}).get("cases")
                if cases and item.get("case") not in cases:
                    raise ValueError("判断に関連付けた操作名を指定してください")
                body = _note(item, row["state"])
                if item["stage"] == "run":
                    attempt = (item["name"], item["evidence"])
                    result = (item["revision"], item["status"])
                    if attempts.setdefault(attempt, result) != result:
                        raise ValueError(
                            "同じ検査の別の試行には別の参照先を指定してください"
                        )
                recorded += self.db.execute(
                    "INSERT OR IGNORE INTO work_notes VALUES(?,?,?)",
                    (scope, task, body),
                ).rowcount
            return recorded

    def _notes(self, task, scope):
        return [
            json.loads(r[0])
            for r in self.db.execute(
                "SELECT body FROM work_notes WHERE scope=? AND task=? ORDER BY rowid",
                (scope, task),
            )
        ]

    def trace(self, task, scope):
        identifier(task)
        if not self._has_table("work_notes"):
            return []
        notes = self._notes(task, scope)
        current = {reference(r) for r in self.rules(scope)}
        return [
            dict(n, current=reference(n) in current, origin="operator") for n in notes
        ]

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
            self._begin_write(scope, session)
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
            self._begin_write(scope, session)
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
