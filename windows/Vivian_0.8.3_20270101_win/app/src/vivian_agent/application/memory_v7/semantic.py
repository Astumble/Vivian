"""Local-only BGE index for new turns. Original messages remain the evidence."""
from hashlib import sha256
from math import isfinite
from pathlib import Path
import json
import re
from threading import Lock
from time import perf_counter

import numpy as np

from . import MEMORY, Registry
from .journal import JournalMemory
from .privacy import disclose
from .segments import acknowledgement, protected_span, question, ranges, reference
from .projection import unit
from . import facets, flat, personal, task_path
from .rerank import rerank
from .passage import select_statement
from .validity import review
from .intent import checked, subject

_MIN_MATCH = .45


class LocalBGE:
    version = "bge-small-zh-v1.5/75c43b06/cls-v2"
    dimension = 512

    def __init__(self, folder):
        self.folder = Path(folder)
        self.lock = Lock()
        self.model = None

    def _open(self):
        import onnxruntime as ort
        from tokenizers import Tokenizer, Truncation

        for name, digest in [
            ("model.onnx", "69a0b846f4f116b5e6aabf9546ea6754d02264f3211a13a1bd69b31b8040749a"),
            ("tokenizer.json", "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26"),
        ]:
            if sha256((self.folder / name).read_bytes()).hexdigest() != digest:
                raise ValueError("MODEL_MISMATCH")
        tokenizer = Tokenizer.from_file(str(self.folder / "tokenizer.json"))
        tokenizer.truncation = Truncation(max_length=512)
        self.tokenizer = tokenizer.compile()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.model = ort.InferenceSession(str(self.folder / "model.onnx"), options,
                                          providers=["CPUExecutionProvider"])

    def encode(self, texts, *, query=False):
        result = []
        with self.lock:
            if self.model is None:
                self._open()
            for text in texts:
                if query:
                    text = "为这个句子生成表示以用于检索相关文章：" + text
                tokens = self.tokenizer.encode(text)
                feed = {"input_ids": tokens.ids, "attention_mask": tokens.attention_mask,
                        "token_type_ids": tokens.type_ids}
                inputs = {k: np.array([v], dtype=np.int64) for k, v in feed.items()}
                observer = getattr(self, "_on_layers", None)
                output = observer(self, inputs, query) if observer and not result else None
                if output is None:
                    output = self.model.run(["last_hidden_state"], inputs)
                point = output[0][0, 0]
                length = np.linalg.norm(point)
                if point.shape != (self.dimension,) or not np.isfinite(length) or length < 1e-8:
                    raise ValueError("BAD_EMBEDDING")
                result.append((point / length).astype("<f4"))
        return result


def _spans(text, level):
    """Separate terse Chinese topic lists, keeping exact offsets and ordinary sentences."""
    for start, stop in ranges(text):
        part = text[start:stop]
        if level == 1 and re.fullmatch(r"[\u3400-\u9fff]{2,12}(?:[ \t、]+[\u3400-\u9fff]{2,12}){2,7}", part.strip()):
            for match in re.finditer(r"[\u3400-\u9fff]+", part):
                yield start + match.start(), start + match.end()
        else:
            yield start, stop


def _report_personal_update(callback, step, before, after, grad, vectors):
    """Measure the executed update. Only anonymous scalar values leave this module."""
    def loss(weights):
        # Same cosine margin and normalization as projection.gradient.
        anchor, positive, negative = (unit(weights @ v) for v in vectors)
        return max(float(.25 - anchor @ (positive - negative)), 0.)

    try:
        metrics = dict(loss=loss(before), grad=float(np.linalg.norm(grad)),
                       delta=float(np.linalg.norm(after - before)), val=loss(after))
        if all(isfinite(value) for value in metrics.values()):
            callback(steps=step, **metrics)
    except Exception:
        # A failed observer must never force the enclosing search to fall back to sparse.
        pass


