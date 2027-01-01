"""Opt-in exact scan for trusted local encoders. Never changes the active engine."""
import math
from contracts.v1 import Recall
from ..privacy import disclose
from ..segments import ranges, reference


class Dense:
    def __init__(self, memory):
        self.m = memory

    def search(self, query, encoder, limit=5):
        scope = encoder.scope
        if scope.project_id != self.m.project or scope.purpose not in ("recall", "learn"):
            raise PermissionError("PROJECT_DENIED")
        ceiling = min(2, scope.privacy, self.m.ceiling)
        limit = max(0, min(20, limit))
        hits = {}
        snapshot = self.m.vectors.active()
        if not query.strip() or not limit:
            return dict(hits=[], fallback=None)
        reason = encoder.fallback_reason or ("NO_INDEX" if not snapshot else None)
        if not reason:
            if (snapshot.encoder_id, snapshot.encoder_revision, snapshot.dimension) != (
                    encoder.encoder_id, encoder.revision, encoder.dimension):
                reason = "INCOMPATIBLE_SPACE"
            else:
                try:
                    hits = self._semantic(query, encoder, snapshot, ceiling)
                except PermissionError:
                    raise
                except (ValueError, RuntimeError, OSError, ImportError, ArithmeticError, TypeError):
                    reason = "ENCODER_FAILED"
        with self.m.connect() as db:
            for hit in self.m.search(query, 20, sparse_only=True):
                if hit["project"] not in scope.readable:
                    continue
                key = hit["id"]
                level = db.execute("SELECT level FROM privacy WHERE id=?", (key,)).fetchone()
                clean = level and disclose(hit["summary"], level=level[0], ceiling=ceiling, query=query)
                if not clean:
                    continue
                if key not in hits:
                    hits[key] = dict(hit, summary=clean, routes={})
                hits[key]["routes"]["sparse"] = hit["score"]
                hits[key]["score"] = max(hits[key]["routes"].values())
        ordered = sorted(hits.values(), key=lambda h: (-h["score"], h["id"]))
        return dict(hits=ordered[:limit], fallback=reason)

    def _semantic(self, query, encoder, snapshot, ceiling):
        point = encoder.query(Recall(version="1", kind="recall", project_id=self.m.project, query=query))
        snapshot.check(point)
        hits = {}
        docs = self.m.vectors.read(snapshot)
        with self.m.connect() as db:
            db.execute("BEGIN")
            for doc in docs:
                row = db.execute("""SELECT s.*,n.version,n.summary,p.level FROM sessions s
                    JOIN nodes n USING(id) JOIN privacy p USING(id)
                    WHERE s.id=? AND s.project=? AND p.level<=? AND n.version=?""",
                    (doc.source_id, self.m.project, ceiling, doc.source_version)).fetchone()
                if not row:
                    continue
                best = 0.25
                for refs, part, cached in self._pieces(row):
                    clean = disclose(part, level=row["level"], ceiling=ceiling)
                    if not clean or not clean.strip():
                        continue
                    piece = doc if cached else encoder.document(refs[-1].evidence_id, row["version"], part)
                    snapshot.check(piece)
                    score = math.sumprod(point.values, piece.values)
                    if score > best:
                        best = score
                        hits[row["id"]] = dict(id=row["id"], project=self.m.project, version=row["version"],
                            routes={"dense": score}, score=score, evidence=refs[-1], sources=refs, summary=clean,
                            snapshot_id=snapshot.snapshot_id)
        return hits

    @staticmethod
    def _pieces(row):
        messages = (row["prompt"], row["answer"])
        if len(row["summary"]) <= 240 and row["summary"] == " ".join(messages) and all(
                len(list(ranges(text))) <= 1 for text in messages):
            refs = [reference(row, i, 0, len(t)) for i, t in enumerate(messages) if t.strip()]
            if refs:
                yield refs, row["summary"], True
            return
        for msg, text in enumerate(messages):
            for start, stop in ranges(text):
                yield [reference(row, msg, start, stop)], text[start:stop], False
