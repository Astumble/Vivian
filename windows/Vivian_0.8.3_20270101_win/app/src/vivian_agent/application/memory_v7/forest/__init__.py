"""Reversible branch roots, independent of conversation history."""
import json
import math

from ..evidence import training_data

STATEMENTS = ("""CREATE TABLE v19_roots(
    seq INTEGER PRIMARY KEY, project TEXT, snapshot TEXT, cause TEXT, roots TEXT, previous INTEGER)""",
    "CREATE INDEX v19_by_snapshot ON v19_roots(project,snapshot,seq)")


def _members(weights):
    total = sum(weights.values())
    return {r: v / total for r, v in weights.items()} if total else {}


def _route(members, branches):
    ids = [k for k, weights in members.items() if not branches or weights.keys() & branches]
    return {"global": not branches, "ids": sorted(ids)}


def membership(docs, roots, events):
    corrections = {(e.anchor, e.target): e.sign * e.confidence for _, e in events}
    members = {}
    for key, doc in docs.items():
        weights = {}
        for r in roots:
            score = math.sumprod(doc.values, docs[r].values) + .5 * corrections.get((key, r), 0)
            if score > .25:
                weights[r] = score
        members[key] = _members(weights)
    return members


class Forest:
    def __init__(self, memory):
        self.m = memory

    def _latest(self, db, snap):
        return db.execute("""SELECT * FROM v19_roots WHERE project=? AND snapshot=?
            ORDER BY seq DESC LIMIT 1""", (self.m.project, snap.snapshot_id)).fetchone()

    def _save(self, db, snap, roots, cause, previous):
        db.execute("""INSERT INTO v19_roots(project,snapshot,cause,roots,previous) VALUES(?,?,?,?,?)""",
                   (self.m.project, snap.snapshot_id, cause, json.dumps(roots), previous))

    def grow(self, snapshot, *, roots=None, previous=None):
        docs, _, _ = training_data(self.m, snapshot)
        if previous is not None:
            if (roots is not None or previous.index_generation >= snapshot.index_generation
                    or (previous.encoder_id, previous.encoder_revision, previous.dimension) !=
                       (snapshot.encoder_id, snapshot.encoder_revision, snapshot.dimension)):
                raise ValueError("INCOMPATIBLE_FOREST")
            old = self.view(previous)
            roots = [r for r in old["roots"] if r in docs]
            for k in sorted(docs.keys() - old["members"].keys()):
                if not any(math.sumprod(docs[k].values, docs[r].values) > .25 for r in roots):
                    roots.append(k)
        if roots is None:
            raise ValueError("MISSING_ROOTS")
        roots = list(dict.fromkeys(roots))
        if not roots or not set(roots) <= docs.keys():
            raise ValueError("INVALID_ROOTS")
        with self.m.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = self._latest(db, snapshot)
            if not prior or json.loads(prior["roots"]) != roots:
                self._save(db, snapshot, roots, "grow", prior["seq"] if prior else None)
        return self.view(snapshot)

    def view(self, snapshot):
        docs, events, watermark = training_data(self.m, snapshot)
        with self.m.connect() as db:
            row = self._latest(db, snapshot)
        if not row:
            raise KeyError("NO_FOREST")
        roots = [r for r in json.loads(row["roots"]) if r in docs]
        return dict(project=self.m.project, snapshot_id=snapshot.snapshot_id, revision=row["seq"],
                    watermark=watermark, roots=roots, members=membership(docs, roots, events))

    def route(self, snapshot, key):
        members = self.view(snapshot)["members"]
        return _route(members, members[key].keys())

    def route_live(self, docs, query, edges, representatives=None):
        """Derive soft branches from this authorized version only. Never mutate a snapshot."""
        import numpy as np
        keys = list(docs)
        if not keys:
            return {}, dict(roots=0, routed=0, **{"global": True})
        # Promote distant representatives. Bound work by 12 passes over the current vectors.
        matrix = np.stack([docs[k] for k in keys])
        roots = list(representatives or {})
        columns = [np.einsum("ij,j->i", matrix, representatives[r]) for r in roots]
        nearest = np.full(len(keys), -1.)
        for _ in range(0 if representatives is not None else min(len(keys), 12)):
            unseen = np.flatnonzero(nearest < .68)
            if not len(unseen):
                break
            i = unseen[0]
            roots.append(keys[i])
            col = np.einsum("ij,j->i", matrix, matrix[i])
            columns.append(col)
            nearest = np.maximum(nearest, col)
            nearest[i] = 1.
        def assign(scores, minimum):
            top = sorted(scores.items(), key=lambda item: -item[1])[:2]
            return _members({k: s for k, s in top if s >= minimum and s >= top[0][1] - .09})

        centers = docs if representatives is None else representatives
        branches = assign({r: float(query @ centers[r]) for r in roots}, .45)
        members = {}
        for i, key in enumerate(keys):
            links = edges.get(key, {})
            members[key] = assign({r: float(col[i]) + .5 * links.get(r, 0.)
                                   for r, col in zip(roots, columns)}, .25)
        routed = _route(members, branches.keys())
        # A weak query takes the global route with no inferred branch advantage.
        scores = {k: sum(w * members[k].get(r, 0.) for r, w in branches.items())
                  for k in routed["ids"]} if branches else {}
        return scores, dict(roots=len(roots), routed=len(scores), **{"global": routed["global"]})

    def adjust(self, snapshot, cause, key, *, into=None, capacity=32):
        state = self.view(snapshot)
        roots, members = state["roots"], state["members"]
        if key not in members:
            raise KeyError("UNKNOWN_MEMBER")
        if cause == "overload":
            if key not in roots or type(capacity) is not int or capacity < 1:
                raise ValueError("INVALID_BRANCH")
            branch = [k for k in members if key in members[k]]
            choices = [k for k in branch if k not in roots]
            if len(branch) <= capacity or not choices:
                return state
            docs, _, _ = training_data(self.m, snapshot)
            # Promote the least similar member of this branch, keeping old source IDs.
            roots.append(min(choices, key=lambda k: (math.sumprod(docs[key].values, docs[k].values), k)))
        elif cause == "merge":
            if key not in roots or into not in roots or key == into or into not in members[key]:
                raise ValueError("INVALID_MERGE")
            roots.remove(key)
        elif cause in ("new", "miss", "conflict"):
            if key in roots:
                return state
            roots.append(key)
        else:
            raise ValueError("UNKNOWN_CAUSE")
        with self.m.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if self._latest(db, snapshot)["seq"] != state["revision"]:
                raise ValueError("FOREST_CHANGED")
            self._save(db, snapshot, roots, cause, state["revision"])
        return self.view(snapshot)

    def undo(self, snapshot):
        self.m.vectors.read(snapshot)
        with self.m.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self._latest(db, snapshot)
            if not current or current["previous"] is None:
                raise ValueError("NOTHING_TO_UNDO")
            prior = db.execute("SELECT * FROM v19_roots WHERE seq=? AND project=? AND snapshot=?",
                               (current["previous"], self.m.project, snapshot.snapshot_id)).fetchone()
            self._save(db, snapshot, json.loads(prior["roots"]), "undo", prior["previous"])
        return self.view(snapshot)