class SemanticMemory(JournalMemory):
    _on_personal_update = None
    _personal_update_enabled = None

    def __init__(self, ctx, model, index=None):
        self.flat = index or flat.FlatIndex()
        self.model = model
        self.trace = dict(engine="sparse", fallback=None)
        self.index_error = None
        super().__init__(ctx, ctx.turns)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS v8_embedding(
                project TEXT, source TEXT REFERENCES sessions(id), revision INTEGER, encoder TEXT,
                message INTEGER, start INTEGER, stop INTEGER, value BLOB NOT NULL,
                PRIMARY KEY(project,source,revision,encoder,message,start)) WITHOUT ROWID""")
            flat.install(db)
            facets.install(db)
            task_path.install(db)

    @property
    def engine(self):
        return "local-bge"

    def record(self, key, prompt, answer, *args, **kwargs):
        ok = super().record(key, prompt, answer, *args, **kwargs)
        if ok:
            self.index_turn(key)
        return ok

    def _deliver(self, row):
        delivered = super()._deliver(row)
        if delivered:
            self.index_turn(row["turn_id"])
        return delivered

    def learn(self, key, report):
        super().learn(key, report)
        for target in [key, *(item["id"] for item in report["links"])]:
            self.index_turn(target)

    def undo(self, key):
        with self.connect() as db:
            targets = db.execute("SELECT target FROM presented WHERE session=?", (key,)).fetchall()
        super().undo(key)
        self.index_turn(key)
        for target, in targets:
            self.index_turn(target)

    def vector_info(self, key):
        with self.connect() as db:
            row = db.execute("""SELECT n.version,count(*)-1 fragments FROM v8_embedding e
                JOIN nodes n ON n.id=e.source AND e.revision=n.version
                WHERE e.project=? AND e.source=? AND e.encoder=? GROUP BY n.version""",
                             (self.project, key, self.model.version)).fetchone()
        return dict(row, dimension=self.model.dimension, encoder=self.model.version) if row else None

    def index_turn(self, key):
        self.index_error = None
        try:
            self._index_turn(key)
        except Exception as error:
            # A failed derived index must not lose or duplicate a completed turn.
            self.index_error = type(error).__name__

    def _index_turn(self, key):
        with self.connect() as db:
            task_path.record(db, key, self.project, self.ceiling)
            row = db.execute("""SELECT s.*,n.version,p.level FROM sessions s JOIN nodes n USING(id)
                JOIN privacy p USING(id) WHERE s.project=? AND s.id=? AND p.level<=?""",
                             (self.project, key, min(2, self.ceiling))).fetchone()
        if not row or self.vector_info(key):
            return
        pieces = []
        for msg, field in enumerate(("prompt", "answer")):
            text = row[field]
            for start, stop in _spans(text, row["level"]):
                clean = disclose(text[start:stop], level=row["level"], ceiling=self.ceiling)
                if clean and clean.strip():
                    pieces.append((msg, start, stop, clean))
        if not pieces:
            return
        # Pool all chunks so that the tail of a long turn contributes to its overall vector.
        points = self.model.encode([p[3] for p in pieces])
        whole = np.mean(points, axis=0)
        whole /= max(np.linalg.norm(whole), 1e-8)
        entries = [(-1, 0, 0, whole)] + [(*piece[:3], value) for piece, value in zip(pieces, points, strict=True)]
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT version FROM nodes WHERE id=?", (key,)).fetchone()[0] != row["version"]:
                raise ValueError("STALE_TURN")
            facets.index(db, row, self.ceiling)
            db.executemany("""INSERT OR IGNORE INTO v8_embedding VALUES(?,?,?,?,?,?,?,?)""", [
                (self.project, key, row["version"], self.model.version, msg, start, stop, value.tobytes())
                for msg, start, stop, value in entries])
        observer = getattr(self, "_on_indexed", None)
        if observer:
            observer(whole, points)

    def search(self, query, limit=5, *, as_of=None, sparse_only=False):
        limit = max(0, min(20, limit))
        target = subject(query)
        slots = facets.requested(query)
        self.trace = dict(engine="sparse", fallback=None)
        text = disclose(query, level=1, ceiling=self.ceiling)
        if not limit or not text or not text.strip():
            return []
        resolved = facets.timeline(self, text, as_of)
        if resolved is not None:
            self.trace.update(timeline=True, conflict=any(h["context"] == "conflict" for h in resolved))
            return resolved[:limit]
        phrase = target.value if target else query
        route = "sqlite"
        lexical = None
        if not sparse_only and len(self.projects) == 1:
            try:
                lexical = self.flat.words.search(self, phrase, 20)
                route = "postings"
            except (ValueError, TypeError, ArithmeticError):
                # A bad optional projection must leave the original word route usable.
                pass
        if lexical is None:
            lexical = super().search(phrase, 20, sparse_only=True)
        lexical = facets.supplement(self, target, slots, lexical, query)
        lexical = checked(self, lexical, target, query)
        hits = lexical
        if target and target.code and len(lexical) == 1 and not sparse_only:
            self.trace["exact"] = True
        elif not sparse_only:
            try:
                hits = self._rank(lexical, text, 20)
            except Exception as error:
                self.trace = dict(engine="sparse", fallback=type(error).__name__)
                hits = lexical
        if not self.trace["fallback"]:
            self.trace["lexical"] = route
        if target:
            self.trace["subject"] = "identifier" if target.code else "group"
            hits = facets.current(self, query, target, slots, hits)
        try:
            hits = facets.cover(self.model if self.trace["engine"] == self.engine else None,
                               hits, target, slots, self.trace)
        except Exception as error:
            self.trace["aspect_fallback"] = type(error).__name__
            hits = facets.cover(None, hits, target, slots, self.trace)
        return hits[:limit]

    def _prioritize(self, db, query, note, recent, hits):
        if self.trace.get("validity") or subject(query) or len(facets.requested(query)) >= 2 or self.trace.get("timeline"):
            return hits
        if task_path.returning(query):
            checkpoint = task_path.resume(db, self.project, note, recent["id"], self.ceiling, query)
            if checkpoint:
                self.trace["resumed"] = True
                return [checkpoint]
        # The previous turn remains linked by recall(). Promote it only for continuation.
        if re.search(r"^(?:那[么个]?|它|这个|这件事|接着|继续|刚才|上一[个轮]|上面|再说|然后呢|为什么呢)", query.strip()):
            return super()._prioritize(db, query, note, recent, hits)
        return hits

    def _support(self, db, query, allowed):
        from .context_facts import contextualize
        if self.trace.get("timeline") or self.trace.get("validity"):
            return allowed
        return contextualize(db, allowed, self.project, self.ceiling, query)

    def _personal(self, point, whole, edges):
        observer = getattr(self, "_on_projection", None)
        on_update = self._on_personal_update
        enabled = self._personal_update_enabled
        try:
            report = on_update and (enabled is None or enabled())
        except Exception:
            report = False

        def step(*values):
            _report_personal_update(on_update, *values)

        started = perf_counter()
        scores, updates, stability, q, base, adjusted = personal.project(
            point, whole, edges, step if report else None)
        if observer:
            observer(started, point, whole, q, base, adjusted, scores, updates)
        return scores, updates, stability, q, adjusted

    def _rank(self, lexical, query, limit):
        with self.connect() as db:
            # Map file pages on the initial authorized read only. SQLite still
            # enforces its transaction and version markers. No extra cache files.
            if self.flat.key is None:
                db.execute("PRAGMA mmap_size=1073741824").fetchone()
            db.execute("BEGIN")
            view = self.flat.read(db, self)
            if not view.turns:
                self.trace["fallback"] = "NO_INDEX"
                return lexical[:limit]
            point, = self.model.encode([query], query=True)
            keys = dict.fromkeys(view.shortlist(point))
            keys.update(dict.fromkeys(h["id"] for h in lexical))
            choice = None
            if not subject(query) and len(facets.requested(query)) < 2:
                choice = review(db, self, query, keys)
                if choice and choice.winner:
                    keys[choice.winner] = None
            edges = personal.relevant_edges(db, self.project, list(keys), self.ceiling)
            involved = dict(keys)
            for anchor, links in edges.items():
                involved[anchor] = None
                involved.update(links)
            rows = db.execute("""SELECT s.id,s.project,n.version,p.level,n.weight,e.message,e.start,e.stop,e.value,
                CASE WHEN p.level=2 AND e.message=-1 THEN s.prompt END sensitive_prompt,
                CASE WHEN p.level=2 AND e.message=-1 THEN s.answer END sensitive_answer,
                CASE e.message WHEN 0 THEN substr(s.prompt,e.start+1,e.stop-e.start)
                               WHEN 1 THEN substr(s.answer,e.start+1,e.stop-e.start) END part
                FROM json_each(?) ids CROSS JOIN sessions s ON s.id=ids.value
                JOIN nodes n ON n.id=s.id JOIN privacy p ON p.id=s.id
                CROSS JOIN v8_embedding e ON e.source=s.id AND e.project=s.project AND e.revision=n.version
                WHERE s.project=? AND e.encoder=? AND p.level<=? ORDER BY s.rowid,e.message,e.start""",
                (json.dumps(list(involved)), self.project, self.model.version, min(2, self.ceiling))).fetchall()
        whole, best, replies, sensitive, topics = {}, {}, {}, {}, {}
        chunks = {}
        fragments, multipliers = {}, {}
        for row in rows:
            v = np.frombuffer(row["value"], dtype="<f4")
            if v.shape != point.shape or not np.isfinite(v).all():
                raise ValueError("INVALID_INDEX")
            key = row["id"]
            if row["message"] == -1:
                whole[key] = v
                if row["level"] == 2:
                    sensitive[key] = row["sensitive_prompt"], row["sensitive_answer"]
                continue
            if key in whole:
                fragments.setdefault(key, []).append(v)
                multipliers[key] = row["weight"]
            if key not in keys or key not in whole:
                continue
            # Common boilerplate (e.g. a reply of "OK") should not merge unrelated roots.
            if not acknowledgement(row["part"]):
                topics[key] = topics[key] + v if key in topics else v
            score = float(v @ point)
            chunks.setdefault(key, []).append((score, row))
            if key not in best or best[key][0] < score:
                best[key] = score, row
            # For a terse answer with no independent match, keep the first substantive
            # reply instead of jumping to a weakly related chunk later in the turn.
            if (row["message"] == 1 and (key not in replies or score >= _MIN_MATCH and score > replies[key][0])
                    and not acknowledgement(row["part"]) and not question(row["part"])):
                replies[key] = score, row
        preference, updates, stability, projected, adjusted = self._personal(point, whole, edges)
        try:
            centers = {k: unit(v) for k, v in topics.items() if k in whole}
            branch, forest = self.forest.route_live(centers, point, edges, view.roots)
        except Exception as error:
            # A local routing failure must not suppress ordinary BGE matches.
            branch, forest = {}, {"global": True, "error": type(error).__name__}
        found = {h["id"]: h for h in lexical}
        named = subject(query)
        for key, (score, row) in best.items():
            support = branch.get(key, 0.)
            # Keep all global matches. Neighbouring branches may recover borderline
            # matches only with independent whole-turn corroboration.
            if score < _MIN_MATCH and not (choice and key == choice.winner) and not (score >= .42 and support >= .5
                                           and float(whole[key] @ point) >= .45):
                continue
            # A question or terse topic can rank the turn without being the evidence.
            if key in replies and (row["message"] == 1 or question(row["part"])
                                   or re.fullmatch(r"[\u3400-\u9fff]{2,16}", row["part"].strip())):
                row = replies[key][1]
            start, stop, part = row["start"], row["stop"], row["part"]
            if row["level"] == 2:
                original = sensitive[key][row["message"]]
                start, stop = protected_span(original, start, stop)
                part = original[start:stop]
            summary = disclose(part, level=row["level"], ceiling=self.ceiling)
            if not summary:
                continue
            overall = float(whole[key] @ point)
            ref = reference(row, row["message"], start, stop)
            base = found.get(key, {}).get("score", 0.)
            found[key] = dict(id=key, project=self.project, summary=summary, version=row["version"],
                              evidence=ref.model_dump(mode="json"),
                              score=base + row["weight"] * (.7 * score + .2 * overall + .1 * preference[key] + .035 * support),
                              routes=dict(sparse=base, fragment=score, whole=overall, personal=preference[key],
                                          forest=support))
        if named:
            found = {h["id"]: h for h in checked(self, list(found.values()), named, query)}
        forest["candidates"] = len(found)
        ordered = sorted(found.values(), key=lambda h: -h["score"])
        rank_stats = rerank(ordered, point, projected, whole, fragments, adjusted, edges, multipliers,
                            16 if len(facets.requested(query)) >= 2 else 8)
        self.trace = dict(engine=self.engine, encoder=self.model.version, fallback=None,
                          personal_dimension=personal.WIDTH, updates=updates, forest=forest,
                          rerank=rank_stats, stability=stability, index=dict(turns=view.turns, projected=len(whole)))
        if choice:
            return choice.apply(list(found.values()), chunks, self.ceiling, self.trace)
        selected = sorted(found.values(), key=lambda h: -h["score"])[:limit]
        if not named and len(facets.requested(query)) < 2:
            for hit in selected:
                if "routes" in hit:
                    select_statement(hit, chunks.get(hit["id"]), query, self.ceiling)
        return selected


def semantic_registry(model):
    index = flat.FlatIndex()

    def create(ctx):
        memory = SemanticMemory(ctx, model, index)
        memory.recover()
        return memory
    return Registry().register(MEMORY, create).freeze()
