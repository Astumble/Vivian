"""Anonymous live projection for the native workbench. No transcript, no model runs, no writes."""
from contextlib import closing
from functools import lru_cache
import itertools
import json
from pathlib import Path
import sqlite3
import threading


@lru_cache(maxsize=1)
def _axes():
    import numpy as np
    # Identical basis to the existing 512-D relative projection. Here the origin stays fixed.
    return np.linalg.qr(np.random.default_rng(81).normal(size=(512, 3)))[0]


def project(point):
    import numpy as np
    v = np.asarray(point)
    if v.shape != (512,) or not .999 <= np.linalg.norm(v) <= 1.001:
        return []
    return (v @ _axes()).round(6).tolist()


def _turns(database, project, ceiling, notes, selected, hits):
    """Only eligible owners and current whole-turn vectors, in a single read transaction."""
    from vivian_agent.application.memory_v7.semantic import LocalBGE
    if not notes or database.is_symlink() or not database.is_file():
        return {}, []
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=.12)) as db:
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='threads'").fetchone():
            return {}, []
        owners = ",".join("?" for _ in notes)
        source = f"""FROM sessions s JOIN threads t USING(id) JOIN nodes n USING(id)
                     JOIN privacy p USING(id)
                     WHERE s.project=? AND p.level BETWEEN 0 AND ? AND t.note IN ({owners})"""
        args = (project, min(ceiling, 2), *notes)
        counts = dict(db.execute("SELECT t.note,count(*) " + source + " GROUP BY t.note", args))
        if not counts:
            return {}, []
        # Prioritize actual recall results, then the selected chat, then the most recent turns.
        # Apply the cap before loading any vector blobs.
        rank = ",".join("?" for _ in hits) or "NULL"
        available = db.execute("SELECT 1 FROM sqlite_master WHERE name='v8_embedding'").fetchone()
        value, join, extra = "NULL", "", ()
        if available:
            value = "e.value"
            join = """LEFT JOIN v8_embedding e ON e.project=? AND e.source=a.id AND e.revision=a.version
                      AND e.encoder=? AND e.message=-1 AND e.start=0 AND e.stop=0
                      AND typeof(e.value)='blob' AND length(e.value)=2048"""
            extra = project, LocalBGE.version
        rows = db.execute(f"""WITH visible AS (
                  SELECT s.id,t.note,t.previous,n.version,s.rowid AS pos,
                         (s.id IN ({rank})) AS recalled,(t.note=?) AS focused
                  {source} ORDER BY recalled DESC,focused DESC,pos DESC LIMIT 1024)
                  SELECT a.id,a.note,a.previous,a.version,{value} FROM visible a {join}
                  ORDER BY a.pos DESC""",
                          (*hits, selected, *args, *extra)).fetchall()
        return counts, rows


