"""Sparse exact dot products over the existing, versioned terms-v1 projections."""
from array import array
import json
from threading import Lock

import numpy as np

from ..memory import features


class Postings:
    """Only the current scope lives in memory. Query original summaries for finalists only."""
    def __init__(self) -> None:
        self.lock = Lock()
        self.key = self.epoch = None
        self.tail = 0
        self.keys = []
        self.terms = {}

    def _read(self, memory, db):
        token, = db.execute("SELECT token FROM v8_flat_state").fetchone()
        key = memory.path, memory.project, memory.ceiling, token
        epoch = db.execute("SELECT epoch FROM generations WHERE project=?", (memory.project,)).fetchone()
        epoch = epoch[0] if epoch else 0
        if self.key == key and epoch == self.epoch:
            return
        end, = db.execute("SELECT coalesce(max(rowid),0) FROM sessions WHERE project=?",
                          (memory.project,)).fetchone()
        if self.key != key or self.epoch is None or epoch < self.epoch or end < self.tail:
            self.keys, self.terms, self.tail = [], {}, 0
        self.key = None
        rows = db.execute("""SELECT s.id,x.payload,n.weight,x.codec
            FROM sessions s INDEXED BY by_project CROSS JOIN privacy p ON p.id=s.id
            CROSS JOIN nodes n ON n.id=s.id CROSS JOIN projections x ON x.id=s.id
            WHERE s.project=? AND s.rowid>? AND p.level<=? ORDER BY s.rowid""",
            (memory.project, self.tail, min(memory.ceiling, 2)))
        for source, payload, weight, codec in rows:
            if codec != "terms-v1":
                raise ValueError("UNKNOWN_PROJECTION")
            i = len(self.keys)
            self.keys.append(source)
            for term, value in json.loads(payload).items():
                if term not in self.terms:
                    self.terms[term] = array("I"), array("d")
                positions, values = self.terms[term]
                positions.append(i)
                values.append(weight * value)
        self.key, self.tail, self.epoch = key, end, epoch

    def search(self, memory, query: str, limit: int) -> list[dict]:
        point = features(query[:4000])
        if not point:
            return []
        with memory.connect() as db:
            if self.key is None:
                db.execute("PRAGMA mmap_size=268435456").fetchone()
            db.execute("BEGIN")
            with self.lock:
                self._read(memory, db)
                scores = np.zeros(len(self.keys))
                for term, v in point.items():
                    if term in self.terms:
                        positions, values = self.terms[term]
                        scores[np.frombuffer(positions, dtype=np.uint32)] += v * np.frombuffer(values)
                # Identical scores: latest source first, like the SQLite path.
                order = np.flatnonzero(scores > .025)[::-1]
                order = order[np.argsort(-scores[order], kind="stable")[:limit]]
                top = [(self.keys[i], float(scores[i])) for i in order]
            hits = []
            for key, score in top:
                row = db.execute("""SELECT s.id,s.project,n.summary,n.version,n.weight
                    FROM sessions s JOIN nodes n USING(id) JOIN privacy p USING(id)
                    WHERE s.project=? AND s.id=? AND p.level<=?""",
                    (memory.project, key, min(memory.ceiling, 2))).fetchone()
                if row:
                    hits.append(dict(row, score=score))
            return memory.segments.extend(db, point, hits, limit)
