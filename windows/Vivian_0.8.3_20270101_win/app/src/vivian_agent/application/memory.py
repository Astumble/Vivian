"""个人记忆。原话、索引和反馈分开存，检索时按项目过滤。"""
import json
import math
import re
import sqlite3
from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from .memory_policy import classify
from .memory_v7.privacy import experiment_output, disclose
from .memory_v7.segments import index as index_segments, outbound_hit, reference
from .memory_v7.history import STATEMENTS as HISTORY_INDEXES
from .memory_lab import ENGINES, build_id, evaluate


_THIS_CHAT = r"(?:当前|这个|本|这次|这段)(?:会话|对话|聊天)"


def _message_day(query):
    """Explicit questions about what the user sent, never ordinary topical queries."""
    text = re.sub(r"[\s，,。！？?]", "", query[:160])
    text = re.sub(r"在?" + _THIS_CHAT + r"[中里]?", "", text)
    match = re.search(r"(?:我(今天|昨天|前天)|(今天|昨天|前天)我)(?:都|还|曾经)?"
                      r"(?:给你|向你|和你|跟你|对你)?(?:发送|发|说|问|提|聊|告诉)"
                      r"(?:了|过|给)?你?了?些?(?:什么|哪些|啥)", text)
    if not match:
        return None
    day = match[1] or match[2]
    return date.today() - timedelta(days={"今天": 0, "昨天": 1, "前天": 2}[day])


def features(text):
    """中文相邻字、英文词和错误码共用一套稀疏坐标，保留可解释的词项。"""
    terms = Counter()
    for word in re.findall(r"[\u3400-\u9fff]+|[a-z0-9_]+(?:[.-][a-z0-9_]+)*", text.casefold()):
        if word.isascii() or len(word) == 1:
            terms[word] += 1
        else:
            terms.update(word[i:i+2] for i in range(len(word) - 1))
    return unit({k: 1 + math.log(v) for k, v in terms.most_common(512)})


def unit(vector):
    length = math.hypot(*vector.values()) or 1
    return {k: v / length for k, v in vector.items() if abs(v) > 1e-8}