def _stamp(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    return info.st_ino, info.st_size, info.st_mtime_ns, info.st_mode


class VectorFeed:
    """Coalesce invalidations off the UI thread. A connection starts with a fresh DB read."""

    def __init__(self, feed):
        self.feed = feed
        self.lock = threading.Condition()
        self.worker = self.wb = self.project = None
        self.selected = None
        self.epoch = self.serial = self.catalog = self.revision = 0
        self.connected = self.dirty = False
        self._reset()

    def _reset(self):
        self.epoch += 1
        self.draft_key = None
        self._operation(0)

    def _operation(self, state, opid=0, point=None, hits=None, elapsed=None):
        self.delivery = None
        self.state, self.opid = state, opid
        self.point, self.hits, self.elapsed = point or [], hits or {}, elapsed
        self.serial += 1

    def _wake(self):
        if self.connected and self.wb is not None:
            self.dirty = True
            self.lock.notify()

    def bind(self, wb):
        from vivian_agent.extensions.agents.vivian import memory_home, project_scope
        scope = project_scope(wb.workspace)
        base = memory_home()
        if base.is_relative_to(wb.workspace) or wb.workspace.is_relative_to(base):
            return
        with self.lock:
            if wb is self.wb:
                return
            self.wb, self.selected = wb, None
            self.project = scope.project_id
            self.ceiling = min(scope.privacy, 2)
            self.database = base / "memory.sqlite"
            self._reset()
            self._wake()

    def focus(self, wb, note):
        # The shell serializes foreground selections. Bind the store and note
        # under one condition so the worker never sees a half-switched tab.
        with self.lock:
            if wb is not self.wb:
                self.bind(wb)
                if wb is not self.wb:
                    return False
            if note != self.selected:
                self.selected = note
                self._reset()
                self._wake()
            return True

    def connection(self, online):
        with self.lock:
            self.connected = online
            self._reset()
            if online and self.worker is None:
                self.worker = threading.Thread(target=self._run, name="VivianVectorSpace", daemon=True)
                self.worker.start()
            self.dirty = True
            self.catalog += 1
            self.revision += 1
            self.lock.notify()

    def refresh(self, source, force=True):
        with self.lock:
            if source is self.wb:
                self.catalog += 1
                self._wake()
            elif self._matches(source):
                if force:
                    self.revision += 1
                self._wake()

    def _matches(self, memory):
        return (self.wb is not None and getattr(memory, "project", None) == self.project
                and Path(memory.path) == self.database)

    def search(self, memory, note, opid):
        with self.lock:
            if not self._matches(memory) or (note and note != self.selected):
                return None
            self.draft_key = None
            self._operation(3, opid)
            self._wake()
            return self.serial

    def result(self, token, point, hits, fallback, failed, ms):
        with self.lock:
            if token != self.serial or self.state != 3:
                return
            state = 6 if failed else 7 if fallback == "NO_INDEX" else 5 if fallback or not point else 4
            ranks = {h["id"]: (h.get("version"), i) for i, h in enumerate(hits[:20], 1)
                     if h.get("project") == self.project} if state == 4 else {}
            self._operation(state, self.opid, point if state == 4 else [], ranks, ms)
            self._wake()
            return self.serial

    def delivered(self, token, note, delivery):
        with self.lock:
            if (token != self.serial or self.selected != note or self.state not in (4, 5, 7)
                    or not self.connected):
                return
            self.delivery = delivery
            self.serial += 1
            self._wake()

    def draft(self, source, action, text):
        """Only pair the existing, permitted intent inference with its live chat revision."""
        from vivian_agent.application.memory_policy import classify
        with self.lock:
            if not self.selected or (action == "clear" and self.state not in (1, 2)):
                return
            self.draft_key = None
            if action == "text" and source.semantic and text.strip() and classify(text) == 1:
                self.draft_key = (id(source.model), hash(text[-192:]))
            self._operation(0 if action == "clear" else 1)
            self._wake()

    def intent(self, model, text):
        with self.lock:
            if self.draft_key == (id(model), hash(text[-192:])):
                return self.serial

    def input_point(self, token, point, eid, ms):
        with self.lock:
            if self.serial == token and self.state == 1 and point:
                self.draft_key = None
                self._operation(2, eid, point, elapsed=ms)
                self._wake()

    def _run(self):
        previous = stamp = workspace = reader = None
        while not self.feed.stop.is_set():
            with self.lock:
                self.lock.wait_for(lambda: self.feed.stop.is_set() or self.dirty,
                                   timeout=1.25 if self.connected else None)
                if self.feed.stop.is_set():
                    return
                self.dirty = False
                if not self.connected or self.wb is None:
                    previous = stamp = workspace = reader = None
                    continue
                wb, database, project_id, ceiling = self.wb, self.database, self.project, self.ceiling
                catalog, revision = self.catalog, self.revision
                epoch, serial, selected, hits = self.epoch, self.serial, self.selected, self.hits
                values = dict(epoch=epoch, state=self.state, point=self.point, opid=self.opid)
                if self.delivery is not None:
                    values["delivery"] = self.delivery
                if self.elapsed is not None:
                    values["ms"] = round(self.elapsed, 3)
            try:
                files = (database, Path(str(database) + "-wal"), wb.notes.notes_dir)
                current = tuple(_stamp(f) for f in files)
                signature = (current, catalog, revision, serial)
                if signature == stamp:
                    continue
                if workspace is not wb:
                    reader = _Workspace(wb, database, project_id, ceiling)
                    workspace = wb
                reader.fill(values, (catalog, current[-1]), (revision, *current[:2]), selected, hits)
            except Exception:
                # A read failure must clear the last picture. Retry without touching the store.
                signature = workspace = reader = None
                values = dict(epoch=epoch, active=0, state=8, point=[], opid=0, chats=[], nodes=[])
            with self.lock:
                if not self.connected or self.serial != serial or self.dirty:
                    continue
                if values != previous:
                    if not self.feed.send("vector", "snapshot", **values):
                        stamp = None
                        continue
                    previous = values
                stamp = signature


class _Workspace:
    """Worker-owned metadata. Read the note catalog only when it can have changed."""

    def __init__(self, wb, database, project_id, ceiling):
        self.wb, self.database = wb, database
        self.project, self.ceiling = project_id, ceiling
        self.catalog = self.index = self.window = None
        self.aliases = itertools.count(1)
        self.chats, self.turns, self.counts = {}, {}, {}
        self.rows = []

    def _ids(self, keys, prior):
        return {k: prior[k] if k in prior else next(self.aliases) for k in keys}

    def _read(self, index, selected, hits):
        # Keep only this source's current display window. Never retain embedding blobs.
        counts, rows = _turns(self.database, self.project, self.ceiling, self.chats, selected, hits)
        self.turns = self._ids((r[0] for r in reversed(rows)), self.turns)
        owners = {r[0]: r[1] for r in rows}
        projected = []
        for key, note, prev, version, value in rows:
            xyz = []
            if value is not None:
                import numpy as np
                xyz = project(np.frombuffer(value, dtype="<f4"))
            prior = self.turns[prev] if owners.get(prev) == note else 0
            projected.append((key, note, prior, version, xyz))
        self.index, self.counts, self.rows = index, counts, projected
        # A partial window must be read again when the SQL priority changes.
        self.window = (selected, frozenset(hits)) if sum(counts.values()) > len(rows) else None

    def fill(self, values, catalog, index, selected, hits):
        if catalog != self.catalog:
            notes = [n["id"] for n in self.wb.notes.list_notes() if n.get("kind") == "chat"]
            if len(notes) > 2048:
                raise ValueError("WORKSPACE_LIMIT")
            if self.chats.keys() != set(notes):
                self.index = None
            self.chats = self._ids(notes, self.chats)
            self.catalog = catalog
        if selected and selected not in self.chats:
            values.update(state=0, opid=0, point=[])
            values.pop("ms", None)
            values.pop("delivery", None)
            hits = {}
        if self.index != index or (self.window is not None and self.window != (selected, frozenset(hits))):
            self._read(index, selected, hits)
        chats = [[alias, self.counts.get(key, 0)] for key, alias in self.chats.items()]
        # Preserve the original order: hits, current chat, newest first within each group.
        rows = sorted(self.rows, key=lambda r: (r[0] not in hits, r[1] != selected))
        nodes = []
        for key, note, prior, version, xyz in rows:
            expected, rank = hits.get(key, (None, 0))
            nodes.append([self.turns[key], self.chats[note], prior, version,
                          rank if xyz and expected == version else 0, *xyz])
        values.update(active=self.chats.get(selected, 0), chats=chats, nodes=nodes)
        # Reserve room for the pipe envelope. Keep the complete catalog and true counts.
        size = len(json.dumps(values, separators=(",", ":")))
        while size > 258048 and nodes:
            size -= len(json.dumps(nodes.pop(), separators=(",", ":"))) + 1
        if len(nodes) < len(rows):
            kept = {row[0] for row in nodes}
            for row in nodes:
                if row[2] not in kept:
                    row[2] = 0
