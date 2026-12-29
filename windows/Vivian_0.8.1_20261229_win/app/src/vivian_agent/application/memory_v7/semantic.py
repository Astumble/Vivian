"""Local-only BGE index for new turns. Original messages remain the evidence."""
from hashlib import sha256
from pathlib import Path
import re
from threading import Lock

import numpy as np

from . import MEMORY, Registry
from .journal import JournalMemory
from .privacy import disclose
from .segments import acknowledgement, protected_span, question, ranges, reference
from .projection import gradient, unit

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
                output = self.model.run(["last_hidden_state"], {
                    k: np.array([v], dtype=np.int64) for k, v in feed.items()})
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


class SemanticMemory(JournalMemory):
    def __init__(self, ctx, model):
        self.model = model
        self.trace = dict(engine="sparse", fallback=None)
        self.index_error = None
        super().__init__(ctx, ctx.turns)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS v8_embedding(
                project TEXT, source TEXT REFERENCES sessions(id), revision INTEGER, encoder TEXT,
                message INTEGER, start INTEGER, stop INTEGER, value BLOB NOT NULL,
                PRIMARY KEY(project,source,revision,encoder,message,start)) WITHOUT ROWID""")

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
            db.executemany("""INSERT OR IGNORE INTO v8_embedding VALUES(?,?,?,?,?,?,?,?)""", [
                (self.project, key, row["version"], self.model.version, msg, start, stop, value.tobytes())
                for msg, start, stop, value in entries])

    def search(self, query, limit=5, *, as_of=None, sparse_only=False):
        limit = max(0, min(20, limit))
        lexical = super().search(query, 20, sparse_only=True)
        self.trace = dict(engine="sparse", fallback=None)
        text = disclose(query, level=1, ceiling=self.ceiling)
        if sparse_only or not limit or not text or not text.strip():
            return lexical[:limit]
        try:
            return self._rank(lexical, text, limit)
        except Exception as error:
            self.trace["fallback"] = type(error).__name__
            return lexical[:limit]

    def _personal(self, point, whole, best):
        # Replay effective relations against the immutable base vectors. Retraction removes
        # an event from this view, including its effect on the projection and local neighbors.
        with self.connect() as db:
            anchors = db.execute("SELECT DISTINCT anchor FROM v13_events WHERE project=? ORDER BY anchor",
                                 (self.project,)).fetchall()
        weights = np.random.default_rng(17).normal(0., 128 ** -.5, (128, len(point)))
        edges = {}
        updates = 0
        for anchor, in anchors:
            if anchor not in whole:
                continue
            related = self.evidence.effective(anchor)
            links = {k: e.sign * e.confidence for k, e in related.items()
                     if k in best and e.observed_version == best[k][1]["version"]}
            edges[anchor] = links
            for pos in [k for k in links if links[k] > 0][:8]:
                for neg in [k for k in links if links[k] < 0][:8]:
                    grad = gradient(weights, whole[anchor], whole[pos], whole[neg])
                    if grad is not None:
                        weights -= .15 * min(links[pos], -links[neg]) * grad
                        updates += 1
        base = {key: unit(weights @ v) for key, v in whole.items()}
        q = unit(weights @ point)
        adjusted = {k: v.copy() for k, v in base.items()}
        for anchor, links in edges.items():
            for k, score in links.items():
                adjusted[k] += .2 * score * base[anchor]
        return {k: float(q @ unit(v)) for k, v in adjusted.items()}, updates

    def _rank(self, lexical, query, limit):
        with self.connect() as db:
            rows = db.execute("""SELECT s.id,s.project,n.version,p.level,n.weight,e.message,e.start,e.stop,e.value,
                CASE WHEN p.level=2 AND e.message=-1 THEN s.prompt END sensitive_prompt,
                CASE WHEN p.level=2 AND e.message=-1 THEN s.answer END sensitive_answer,
                CASE e.message WHEN 0 THEN substr(s.prompt,e.start+1,e.stop-e.start)
                               WHEN 1 THEN substr(s.answer,e.start+1,e.stop-e.start) END part
                FROM v8_embedding e JOIN sessions s ON s.id=e.source AND e.project=s.project
                JOIN nodes n ON n.id=s.id AND n.version=e.revision JOIN privacy p ON p.id=s.id
                WHERE e.project=? AND e.encoder=? AND p.level<=? ORDER BY e.source,e.message,e.start""",
                              (self.project, self.model.version, min(2, self.ceiling))).fetchall()
        if not rows:
            self.trace["fallback"] = "NO_INDEX"
            return lexical[:limit]
        point, = self.model.encode([query], query=True)
        whole, best, replies, sensitive = {}, {}, {}, {}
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
            score = float(v @ point)
            if key not in best or best[key][0] < score:
                best[key] = score, row
            # For a terse answer with no independent match, keep the first substantive
            # reply instead of jumping to a weakly related chunk later in the turn.
            if (row["message"] == 1 and (key not in replies or score >= _MIN_MATCH and score > replies[key][0])
                    and not acknowledgement(row["part"]) and not question(row["part"])):
                replies[key] = score, row
        personal, updates = self._personal(point, whole, best)
        found = {h["id"]: h for h in lexical}
        for key, (score, row) in best.items():
            if score < _MIN_MATCH:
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
                              score=base + row["weight"] * (.7 * score + .2 * overall + .1 * personal[key]),
                              routes=dict(sparse=base, fragment=score, whole=overall, personal=personal[key]))
        self.trace = dict(engine=self.engine, encoder=self.model.version, fallback=None,
                          personal_dimension=128, updates=updates)
        return sorted(found.values(), key=lambda h: -h["score"])[:limit]


def semantic_registry(model):
    def create(ctx):
        memory = SemanticMemory(ctx, model)
        memory.recover()
        return memory
    return Registry().register(MEMORY, create).freeze()