class Memory:
    def __init__(self, path, project, shared=(), writable=(), *, engine=None, ceiling=2):
        if type(ceiling) is not int or ceiling not in range(5):
            raise ValueError("INVALID_PRIVACY")
        self.ceiling = ceiling
        if engine is not None and engine not in ENGINES:
            raise ValueError("UNKNOWN_ENGINE")
        self._override = engine
        self._cached = None
        self.path, self.project = path, project
        self.writable = frozenset([project, *writable])
        self.projects = tuple(dict.fromkeys([*self.writable, *shared]))
        with self.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS sessions(
              id TEXT PRIMARY KEY, project TEXT NOT NULL, parent TEXT REFERENCES sessions(id),
              prompt TEXT NOT NULL, answer TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS nodes(
              id TEXT PRIMARY KEY REFERENCES sessions(id), summary TEXT, weight REAL, version INTEGER);
            CREATE TABLE IF NOT EXISTS terms(
              id TEXT REFERENCES nodes(id), term TEXT, value REAL, PRIMARY KEY(id,term));
            CREATE INDEX IF NOT EXISTS by_term ON terms(term);
            CREATE TABLE IF NOT EXISTS presented(
              session TEXT REFERENCES sessions(id), target TEXT REFERENCES sessions(id),
              version INTEGER, PRIMARY KEY(session,target));
            CREATE TABLE IF NOT EXISTS reviews(
              session TEXT PRIMARY KEY REFERENCES sessions(id), report TEXT, previous TEXT,
              undone INTEGER DEFAULT 0, created TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS heads(
              id TEXT PRIMARY KEY REFERENCES nodes(id), revision TEXT);
            CREATE TABLE IF NOT EXISTS threads(
              id TEXT PRIMARY KEY REFERENCES sessions(id), note TEXT, previous TEXT REFERENCES sessions(id));
            CREATE INDEX IF NOT EXISTS by_note ON threads(note);
            CREATE TABLE IF NOT EXISTS projections(
              id TEXT PRIMARY KEY REFERENCES nodes(id), codec TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS by_project ON sessions(project);
            CREATE TABLE IF NOT EXISTS generations(project TEXT PRIMARY KEY, epoch INTEGER);
            CREATE TABLE IF NOT EXISTS experiments(
              id INTEGER PRIMARY KEY, project TEXT, report TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS deployments(
              id INTEGER PRIMARY KEY, project TEXT, report INTEGER REFERENCES experiments(id),
              engine TEXT, active INTEGER DEFAULT 1, created TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS labels(
              id TEXT UNIQUE REFERENCES sessions(id), kind TEXT, fact TEXT, confirmed INTEGER);
            CREATE TABLE IF NOT EXISTS privacy(id TEXT PRIMARY KEY REFERENCES sessions(id), level INTEGER);
            CREATE TABLE IF NOT EXISTS expenses(
                id INTEGER PRIMARY KEY, project TEXT, task TEXT, amount INTEGER,
                settled INTEGER DEFAULT 0, day TEXT DEFAULT CURRENT_DATE);
            CREATE TABLE IF NOT EXISTS comparisons(
              id INTEGER PRIMARY KEY, project TEXT NOT NULL, anchor TEXT REFERENCES sessions(id),
              positive TEXT REFERENCES sessions(id), negative TEXT REFERENCES sessions(id),
              source TEXT NOT NULL, active INTEGER DEFAULT 1, created TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TRIGGER IF NOT EXISTS projection_changed AFTER INSERT ON projections BEGIN
                INSERT INTO generations VALUES ((SELECT project FROM sessions WHERE id=new.id),1)
                ON CONFLICT(project) DO UPDATE SET epoch=epoch+1;
            END;
            """)
            # Migrate previously learned coordinates exactly, including negative terms.
            db.execute("""INSERT OR IGNORE INTO projections
                SELECT n.id,'terms-v1',coalesce((SELECT json_group_object(term,value)
                FROM terms WHERE id=n.id),'{}') FROM nodes n JOIN sessions s USING(id)
                WHERE s.project=? AND NOT EXISTS(SELECT 1 FROM projections WHERE id=n.id)""",
                       (self.project,))

        from .memory_v7.journal.migrations import migrate
        with self.connect() as db:
            migrate(db)
            for statement in HISTORY_INDEXES:
                db.execute(statement)
            for row in db.execute("""SELECT id,prompt,answer FROM sessions s WHERE project=?
                                    AND NOT EXISTS(SELECT 1 FROM v11_indexed WHERE session=s.id)""",
                                  (self.project,)):
                index_segments(db, *row)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def record(self, key, prompt, answer, parent=None, presented=(), note=None, previous=None, privacy=1):
        if previous is not None and (not note or not previous):
            raise ValueError("INVALID_THREAD")
        if key in (parent, previous):
            raise ValueError("HISTORY_CYCLE")
        level = classify(prompt + "\n" + answer, privacy)
        if level == 4:
            return False
        with self.connect() as db:
            if parent is not None:
                self._get(db, parent, own=True)
            db.execute("INSERT INTO sessions(id,project,parent,prompt,answer) VALUES(?,?,?,?,?)",
                       (key, self.project, parent, prompt, answer))
            db.execute("INSERT INTO nodes VALUES(?,?,1,0)", (key, (prompt + " " + answer)[:400]))
            db.execute("INSERT INTO privacy VALUES(?,?)", (key, level))
            if note:
                if previous:
                    self._get(db, previous, own=True)
                    if not db.execute("SELECT 1 FROM threads WHERE id=? AND note=?",
                                      (previous, note)).fetchone():
                        raise ValueError("INVALID_THREAD")
                db.execute("INSERT INTO threads VALUES(?,?,?)", (key, note, previous))
            self._index(db, key, features(prompt[:4000] + " " + answer[:4000]))
            index_segments(db, key, prompt, answer)
            for hit in presented:
                self._get(db, hit["id"])
                db.execute("INSERT INTO presented VALUES(?,?,?)", (key, hit["id"], hit["version"]))
        return True

    @staticmethod
    def _index(db, key, vector):
        db.execute("INSERT OR REPLACE INTO projections VALUES(?, 'terms-v1', ?)",
                   (key, json.dumps(vector, ensure_ascii=False, allow_nan=False)))
        Memory._postings(db, key, vector)

    @staticmethod
    def _postings(db, key, vector):
        db.execute("DELETE FROM terms WHERE id=?", (key,))
        db.executemany("INSERT INTO terms VALUES(?,?,?)", ((key, k, v) for k, v in vector.items()))

    @property
    def segments(self):
        from .memory_v7.segments import Segments
        return Segments(self)

    @property
    def vectors(self):
        from .memory_v7.vectors import VectorIndex
        return VectorIndex(self)

    @property
    def evidence(self):
        from .memory_v7.evidence import Ledger
        return Ledger(self)

    @property
    def facts(self):
        from .memory_v7.facts import Facts
        return Facts(self)

    @property
    def history(self):
        from .memory_v7.history import History
        return History(self)

    @property
    def scheduler(self):
        from .memory_v7.scheduler import Scheduler
        return Scheduler(self)

    @property
    def dense(self):
        from .memory_v7.dense import Dense
        return Dense(self)

    @property
    def projection(self):
        from .memory_v7.projection import Projection
        return Projection(self)

    @property
    def forest(self):
        from .memory_v7.forest import Forest
        return Forest(self)

    @property
    def metric(self):
        from .memory_v7.metric import Metric
        return Metric(self)

    @property
    def fusion(self):
        from .memory_v7.fusion import Fusion
        return Fusion(self)

    def replay(self, scope, *, maturity=1):
        from .memory_v7.replay import Replay
        return Replay(self.project, self.ceiling, scope, maturity)

    def rebuild(self):
        """Restore this project's search index, preserving feedback, versions and undo history."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            count = 0
            for key, codec, payload in db.execute("""
                    SELECT id,codec,payload FROM sessions LEFT JOIN projections USING(id)
                    WHERE project=?""", (self.project,)):
                if codec != "terms-v1":
                    raise ValueError("UNKNOWN_PROJECTION")
                self._postings(db, key, json.loads(payload))
                row = self._get(db, key, own=True)
                db.execute("DELETE FROM v11_terms WHERE session=?", (key,))
                db.execute("DELETE FROM v11_indexed WHERE session=?", (key,))
                index_segments(db, key, row["prompt"], row["answer"])
                count += 1
            return count

    def _get(self, db, key, own=False):
        row = db.execute("SELECT * FROM sessions JOIN nodes USING(id) WHERE id=?", (key,)).fetchone()
        if not row or row["project"] not in ((self.project,) if own else self.projects):
            raise KeyError(key)
        return row

    def source(self, key):
        with self.connect() as db:
            row = self._get(db, key)
            link = db.execute("SELECT previous FROM threads WHERE id=?", (key,)).fetchone()
            return dict(id=key, parent=row["parent"], previous=link[0] if link else None,
                        project=row["project"], created=row["created"],
                        messages=[dict(id=f"{key}/{i}", role=role, text=row[field])
                                  for i, (role, field) in enumerate([("user", "prompt"), ("assistant", "answer")])])

    def _engine(self, db):
        if self._override:
            return self._override
        row = db.execute("""SELECT d.engine, json_extract(e.report,'$.build')
            FROM deployments d JOIN experiments e ON d.report=e.id
            WHERE d.project=? AND d.active=1 ORDER BY d.id DESC LIMIT 1""", (self.project,)).fetchone()
        if row and row[0] in ENGINES and row[1] == build_id():
            return row[0]
        return "sparse"

    @property
    def engine(self):
        with self.connect() as db:
            return self._engine(db)

    def experiment(self, profile="quality"):
        report = experiment_output(evaluate(profile))
        with self.connect() as db:
            report["id"] = db.execute("INSERT INTO experiments(project,report) VALUES(?,?)",
                                      (self.project, json.dumps(report))).lastrowid
        return report

    def activate(self, report_id, engine, *, confirm=False):
        if confirm is not True:
            raise PermissionError("APPROVAL_REQUIRED")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT report FROM experiments WHERE id=? AND project=?",
                             (report_id, self.project)).fetchone()
            if not row:
                raise KeyError(report_id)
            report = json.loads(row[0])
            if report.get("build") != build_id():
                raise ValueError("STALE_REPORT")
            if engine not in ENGINES or engine not in report["eligible"]:
                raise ValueError("NOT_ELIGIBLE")
            db.execute("INSERT INTO deployments(project,report,engine) VALUES(?,?,?)",
                       (self.project, report_id, engine))
            return engine

    def rollback(self, *, confirm=False):
        if confirm is not True:
            raise PermissionError("APPROVAL_REQUIRED")
        with self.connect() as db:
            changed = db.execute("""UPDATE deployments SET active=0 WHERE id=(
                SELECT max(id) FROM deployments WHERE project=? AND active=1)""", (self.project,))
            if not changed.rowcount:
                raise ValueError("NO_DEPLOYMENT")
            return self._engine(db)

    def budget(self, limits=None):
        from contracts.v1 import Scope
        from .memory_v7.budget import BudgetLedger
        from pathlib import Path

        scope = Scope(version="1", project_id=self.project, readable=self.projects,
                      writable=tuple(self.writable), privacy=self.ceiling,
                      purpose="learn", policy_version="budget-v1")
        return BudgetLedger(Path(self.path), scope, limits)

    def schedule(self, task, *, busy=False, cost=0, limits=None):
        """Compatibility facade over the same database-wide limits used for reviews."""
        from uuid import uuid4
        from .memory_v7.budget import Limits
        if busy:
            return dict(allowed=False, reason="busy")
        caps = Limits(**limits) if limits else None
        result = self.budget(caps).reserve(uuid4().hex, task, maximum=cost,
                                           local=task == "train" and cost == 0)
        return dict(allowed=result.allowed,
                    reason="budget" if result.reason == "unconfigured" else result.reason,
                    reservation=result.reservation.job_id if result.reservation else None)

    def settle(self, reservation, actual):
        key = f"legacy:{reservation}" if type(reservation) is int else reservation
        try:
            self.budget().settle(key, actual)
        except ValueError as error:
            if str(error) == "SETTLEMENT_CONFLICT":
                raise KeyError(reservation) from error
            raise

    def classify(self, key, *, kind, fact=None, confirmed=False):
        if kind not in ("temporary", "decision", "preference", "general") or type(confirmed) != bool:
            raise ValueError("INVALID_KIND")
        if fact is not None and (not isinstance(fact, str) or not fact.strip()):
            raise ValueError("INVALID_FACT")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._get(db, key, own=True)
            db.execute("INSERT OR REPLACE INTO labels VALUES(?,?,?,?)", (key, kind, fact, confirmed))
            self._invalidate(db)

    def _invalidate(self, db):
        db.execute("UPDATE generations SET epoch=epoch+1 WHERE project=?", (self.project,))

    def feedback(self, anchor, positive, negative, *, source):
        if source not in ("user", "test") or len({anchor, positive, negative}) != 3:
            raise ValueError("INVALID_COMPARISON")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for key in (anchor, positive, negative):
                self._get(db, key, own=True)
            event = db.execute("""INSERT INTO comparisons(project,anchor,positive,negative,source)
                VALUES(?,?,?,?,?)""", (self.project, anchor, positive, negative, source))
            for key, sign in ((positive, 1), (negative, -1)):
                self.evidence._capture(db, f"pair:{event.lastrowid}", anchor, key, source,
                                       sign, self._get(db, key)["version"])
            self._invalidate(db)
            return event.lastrowid

    def retract(self, event):
        with self.connect() as db:
            cursor = db.execute("UPDATE comparisons SET active=0 WHERE id=? AND project=? AND active=1",
                                (event, self.project))
            if not cursor.rowcount:
                raise KeyError(event)
            self.evidence._undo(db, f"pair:{event}")
            self._invalidate(db)

    def _space(self, db):
        recipe = ENGINES[self._engine(db)] or ENGINES["personal-v1"]
        epoch = db.execute("SELECT epoch FROM generations WHERE project=?", (self.project,)).fetchone()
        generation = epoch[0] if epoch else 0
        cached = self._cached
        if cached is not None and cached[0] == (generation, recipe):
            return cached[1]
        rows = list(db.execute("""SELECT s.id,s.parent,s.created,n.version,n.weight,n.summary,p.payload,
            l.kind,l.fact,l.confirmed,l.rowid AS stamp,t.previous,
            CASE WHEN length(s.prompt)+length(s.answer)>600 THEN s.prompt||char(10)||s.answer END AS body
            FROM sessions s JOIN nodes n USING(id) JOIN projections p USING(id)
            LEFT JOIN labels l USING(id)
            LEFT JOIN threads t USING(id)
            WHERE s.project=? ORDER BY s.rowid""", (self.project,)))
        reviews = db.execute("""SELECT session,report FROM reviews JOIN sessions ON session=id
            WHERE project=? AND undone=0 ORDER BY reviews.rowid""", (self.project,))
        votes = [(key, link["id"], .45 * link["score"]) for key, raw in reviews
                 for link in json.loads(raw)["links"]]
        for a, p, n, source in db.execute("""SELECT anchor,positive,negative,source FROM comparisons
                WHERE project=? AND active=1 ORDER BY id""", (self.project,)):
            confidence = 1. if source == "user" else .75
            votes.extend([(a, p, confidence), (a, n, -confidence)])
        space = recipe.build(rows, votes, features)
        self._cached = (generation, recipe), space
        return space

    def probe(self, query, k=5, leaves=2):
        if type(leaves) != int or not 1 <= leaves <= 1024:
            raise ValueError("INVALID_LEAVES")
        if type(k) != int or not 1 <= k <= 100:
            raise ValueError("INVALID_K")
        with self.connect() as db:
            db.execute("BEGIN")
            space = self._space(db)
            if not space.rows:
                return dict(exact=[], approx=[], total=0, visited=0, recall=None, levels=0)
            return space.probe(features(query[:4000]), k, leaves)

    def space(self, key):
        with self.connect() as db:
            db.execute("BEGIN")
            self._get(db, key, own=True)
            return self._space(db).describe(key)

    def _messages_on(self, db, day, note, query, space):
        # SQLite CURRENT_TIMESTAMP is UTC. Convert both local day boundaries separately.
        def utc_start(value):
            midnight = datetime.combine(value, datetime.min.time())
            return midnight.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

        only_here = bool(re.search(_THIS_CHAT, query))
        rows = db.execute("""
            SELECT s.id,s.project,n.version,s.prompt,s.created,p.level
            FROM sessions s JOIN nodes n USING(id) JOIN threads t USING(id) JOIN privacy p USING(id)
            WHERE s.project=? AND s.created>=? AND s.created<? AND p.level<=?
              AND (?=0 OR t.note=?)
            ORDER BY s.created DESC,s.rowid DESC
        """, (self.project, utc_start(day), utc_start(day + timedelta(days=1)),
              min(2, self.ceiling), int(only_here), note))
        hits = []
        for row in rows:
            key = row["id"]
            if space is not None and (key not in space.lookup or space.lookup[key] in space.hidden):
                continue
            # Use the same disclosure policy, but allow a prior question as evidence.
            clean = disclose(row["prompt"], level=row["level"], ceiling=self.ceiling, query="")
            if not clean:
                continue
            ref = reference(row, 0, 0, len(row["prompt"]))
            hits.append(dict(id=key, project=self.project, version=row["version"],
                             summary=f"{day.isoformat()} 用户发送（摘录） {clean[:240]}",
                             evidence=ref.model_dump(mode="json")))
            if len(hits) == 5:
                break
        return hits

    def recall(self, query, note):
        day = _message_day(query)
        hits = self.search(query) if day is None else []
        with self.connect() as db:
            db.execute("BEGIN")
            recent = db.execute("""
                SELECT s.id,s.project,n.version,n.summary FROM threads t JOIN sessions s USING(id)
                JOIN nodes n USING(id) WHERE t.note=? AND s.project=? ORDER BY t.rowid DESC LIMIT 1
            """, (note, self.project)).fetchone()
            space = self._space(db) if (recent or day) and self._engine(db) != "sparse" else None
            if day is not None:
                if hasattr(self, "trace"):
                    self.trace = dict(engine="sparse", fallback=None, calendar=True)
                return self._messages_on(db, day, note, query, space), recent["id"] if recent else None
            if recent and (space is None or space.lookup[recent["id"]] not in space.hidden):
                hits = self._prioritize(db, query, note, recent, hits)
            allowed = []
            for hit in hits:
                row = db.execute("""SELECT s.id,s.project,n.version,p.level,s.prompt,s.answer
                    FROM sessions s JOIN nodes n USING(id) LEFT JOIN privacy p USING(id)
                    WHERE s.id=? AND s.project=? AND n.version=?""",
                                 (hit["id"], hit["project"], hit["version"])).fetchone()
                if not row or row["project"] not in self.projects:
                    continue
                level = row["level"]
                if level is None:
                    level = classify(row["prompt"] + "\n" + row["answer"])
                selected = outbound_hit(row, hit, query, level, self.ceiling)
                if selected:
                    allowed.append(selected)
            return self._support(db, query, allowed[:5])[:5], recent["id"] if recent else None

    def _prioritize(self, db, query, note, recent, hits):
        best = next((h for h in hits if h["id"] == recent["id"]), dict(recent))
        return [best] + [h for h in hits if h["id"] != recent["id"]]

    def _support(self, db, query, allowed):
        return allowed

    def search(self, query, limit=5, *, as_of=None, sparse_only=False):
        point = features(query[:4000])
        limit = max(0, min(limit, 20))
        if not point or not limit:
            return []
        marks = ",".join("?" for _ in self.projects)
        with self.connect() as db:
            db.execute("BEGIN")
            engine = "sparse" if sparse_only else self._engine(db)
            rows = db.execute(f"""
                SELECT s.id, s.project, n.summary, n.version, n.weight, sum(t.value*q.value)*n.weight score
                FROM json_each(?) q JOIN terms t ON t.term=q.key
                JOIN nodes n ON n.id=t.id JOIN sessions s ON s.id=n.id
                WHERE s.project IN ({marks})
                GROUP BY s.id HAVING score>0.025 ORDER BY score DESC, s.rowid DESC LIMIT ?
            """, (json.dumps(point), *self.projects, 20 if engine != "sparse" else limit))
            hits = [dict(row) for row in rows]
            if engine == "sparse":
                return self.segments.extend(db, point, hits, limit)
            return self._space(db).rank(point, hits, self.project, as_of, ENGINES[engine])[:limit]

    def _snapshot(self, db, key):
        row = self._get(db, key)
        if row["project"] not in self.writable:
            raise KeyError(key)
        vector = dict(db.execute("SELECT term,value FROM terms WHERE id=?", (key,)))
        head = db.execute("SELECT revision FROM heads WHERE id=?", (key,)).fetchone()
        return dict(summary=row["summary"], vector=vector, weight=row["weight"], version=row["version"],
                    revision=head[0] if head else None)

    def inspect(self, key):
        with self.connect() as db:
            return self._snapshot(db, key)

    def _update(self, db, key, summary, vector, weight, revision):
        db.execute("INSERT OR REPLACE INTO heads VALUES(?,?)", (key, revision))
        db.execute("UPDATE nodes SET summary=?,weight=?,version=version+1 WHERE id=?",
                   (summary, min(1.6, max(.4, weight)), key))
        self._index(db, key, vector)

    def learn(self, key, report):
        """整份建议原子写入。仅调整已授权、送入模型且仍是原版本的记录。"""
        validate(report)
        if classify(json.dumps(report, ensure_ascii=False)) >= 3:
            raise ValueError("PRIVATE_REVIEW")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._get(db, key, own=True)
            current = self._snapshot(db, key)
            if db.execute("SELECT 1 FROM reviews WHERE session=?", (key,)).fetchone():
                raise ValueError("已处理过的评分")
            sent = dict(db.execute("SELECT target,version FROM presented WHERE session=?", (key,)))
            previous = {key: current}
            concepts = features(" ".join(report["concepts"]))
            point = blend(current["vector"], features(report["summary"]), .4)
            point = blend(point, concepts, .65)
            target = point
            for link in report["links"]:
                other, score = link["id"], link["score"]
                if other not in sent or other in previous:
                    raise ValueError("来源未提供或重复")
                old = self._snapshot(db, other)
                if sent[other] != old["version"]:
                    raise ValueError("来源已变更")
                previous[other] = old
                self.evidence._capture(db, f"review:{key}", key, other, "model", score, old["version"])
                self._update(db, other, old["summary"], blend(old["vector"], point, .22 * score),
                             old["weight"] + .12 * score, key)
                target = blend(target, old["vector"], .1 * score)
            self._update(db, key, report["summary"], target,
                         current["weight"] + .4 * (report["importance"] - .5), key)
            db.execute("INSERT INTO reviews(session,report,previous) VALUES(?,?,?)",
                       (key, json.dumps(report, ensure_ascii=False), json.dumps(previous)))

    def undo(self, key):
        """后续已有更新时不覆盖新信息，要求按更新倒序操作。"""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._get(db, key, own=True)
            row = db.execute("SELECT previous FROM reviews WHERE session=? AND undone=0", (key,)).fetchone()
            if not row:
                raise ValueError("没有可撤销的更新")
            for other, old in json.loads(row["previous"]).items():
                current = self._snapshot(db, other)
                if current["revision"] != key:
                    raise ValueError("存在较新的修改")
                self._update(db, other, old["summary"], old["vector"], old["weight"], old["revision"])
            self.evidence._undo(db, f"review:{key}")
            db.execute("UPDATE reviews SET undone=1 WHERE session=?", (key,))


def blend(original, other, strength):
    result = Counter(original)
    result.update({term: strength * value for term, value in other.items()})
    return unit(dict(sorted(result.items(), key=lambda item: -abs(item[1]))[:512]))


def validate(report):
    def numeric(x, low):
        return type(x) in (float, int) and low <= x <= 1

    def string(x, limit):
        return isinstance(x, str) and x.strip() and len(x) <= limit

    if not isinstance(report, dict) or set(report) != {"summary", "concepts", "importance", "links"}:
        raise ValueError("模型返回字段不符")
    terms, links = report["concepts"], report["links"]
    if not string(report["summary"], 600) or not numeric(report["importance"], 0):
        raise ValueError("摘要或重要度无效")
    if not isinstance(terms, list) or len(terms) > 12 or not all(string(w, 48) for w in terms):
        raise ValueError("概念无效")
    if not isinstance(links, list) or len(links) > 5:
        raise ValueError("关联数量不符")
    for item in links:
        if (not isinstance(item, dict) or set(item) != {"id", "score"} or
                not string(item["id"], 128) or not numeric(item["score"], -1) or item["score"] == 0):
            raise ValueError("无效的来源或分数")

