"""Two-layer CPU network trained only on fixtures and explicit, local feedback."""

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from hashlib import blake2s
import re
from threading import RLock, Event
from uuid import uuid4
import time

import numpy as np
from native_app.live2d.profile import read, save

EXAMPLES = [
    ("你好。", "你好|早上好|哈喽|在吗|晚上好|嗨|下午好|您好", "早上好呀|你好呀"),
    (
        "好的，我先检查一下。",
        "检查一下|请检查|能帮我看看|帮我检查|请核对|看看这里|核对结果",
        "再检查一次|帮我看看吧",
    ),
    ("好的，已暂停。", "暂停|先暂停|请暂停|等一下|稍等|等等|停一会", "先暂停吧|再等一下"),
    ("不客气。", "谢谢|多谢|辛苦啦|谢谢你|非常感谢|感谢你|辛苦了", "多谢你了|感谢帮忙"),
    ("再见。", "再见|拜拜|回头见|明天见|下次见|晚安|下次再聊", "明天见啦|再见吧"),
    ("好的，继续。", "请继续|往下说|接着说|继续|恢复|接着做|请接着讲", "继续吧|请往下说"),
    ("我在听。", "听我说|我想说|还没说完|先听我说|听听|你在听吗", "听我说完|我还没说完"),
    ("可以再说一遍吗？", "没听清楚|听不清|声音太小|听不到|没听到|听不见", "没听清|有点听不清"),
]


def encode(query):
    v = np.zeros(384, dtype=np.float32)
    for n in (1, 2):
        for i in range(len(query) - n + 1):
            key = blake2s(query[i : i + n].encode(), digest_size=2).digest()
            v[int.from_bytes(key, "big") % len(v)] += 1
    return v / max(np.linalg.norm(v), 1.0)


def baseline(query):
    for label, train, _ in EXAMPLES:
        if any(s in query for s in train.split("|")):
            return label
    return ""


_SUPPORTED = {label: train.split("|") for label, train, _ in EXAMPLES}
_NOT_A_REQUEST = re.compile(
    r"不(?!清)|别|禁止|取消|无需|没(?:让|叫)|"
    r"如何|为什么|什么是|怎样|怎么|解释|这个词|说的是|在哪|按钮|键位|吗$|[0-9]"
)


def _phrase(value):
    return re.sub(r"[\s。！？!?，,]+", "", value).casefold()


def _vote_id(phrase, answer):
    # Store only a lookup key for a previously authorised piece of feedback in
    # the weights. Never copy the original query or chat history into the model.
    return blake2s((phrase + "\0" + answer).encode()).hexdigest()


def _supported(phrase, answer, votes):
    if not phrase or not answer:
        return False
    vote = votes.get(_vote_id(phrase, answer))
    if vote is not None:
        return vote
    examples = _SUPPORTED.get(answer, ())
    if phrase in examples:
        return True
    if len(phrase) > 32 or _NOT_A_REQUEST.search(phrase):
        return False
    # Softmax always returns a winner, even for an unrelated question. Require
    # some supporting language from the proposed intent, not just a high score.
    for example in examples:
        matcher = SequenceMatcher(None, phrase, example, autojunk=False)
        span = matcher.find_longest_match()
        common = phrase[span.a : span.a + span.size]
        if (
            span.size >= 2
            and common not in ("一下", "帮我", "请你", "我要", "可以")
            and matcher.ratio() >= 0.5
        ):
            return True
    return False


