"""Versioned, resumable personal projection over a read-only document generation."""
from hashlib import sha256
import json

import numpy as np
from ..evidence import training_data

STATEMENTS = ("""CREATE TABLE v18_checkpoints(
    project TEXT, snapshot TEXT, algorithm TEXT, prefix TEXT, position INTEGER,
    watermark INTEGER, updates INTEGER, weights BLOB, velocity BLOB,
    PRIMARY KEY(project,snapshot,algorithm,prefix))""",)
ALGORITHM = "cosine-margin-v1"


def unit(x):
    return x / max(np.linalg.norm(x), 1e-12)


def gradient(w, q, pos, neg):
    raw = [w @ x for x in (q, pos, neg)]
    a, b, c = map(unit, raw)
    if a @ (b - c) >= .25:
        return None
    # Derivative of cosine(q,n) - cosine(q,p) through L2 normalization.
    result = np.zeros_like(w)
    for v, z, g, x in zip(raw, (a, b, c), (c-b, -a, a), (q, pos, neg)):
        result += np.outer((g - z * (z @ g)) / max(np.linalg.norm(v), 1e-8), x)
    return result / max(1., np.linalg.norm(result))


class Projection:
    def __init__(self, memory):
        self.m = memory

    def train(self, snapshot, *, steps=None):
        return self._fit(snapshot, steps=steps)[0]

    def _fit(self, snapshot, *, steps=None):
        if steps is not None and (type(steps) is not int or steps < 1):
            raise ValueError("INVALID_STEPS")
        docs, events, watermark = training_data(self.m, snapshot)
        x = {key: np.array(doc.values) for key, doc in docs.items()}
        d = snapshot.dimension
        shape = min(128, d), d
        w = np.eye(d) if d <= 128 else np.random.default_rng(17).normal(0, 128**-.5, shape)
        velocity = np.zeros_like(w)
        identity = self.m.project, snapshot.snapshot_id, ALGORITHM
        digest = sha256(json.dumps(sorted(x)).encode())
        prefixes = [digest.hexdigest()]
        for seq, event in events:
            digest.update(f"{seq};".encode())
            prefixes.append(digest.hexdigest())
        resumed = updates = 0
        with self.m.connect() as db:
            for row in db.execute("""SELECT * FROM v18_checkpoints WHERE project=? AND snapshot=?
                    AND algorithm=? AND position<=? ORDER BY position DESC""", (*identity, len(events))):
                if prefixes[row["position"]] == row["prefix"]:
                    resumed, updates = row["position"], row["updates"]
                    w, velocity = [np.frombuffer(row[k], dtype="<f8").reshape(shape).copy()
                                   for k in ("weights", "velocity")]
                    break
        complete = steps is None or resumed + steps >= len(events)
        if not complete:
            events = events[:resumed + steps]
            watermark = events[-1][0]
        edges = {}
        for i, (_, e) in enumerate(events):
            neighbors = edges.setdefault(e.anchor, {})
            neighbors[e.target] = e.sign * e.confidence
            if i < resumed:
                continue
            for other, score in neighbors.items():
                if score * neighbors[e.target] >= 0:
                    continue
                pos, neg = (e.target, other) if e.sign > 0 else (other, e.target)
                grad = gradient(w, x[e.anchor], x[pos], x[neg])
                if grad is not None:
                    velocity = .8 * velocity + abs(score) * e.confidence * grad
                    w -= .15 * velocity
                    updates += 1
        with self.m.connect() as db:
            db.execute("""INSERT OR REPLACE INTO v18_checkpoints VALUES(?,?,?,?,?,?,?,?,?)""",
                       (*identity, prefixes[len(events)], len(events), watermark, updates,
                        w.astype("<f8").tobytes(), velocity.astype("<f8").tobytes()))
        base = {k: unit(w @ v) for k, v in x.items()}
        vectors = {}
        for key, v in base.items():
            neighbors = edges.get(key, {})
            mix = sum(max(0., score) * base[t] for t, score in neighbors.items())
            z = unit(v + .2 * mix / max(1., sum(max(s, 0.) for s in neighbors.values())))
            vectors[key] = z.tolist()
        return dict(project=self.m.project, snapshot_id=snapshot.snapshot_id, algorithm=ALGORITHM,
                    resumed=resumed, updates=updates, watermark=watermark, complete=complete, vectors=vectors), w
