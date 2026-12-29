"""Local release rehearsal. Never writes the deployment ledger or accepts external reports."""
import json
import sqlite3
from hashlib import sha256
from pathlib import Path
from time import time
from uuid import uuid4

from contracts.v1 import Evaluation, Scope, SpaceSnapshot
from vivian_agent import __version__
from ...memory import Memory
from ...memory_lab import build_id
from .. import Context, encoder
from ..evidence import training_data
from ..vectors import VectorIndex


def _build():
    return sha256((__version__ + build_id()).encode() + Path(__file__).read_bytes()).hexdigest()


def _body(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value):
    return sha256(_body(value).encode()).hexdigest()


class _PinnedIndex(VectorIndex):
    def _latest(self, db):
        return self.memory.pin


class _Reader(Memory):
    @property
    def vectors(self):
        return _PinnedIndex(self)


class ReleaseLab:
    """One project per disposable file. A trusted test host owns the approval simulation."""

    @classmethod
    def create(cls, path, project):
        path = Path(path).resolve()
        path.touch(exist_ok=False)
        memory = Memory(path, project)
        with memory.connect() as db:
            db.executescript("""
                CREATE TABLE v27_head(project TEXT PRIMARY KEY, revision INTEGER, stack TEXT);
                CREATE TABLE v27_reports(digest TEXT PRIMARY KEY, body TEXT, state TEXT, token TEXT);
                CREATE UNIQUE INDEX v27_pending ON v27_reports(state) WHERE state='pending';
                CREATE TABLE v27_history(revision INTEGER PRIMARY KEY, action TEXT, digest TEXT);
            """)
            db.execute("INSERT INTO v27_head VALUES(?,0,'[]')", (project,))
        return cls(path, project)

    @classmethod
    def open(cls, path, project):
        return cls(Path(path).resolve(), project)

    def __init__(self, path, project):
        # Check the rehearsal marker read-only before Memory runs migrations.
        try:
            db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
            try:
                if db.execute("SELECT project FROM v27_head").fetchall() != [(project,)]:
                    raise PermissionError("NOT_THIS_LAB")
            finally:
                db.close()
        except sqlite3.Error as exc:
            raise PermissionError("NOT_THIS_LAB") from exc
        self.memory = Memory(path, project, engine="sparse")

    def _head(self, db):
        row = db.execute("SELECT revision,stack FROM v27_head WHERE project=?",
                         (self.memory.project,)).fetchone()
        return row[0], json.loads(row[1])

    def _report(self, db, key):
        row = db.execute("SELECT body FROM v27_reports WHERE digest=?", (key,)).fetchone()
        if not row or sha256(row[0].encode()).hexdigest() != key:
            raise PermissionError("INVALID_REPORT")
        return json.loads(row[0])

    def status(self):
        with self.memory.connect() as db:
            db.execute("BEGIN")
            revision, stack = self._head(db)
            active = self._report(db, stack[-1]) if stack else {}
            pending = db.execute("SELECT 1 FROM v27_reports WHERE state='pending'").fetchone()
            return dict(simulated=True, revision=revision, pending=bool(pending),
                        mode=active.get("mode", "sparse"), index=active.get("index"),
                        report=stack[-1] if stack else None)

    def _port(self, mode):
        project = self.memory.project
        scope = Scope(version="1", project_id=project, readable=(project,), writable=(project,),
                      purpose="learn", policy_version="v27", privacy=2)
        ctx = Context(self.memory.path, scope, {})
        return encoder.mock_encoder(ctx) if mode == "plugin" else encoder.hash_encoder(ctx)

    def _index_digest(self, db, snapshot):
        key = (self.memory.project, snapshot.index_generation)
        row = db.execute("SELECT snapshot FROM v12_generations WHERE project=? AND generation=?", key).fetchone()
        if not row or SpaceSnapshot.model_validate_json(row[0]) != snapshot:
            raise PermissionError("INVALID_INDEX")
        digest = sha256()
        for doc in db.execute("""SELECT c.source,c.revision,c.body FROM v12_members m
                               JOIN v12_cache c ON c.id=m.doc AND c.project=m.project
                               WHERE m.project=? AND m.generation=? ORDER BY c.source""", key):
            digest.update(_body(tuple(doc)).encode())
        return digest.hexdigest()

    def _binding(self, db, snapshot):
        project = self.memory.project
        revision, _ = self._head(db)
        events = db.execute("SELECT coalesce(max(seq),0) FROM v13_events WHERE project=?",
                            (project,)).fetchone()[0]
        roots = db.execute("SELECT coalesce(max(seq),0) FROM v19_roots WHERE project=? AND snapshot=?",
                           (project, snapshot.snapshot_id)).fetchone()[0]
        return dict(revision=revision, epoch=self.memory.vectors._epoch(db), events=events, roots=roots,
                    documents=self._index_digest(db, snapshot))

    def _run(self, mode, query, snap=None):
        if mode == "sparse":
            return self.memory.recall(query, "")[0]
        reader = _Reader(self.memory.path, self.memory.project,
                         engine="personal-v1" if mode == "engine" else "sparse")
        reader.pin = snap
        if mode == "engine":
            return reader.recall(query, "")[0]
        if mode == "plugin":
            result = reader.dense.search(query, self._port(mode))
            if result["fallback"]:
                raise ValueError(result["fallback"])
        elif mode == "bundle":
            fusion = reader.fusion
            fusion.prepare(snap)
            result = fusion.search(query, self._port(mode))
            if result["degraded"]:
                raise ValueError("DEGRADED_BUNDLE")
        else:
            raise ValueError("UNKNOWN_MODE")
        return result["hits"]

    def stage(self, mode, *, query, expected, rebuild=False):
        if mode not in ("plugin", "bundle", "engine"):
            raise ValueError("UNKNOWN_MODE")
        port = self._port(mode)
        active = self.status()["index"]
        if active and active["dimension"] != port.dimension and rebuild is not True:
            raise ValueError("REBUILD_REQUIRED")
        snap = self.memory.vectors.rebuild(port)
        if mode == "bundle":
            try:
                self.memory.forest.view(snap)
            except KeyError:
                docs, _, _ = training_data(self.memory, snap)
                self.memory.forest.grow(snap, roots=sorted(docs)[::4])
        with self.memory.connect() as db:
            db.execute("BEGIN")
            binding = self._binding(db, snap)
            if len(self.memory.vectors.read(snap)) != db.execute(
                    "SELECT count(*) FROM sessions WHERE project=?", (self.memory.project,)).fetchone()[0]:
                raise PermissionError("INCOMPLETE_INDEX")
        hits = self._run(mode, query, snap)
        hit = bool(hits and hits[0]["id"] == expected)
        assessment = Evaluation(version="1", kind="evaluation", project_id=self.memory.project,
                                run_id=uuid4().hex, build=_build(), dataset="synthetic-v27",
                                profile=mode, metrics={"hit": float(hit)},
                                violations=() if hit else ("MISS",), fallback_id="sparse")
        report = dict(simulated=True, mode=mode, evaluation=assessment.model_dump(mode="json"),
                      index=snap.model_dump(mode="json"), binding=binding, expires=time()+600)
        with self.memory.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if (binding != self._binding(db, snap) or binding["epoch"] != snap.watermark
                    or self.memory.vectors._latest(db) != snap):
                raise PermissionError("STALE_REPORT")
            db.execute("INSERT INTO v27_reports VALUES(?,?,'staged',NULL)", (_digest(report), _body(report)))
        return report

    def _check(self, db, key):
        report = self._report(db, key)
        assessment = report["evaluation"]
        snap = SpaceSnapshot.model_validate(report["index"])
        if (assessment["violations"] or assessment["project_id"] != self.memory.project
                or assessment["build"] != _build() or time() >= report["expires"]
                or self._binding(db, snap) != report["binding"]
                or self.memory.vectors._latest(db) != snap):
            raise PermissionError("STALE_OR_FAILED")
        return report

    def simulate_approval(self, report, *, confirm=False):
        if confirm is not True:
            raise PermissionError("CONFIRM_REQUIRED")
        key, token = _digest(report), uuid4().hex
        with self.memory.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._check(db, key)
            if not db.execute("""UPDATE v27_reports SET state='approved',token=?
                                 WHERE digest=? AND state='staged'""", (token, key)).rowcount:
                raise PermissionError("ALREADY_USED")
        return token

    def activate(self, report, approval=None):
        if not approval:
            raise PermissionError("APPROVAL_REQUIRED")
        return self.finish_switch(self.begin_switch(report, approval))

    def begin_switch(self, report, approval):
        key, pending = _digest(report), uuid4().hex
        with self.memory.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._check(db, key)
            if db.execute("SELECT 1 FROM v27_reports WHERE state='pending'").fetchone():
                raise PermissionError("SWITCH_PENDING")
            if not db.execute("""UPDATE v27_reports SET state='pending',token=?
                                 WHERE digest=? AND state='approved' AND token=?""",
                              (pending, key, approval)).rowcount:
                raise PermissionError("APPROVAL_REQUIRED")
        return pending

    def _move(self, db, revision, stack, action, key):
        db.execute("UPDATE v27_head SET revision=?,stack=? WHERE project=?",
                   (revision+1, _body(stack), self.memory.project))
        db.execute("INSERT INTO v27_history VALUES(?,?,?)", (revision+1, action, key))

    def finish_switch(self, pending):
        with self.memory.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT digest FROM v27_reports WHERE state='pending' AND token=?",
                             (pending,)).fetchone()
            if not row:
                raise PermissionError("NOT_PENDING")
            key = row[0]
            self._check(db, key)
            revision, stack = self._head(db)
            self._move(db, revision, [*stack, key], "switch", key)
            db.execute("UPDATE v27_reports SET state='used',token=NULL WHERE digest=?", (key,))
        return revision+1

    def rollback(self, *, expected_revision, confirm=False):
        with self.memory.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            revision, stack = self._head(db)
            if (confirm is not True or type(expected_revision) is not int
                    or expected_revision != revision or not stack):
                raise PermissionError("CHECK_ROLLBACK_TARGET")
            if db.execute("SELECT 1 FROM v27_reports WHERE state='pending'").fetchone():
                raise PermissionError("SWITCH_PENDING")
            self._move(db, revision, stack[:-1], "rollback", stack[-1])
        return revision+1

    def recover(self):
        """Explicit exclusive startup step. Opening a second reader never cancels a writer."""
        with self.memory.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            return bool(db.execute("""UPDATE v27_reports SET state='aborted',token=NULL
                                      WHERE state='pending'""").rowcount)

    def _fallback(self, query, reason):
        return dict(mode="sparse", hits=self._run("sparse", query), fallback=reason)

    def search(self, query):
        with self.memory.connect() as db:
            db.execute("BEGIN")
            _, stack = self._head(db)
            if not stack:
                return self._fallback(query, None)
            try:
                report = self._report(db, stack[-1])
                snap = SpaceSnapshot.model_validate(report["index"])
                binding = self._binding(db, snap)
            except (PermissionError, ValueError):
                return self._fallback(query, "INVALID_INDEX")
        mode, original = report["mode"], report["binding"]
        if binding["documents"] != original["documents"]:
            return self._fallback(query, "INVALID_INDEX")
        if report["evaluation"]["build"] != _build():
            return self._fallback(query, "STALE_BUILD")
        if mode == "bundle" and any(binding[k] != original[k] for k in ("epoch", "events", "roots")):
            return self._fallback(query, "STALE_PROFILE")
        try:
            hits = self._run(mode, query, snap)
        except (ValueError, KeyError, ImportError, ArithmeticError):
            return self._fallback(query, "READER_FAILED")
        return dict(mode=mode, hits=hits, fallback=None)