class Predictor:
    def __init__(self, root):
        self.root = root
        self.active = self.root / "network.json"
        self.net = None
        self.report = {}
        if self.active.exists():
            self.load()

    def load(self):
        report = read(self.active)
        with np.load(self.root / (report["id"] + ".npz"), allow_pickle=False) as d:
            votes = (
                dict(zip(d["vote_keys"].tolist(), d["vote_values"].tolist()))
                if "vote_keys" in d
                else {}
            )
            self.net = (d["labels"].tolist(), d["w"], d["v"], d["b"], votes)
        # A visible report must always have its corresponding weights ready to rank.
        self.report = report

    def fit(self, feedback=(), *, persist: bool = True):
        pairs = [(q, a, 1.0) for a, train, _ in EXAMPLES for q in train.split("|")]
        test = [(q, a) for a, _, held in EXAMPLES for q in held.split("|")]
        # Most recent explicit correction wins. Move overlapping held-out prompts
        # out of evaluation, never discard the user's feedback in favour of a test.
        selected = {(_phrase(f["query"]), f["answer"]): f for f in feedback}
        votes = {_vote_id(q, a): bool(f["positive"]) for (q, a), f in selected.items()}
        known = {q for q, _ in selected}
        test = [(q, a) for q, a in test if _phrase(q) not in known]
        pairs = [(q, a, w) for q, a, w in pairs if (_phrase(q), a) not in selected]
        pairs += [
            (q, answer, 4.0 if f["positive"] else -3.0) for (q, answer), f in selected.items()
        ]
        labels = list(dict.fromkeys(a for _, a, _ in pairs))
        x = np.stack([encode(q) for q, _, _ in pairs])
        y = np.array([labels.index(a) for _, a, _ in pairs])
        weights = np.array([wt for _, _, wt in pairs], dtype=np.float32)[:, None]
        rng = np.random.default_rng(193)
        w = rng.normal(0, 0.08, (x.shape[1], 32)).astype(np.float32)
        v = rng.normal(0, 0.1, (32, len(labels))).astype(np.float32)
        b = np.zeros(len(labels), np.float32)
        old = w.copy()
        row = np.arange(len(x))
        for step in range(200):
            h = np.tanh(x @ w)
            z = h @ v + b
            prob = np.exp(z - z.max(1, keepdims=True))
            prob /= prob.sum(1, keepdims=True)
            target = prob[row, y, None]
            grad = prob.copy()
            grad[row, y] -= 1
            grad *= np.where(weights > 0, weights, weights * target / (1 - target + 1e-5)) / len(x)
            grad_w = x.T @ ((grad @ v.T) * (1 - h * h))
            if (step+1)%10 == 0:
                from native_app.inspector_feed import snapshot_step, observe_prediction
                before = snapshot_step((w, v, b))
            w -= 1.6 * grad_w
            v -= 1.6 * h.T @ grad
            b -= 0.6 * grad.sum(0)
            if (step+1)%10 == 0:
                observe_prediction(step+1, before, (w, v, b), grad_w, h, grad, target, weights)
        name = uuid4().hex
        if persist:
            self.root.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(
                self.root / (name + ".npz"),
                labels=np.array(labels),
                w=w,
                v=v,
                b=b,
                vote_keys=np.array(list(votes), dtype="U64"),
                vote_values=np.array(list(votes.values()), dtype=bool),
            )
        pred = (
            (np.tanh(np.stack([encode(q) for q, _ in test]) @ w) @ v + b).argmax(1) if test else []
        )
        result = dict(
            id=name,
            changed=int(np.count_nonzero(old != w)),
            training=len(x),
            heldout=len(test),
            baseline=sum(baseline(q) == a for q, a in test) / len(test) if test else None,
            accuracy=sum(labels[i] == a for i, (_, a) in zip(pred, test)) / len(test)
            if test
            else None,
        )
        if persist:
            save(self.active, result)
            self.load()
        else:
            self.net = (list(labels), w, v, b, dict(votes))
            self.report = result
        return result

    def rank(self, query, limit=4):
        query = _phrase(query)
        if not self.net:
            answer = baseline(query)
            return [dict(text=answer, score=0.5)] if _supported(query, answer, {}) else []
        labels, w, v, b, votes = self.net
        encoded = encode(query)
        hidden = np.tanh(encoded @ w)
        z = hidden @ v + b
        p = np.exp(z - z.max())
        p /= p.sum()
        observe = getattr(self, "_on_hidden", None)
        if observe is not None:
            observe(encoded, hidden, p)
        return [
            dict(text=labels[i], score=round(float(p[i]), 5))
            for i in np.argsort(-p)
            if p[i] >= 0.12 and _supported(query, labels[i], votes)
        ][:limit]


@dataclass
class Forecast:
    scope: str
    text: str
    score: float
    expires: float
    stop: Event = field(default_factory=Event)
    state: str = "queued"
    value: object = None
    owner: str | None = None
    finished: Event = field(default_factory=Event)
    claimed: bool = False


class Forecasts:
    """Predictions may produce temporary audio, never playback or a chat message."""

    def __init__(self, capacity=4):
        self.capacity = capacity
        self.items = {}
        self.lock = RLock()

    def __len__(self):
        with self.lock:
            return len(self.items)

    def prune(self):
        for key, row in list(self.items.items()):
            if row.expires < time.monotonic():
                self.items.pop(key).stop.set()

    def add(self, scope, text, score, *, owner=None):
        with self.lock:
            self.prune()
            key = (scope, text)
            if key in self.items and self.items[key].owner != owner:
                self.items.pop(key).stop.set()
            row = self.items.setdefault(
                key, Forecast(scope, text, score, time.monotonic() + 120, owner=owner)
            )
            row.score = max(row.score, score)
            if len(self.items) > self.capacity:
                low = min(self.items, key=lambda k: self.items[k].score)
                self.items.pop(low).stop.set()

    def next(self, *, owner=None):
        with self.lock:
            self.prune()
            waiting = [r for r in self.items.values() if r.state == "queued" and r.owner == owner]
            if waiting:
                row = max(waiting, key=lambda r: r.score)
                row.state = "running"
                return row

    def take(self, scope, confirmed, *, owner=None, stop=None, wait=0, on_wait=None):
        """Adopt only an exact, same-turn prediction. Never wait with the queue locked."""
        key = (scope, confirmed)
        with self.lock:
            self.prune()
            row = self.items.get(key)
            if row is None or row.owner != owner or row.claimed:
                return None
            row.claimed = True
            for other, candidate in list(self.items.items()):
                if candidate is not row and candidate.owner == owner:
                    self.items.pop(other).stop.set()
            waiting = row.state == "running" and wait > 0
            end = min(row.expires, time.monotonic() + wait)
        try:
            if waiting:
                if on_wait:
                    on_wait()
                while not row.stop.is_set() and not (stop and stop()):
                    remaining = end - time.monotonic()
                    if remaining <= 0 or row.finished.wait(min(0.035, remaining)):
                        break
            with self.lock:
                if (
                    self.items.get(key) is row
                    and row.state == "ready"
                    and not row.stop.is_set()
                    and not (stop and stop())
                    and time.monotonic() < row.expires
                ):
                    return row.value
        finally:
            with self.lock:
                if self.items.get(key) is row:
                    self.items.pop(key)
                row.stop.set()

    def invalidate(self, *, owner=None):
        with self.lock:
            for key, row in list(self.items.items()):
                if owner is None or row.owner == owner:
                    self.items.pop(key).stop.set()
