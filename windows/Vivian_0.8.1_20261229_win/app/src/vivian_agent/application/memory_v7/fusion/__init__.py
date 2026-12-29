"""Explicit, read-only retrieval over local evidence. Training is a separate host action."""
import re
import numpy as np
from contracts.v1 import Recall
from ..projection import unit
from ..evidence import training_data
from ..metric import fit_local
from ..privacy import disclose
from ..segments import ranges, reference

DEFAULT = dict(sparse=1., dense=.7, exact=1.5, personal=.3, tree=.2, graph=.2, time=.5, feedback=1.)
CODE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9]*(?:[._-][A-Za-z0-9]+)+|\b[A-Za-z]{2,}\d{2,}\b")


def rank(hits, weights, limit, cutoff=0.):
    results = []
    for hit in hits:
        parts = {k: weights[k]*v for k, v in hit["routes"].items()}
        score = sum(parts.values())
        if score > cutoff:
            results.append(dict(hit, score=score, contributions=parts))
    return sorted(results, key=lambda h: (-h["score"], h["id"]))[:limit]


class Fusion:
    def __init__(self, memory):
        self.m = memory
        self._profile = None

    def prepare(self, snapshot):
        """Host-side computation. Queries use a pinned generation and never train."""
        space, matrix = self.m.projection._fit(snapshot)
        docs, events, watermark = training_data(self.m, snapshot)
        vectors = {k: np.asarray(v) for k, v in space["vectors"].items()}
        if docs.keys() != vectors.keys() or watermark != space["watermark"]:
            raise ValueError("STALE_TRAINING_VIEW")
        links = {}
        for _, e in events:
            if e.origin in ("user", "test"):
                pos, neg = links.setdefault(e.anchor, ([], []))
                (pos if e.sign > 0 else neg).append((vectors[e.target], e.confidence))
        local = {key: fit_local(vectors[key], *pair) for key, pair in links.items()}
        try:
            tree = self.m.forest.view(snapshot)
        except KeyError:
            tree = None
        self._profile = snapshot, watermark, matrix, vectors, local, tree

    def _personal(self, db, encoder, query, allowed, scores, degraded, ceiling):
        if not self._profile:
            degraded.append("NO_PROFILE")
            return
        snap, watermark, matrix, vectors, local, tree = self._profile
        revision = db.execute("SELECT coalesce(max(seq),0) FROM v13_events WHERE project=?",
                              (self.m.project,)).fetchone()[0]
        if (snap != self.m.vectors._latest(db) or snap.watermark != self.m.vectors._epoch(db)
                or revision != watermark or vectors.keys() != allowed.keys()
                or ceiling < min(2, self.m.ceiling)):
            degraded.append("STALE_PROFILE")
            return
        try:
            embedding = encoder.query(Recall(version="1", kind="recall", project_id=self.m.project, query=query))
            snap.check(embedding)
        except (ValueError, RuntimeError, OSError, ImportError, ArithmeticError, TypeError):
            degraded.append("PERSONAL_QUERY_FAILED")
            return
        q = unit(matrix @ embedding.values)
        affinity = {k: max(0., float(q @ v)) for k, v in vectors.items()}
        for k, similarity in affinity.items():
            if similarity >= .35:
                routes = scores.setdefault(k, {})
                routes["personal"] = similarity
                if k in local and not local[k].fallback:
                    distance = local[k].explain(q - vectors[k])["distance2"]
                    routes["personal"] /= 1 + distance
        if not tree:
            degraded.append("NO_FOREST")
            return
        current = self.m.forest._latest(db, snap)
        if not current or current["seq"] != tree["revision"] or tree["watermark"] != watermark:
            degraded.append("STALE_FOREST")
            return
        for k, memberships in tree["members"].items():
            score = sum(weight * affinity[root] for root, weight in memberships.items())
            if score >= .25:
                scores.setdefault(k, {})["tree"] = score

    def _expand(self, seeds, allowed, scores):
        for key in list(seeds)[:5]:
            links = self.m.history.neighbors(key)
            value = min(1., seeds[key]["score"])
            for neighbor in (links["parent"], links["previous"], *links["children"], *links["next"]):
                if neighbor in allowed:
                    routes = scores.setdefault(neighbor, {})
                    routes["graph"] = max(value, routes.get("graph", 0.))

    def search(self, query, encoder=None, *, limit=5, fact=None, at=None, anchor=None,
               weights=None, cutoff=0.):
        weights = DEFAULT if weights is None else weights
        if (not isinstance(weights, dict) or weights.keys() != DEFAULT.keys()
                or any(type(x) not in (int, float) or not 0 <= x <= 2 for x in (*weights.values(), cutoff))):
            raise ValueError("INVALID_WEIGHTS")
        if at is not None and not fact:
            raise ValueError("FACT_REQUIRED")
        if not query.strip() or limit <= 0:
            return dict(hits=[], degraded=[])
        ceiling = min(2, self.m.ceiling)
        if encoder is None:
            base = self.m.search(query, 20, sparse_only=True)
            reason = "NO_ENCODER"
        else:
            ceiling = min(ceiling, encoder.scope.privacy)
            response = self.m.dense.search(query, encoder, 20)
            base, reason = response["hits"], response["fallback"]
        degraded = [reason] if reason else []
        with self.m.connect() as db:
            db.execute("BEGIN")
            allowed = {r["id"]: r for r in db.execute("""SELECT s.id,s.project,n.version,p.level
                FROM sessions s JOIN nodes n USING(id) JOIN privacy p USING(id)
                WHERE s.project=? AND p.level<=?""", (self.m.project, ceiling))}
            seeds = {h["id"]: h for h in base if h["id"] in allowed
                     and h["version"] == allowed[h["id"]]["version"]}
            scores = {k: dict(h.get("routes", {"sparse": h["score"]})) for k, h in seeds.items()}
            if not reason:
                self._personal(db, encoder, query, allowed, scores, degraded, ceiling)
            self._expand(seeds, allowed, scores)
            feedback = {}
            if anchor is not None:
                if anchor not in allowed:
                    raise PermissionError("ANCHOR_DENIED")
                for key, event in self.m.evidence.effective(anchor).items():
                    if key in scores and event.observed_version == allowed[key]["version"]:
                        scores[key]["feedback"] = event.sign * event.confidence
                        feedback[key] = dict(origin=event.origin, sign=event.sign, confidence=event.confidence)
            facts = {}
            if fact is not None:
                for item in self.m.facts.resolve(fact, at=at, ceiling=ceiling):
                    ref = item["evidence"]
                    if ref.session_id in allowed and ref.source_version == allowed[ref.session_id]["version"]:
                        facts.setdefault(ref.session_id, []).append(item)
                scores = {k: dict(scores.get(k, {}), time=items[0]["freshness"] *
                          (1. if items[0]["confirmed"] else .5)) for k, items in facts.items()}
            hits = []
            codes = {s.casefold() for s in CODE.findall(query)}
            for key, routes in scores.items():
                row = self.m._get(db, key, own=True)
                seed = seeds.get(key, {})
                text = seed.get("summary", row["summary"])
                if key in facts:
                    text = " / ".join(x["value"] for x in facts[key])
                clean = disclose(text, level=allowed[key]["level"], ceiling=ceiling, query=query)
                if not clean:
                    continue
                refs = seed.get("sources") or ([seed["evidence"]] if "evidence" in seed else [])
                if key in facts:
                    refs = [x["evidence"] for x in facts[key]]
                if not refs:
                    refs = [reference(allowed[key], i, a, b)
                            for i, field in enumerate(("prompt", "answer"))
                            for a, b in ranges(row[field]) if a < 400]
                if codes.intersection(x.casefold() for x in CODE.findall(clean)):
                    routes["exact"] = 1.
                hits.append(dict(id=key, project=self.m.project, version=row["version"], summary=clean,
                                 conflict=bool(key in facts and facts[key][0]["conflict"]),
                                 feedback=feedback.get(key),
                                 snapshot_id=seed.get("snapshot_id") or (
                                     self._profile[0].snapshot_id if "personal" in routes or "tree" in routes else None),
                                 sources=[r if isinstance(r, dict) else r.model_dump() for r in refs],
                                 routes=routes))
        return dict(hits=rank(hits, weights, min(limit, 20), cutoff), degraded=degraded)
