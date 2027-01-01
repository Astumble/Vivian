"""Small reproducible CPU MLP. Labels are synthetic choreography, not human preference."""

from pathlib import Path
import threading
from uuid import uuid4
import numpy as np
from .profile import read, save, slug, within

SCENES = ("greet", "think", "work", "success", "failure", "comfort", "idle", "quiet")
ACTIONS = ("welcome", "ponder", "focus", "cheer", "concern", "comfort", "observe", "still")
FEATURES = [*SCENES, "valence", "arousal", "carry", "repeated", "busy", "head", "eyes", "smile"]
# Alternative settings for the same action vocabulary stay together in one split.
SITUATIONS = {
    "train": ("morning", "math", "writing", "build", "timeout", "lonely", "reading", "meeting"),
    "test": ("reunion", "riddle", "organize", "exam", "missing_file", "homesick", "rest", "library"),
}
VALENCE = (0.6, 0, 0.05, 0.85, -0.48, -0.82, 0, 0)
ENERGY = (0.65, 0.4, 0.5, 0.9, 0.38, 0.25, 0.21, 0)
WIDTH = 28
OBJECTIVE = "ce+control-sse"
# Each context changes the mood and activity priors, chance of an interruption
# and emotional carry from the previous event. No context appears in both splits.
CONTEXTS = {
    # (mood shift, energy shift, busy probability, previous mood centre)
    "morning": (0, 0, 0.03, 0),
    "math": (-0.05, 0.1, 0.32, -0.05),
    "writing": (0, 0, 0.65, 0.05),
    "build": (0.04, 0, 0.1, -0.18),
    "timeout": (-0.04, 0.16, 0.32, 0.08),
    "lonely": (0, -0.06, 0.08, -0.24),
    "reading": (0.08, -0.05, 0.18, 0.12),
    "meeting": (0, 0, 0.65, 0),
    "reunion": (0.17, 0.19, 0.08, 0.32),
    "riddle": (0.23, 0.2, 0.17, 0.2),
    "organize": (-0.08, -0.12, 0.52, -0.16),
    "exam": (-0.13, -0.14, 0.05, -0.35),
    "missing_file": (0.1, -0.06, 0.6, -0.07),
    "homesick": (0.13, 0.1, 0.04, -0.38),
    "rest": (-0.07, -0.1, 0.02, -0.08),
    "library": (0.18, -0.05, 0.26, 0.14),
}


def baseline(x):
    scene = int(np.argmax(x[:8]))
    if scene == 7 or x[11] or not (x[13] or x[14]):
        return 7
    if x[8] < -0.55 and scene != 4:
        return 5
    if x[12] and scene not in (4, 5):
        return 2
    return scene


def target(x):
    scene = int(np.argmax(x[:8]))
    if scene == 7 or x[11] or not (x[13] or x[14]):
        return 7
    if x[8] < -0.4 and scene != 4 or scene == 3 and x[10] < -0.55:
        return 5
    if x[12] and scene not in (4, 5):
        return 2
    if scene in (0, 3) and not x[15]:
        return 6
    return scene


def controls(x, label):
    # Intensity, anticipation time, mix of secondary tilt and nod.
    return [
        min(1, 0.21 + 0.55 * x[9] + 0.18 * abs(x[8])),
        0.17 + 0.4 * (1 - x[9]),
        (0.65 if label in (0, 3) else 0.24) * x[13],
    ]


def examples(split):
    rng = np.random.default_rng(240 if split == "train" else 619)
    rows = []
    for i, situation in enumerate(SITUATIONS[split]):
        tone, energy, busy, previous = CONTEXTS[situation]
        for _ in range(128 if split == "train" else 48):
            mood = VALENCE[i] + rng.normal(tone, 0.23)
            if rng.random() < 0.15:
                mood = -0.8
            x = [
                *np.eye(8)[i],
                np.clip(mood, -1, 1),
                np.clip(ENERGY[i] + rng.normal(energy, 0.12), 0, 1),
                np.clip(previous + rng.uniform(-1, 1), -1, 1),
                float(rng.random() < 0.1),
                float(rng.random() < busy),
                *map(float, rng.random(3) > 0.12),
            ]
            rows.append(x)
    x = np.array(rows)
    y = np.array([target(row) for row in x])
    return dict(
        situations=SITUATIONS[split], x=x, y=y, aux=np.array([controls(row, label) for row, label in zip(x, y)])
    )


def _evaluate(weights, x):
    w, b, v, c = weights
    h = np.tanh(x @ w + b)
    z = h @ v + c
    shifted = z[:, :8] - z[:, :8].max(axis=1, keepdims=True)
    p = np.exp(shifted)
    total = p.sum(axis=1, keepdims=True)
    return h, p / total, 1 / (1 + np.exp(-z[:, 8:])), shifted, total


def forward(weights, x):
    return _evaluate(weights, x)[:3]


def update(weights, x, y, aux, rate, observation=None):
    h, p, a, shifted, total = _evaluate(weights, x)
    # Match dz exactly: average over examples, sum the three control errors.
    # Use the same shifted logits as softmax, including when the target underflows.
    ce = np.log(total[:, 0]) - shifted[np.arange(len(x)), y]
    loss = float(np.mean(ce + np.square(a - aux).sum(axis=1)))
    dz = np.hstack((p - np.eye(8)[y], 2 * (a - aux) * a * (1 - a))) / len(x)
    dh = (dz @ weights[2].T) * (1 - h * h)
    gradients = (x.T @ dh, dh.sum(0), h.T @ dz, dz.sum(0))
    if observation is not None:
        from native_app.inspector_feed import snapshot_step, observe_step
        before = snapshot_step(weights)
    for value, grad in zip(weights, gradients):
        value -= rate * grad
    if observation is not None:
        observation.update(observe_step(before, weights, gradients, 2))
    return loss


class Brain:
    def __init__(self, root, *, bundled=False):
        self.root = Path(root)
        self.bundled = bundled
        self.weights = None
        self.info = {}
        self.lock = threading.RLock()
        try:
            folder = self.root
            if bundled and not within(self.root, "active.json").exists():
                folder = Path(__file__).parent / "seed"
            self.activate(read(within(folder, "active.json"))["id"], write=False)
        except ValueError, OSError, KeyError, TypeError:
            pass

    def activate(self, key, write=True):
        with self.lock:
            path = within(self.root, slug(key) + ".json")
            if not path.is_file():
                path = within(Path(__file__).parent / "seed", slug(key) + ".json")
            data = read(path)
            info = data["info"]
            weights = [np.asarray(w, dtype=float) for w in data["weights"]]
            if (
                info["id"] != key
                or info["features"] != FEATURES
                or [w.shape for w in weights] != [(16, WIDTH), (WIDTH,), (WIDTH, 11), (11,)]
                or any(not np.all(np.abs(w) < 100) for w in weights)
            ):
                raise ValueError("权重与当前网络不兼容")
            if write:
                save(within(self.root, "active.json"), {"id": key})
            self.weights, self.info = weights, info
            return info

    def feedback(self, x, action):
        if action not in ACTIONS or len(x) != 16 or not all(-1 <= v <= 1 for v in x):
            raise ValueError("反馈特征无效")
        with self.lock:
            file = within(self.root, "feedback.json")
            rows = read(file) if file.exists() else []
            rows.append([x, ACTIONS.index(action)])
            save(file, rows[-256:])
            return dict(count=min(256, len(rows)))

    def predict(self, x):
        with self.lock:
            if self.weights is None:
                return None
            hidden, p, a = forward(self.weights, np.array([x]))
            observe = getattr(self, "_on_hidden", None)
            if observe is not None:
                observe(x, hidden[0], p[0])
            return dict(scores=p[0].tolist(), controls=a[0].tolist(), id=self.info["id"])

    def history(self):
        records = []
        for folder in [self.root] + ([Path(__file__).parent / "seed"] if self.bundled else []):
            paths = sorted(folder.glob("net-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
            for path in paths[:20]:
                try:
                    records.append(read(within(folder, path.name))["info"])
                except OSError, ValueError, KeyError, TypeError:
                    continue
        return records

    def train(self, seed=31, incremental=False, progress=lambda *args: None, checkpoint=None):
        if type(seed) is not int or not 0 <= seed < 2**31 or type(incremental) is not bool:
            raise ValueError("训练参数无效")
        rng = np.random.default_rng(seed)
        train, test = examples("train"), examples("test")
        x, y, aux = train["x"], train["y"], train["aux"]
        parent = None
        feedback = []
        weights = [
            rng.normal(0, 0.2, (16, WIDTH)),
            np.zeros(WIDTH),
            rng.normal(0, 0.2, (WIDTH, 11)),
            np.zeros(11),
        ]
        if incremental:
            with self.lock:
                if not self.weights:
                    raise ValueError("请先训练基础版本")
                parent = self.info["id"]
                weights = [w.copy() for w in self.weights]
                feedback = read(within(self.root, "feedback.json"))
                extra = feedback * 8
            x = np.vstack((x, [p for p, _ in extra]))
            y = np.r_[y, [label for _, label in extra]]
            aux = np.vstack((aux, [controls(p, label) for p, label in extra]))
        start = [w.copy() for w in weights]
        stamp = dict(seed=seed, parent=parent, feedback=feedback, dataset="situations-v2")
        curve, offset = self.fit(x, y, aux, weights, stamp, rng, progress, checkpoint)
        _, p, a = forward(weights, test["x"])
        score = float(np.mean(p.argmax(axis=1) == test["y"]))
        rules = float(np.mean([baseline(row) for row in test["x"]] == test["y"]))
        key = "net-" + uuid4().hex[:12]
        info = dict(
            id=key,
            parent=parent,
            seed=seed,
            dataset="situations-v2",
            features=FEATURES,
            samples=len(y),
            test=len(p),
            accuracy=score,
            rules=rules,
            default="network" if score > rules else "rules",
            resumed_epoch=offset,
            delta=float(sum(np.linalg.norm(w - s) for w, s in zip(weights, start))),
            curve=curve,
            aux_mae=np.abs(a - test["aux"]).mean(axis=0).tolist(),
            situations=SITUATIONS,
            weights=[dict(shape=list(w.shape), norm=float(np.linalg.norm(w))) for w in weights],
        )
        progress(96)
        save(within(self.root, key + ".json"), dict(info=info, weights=[w.tolist() for w in weights]))
        return self.activate(key)

    def fit(self, x, y, aux, weights, stamp, rng, progress, checkpoint):
        curve, offset = [], 0
        path = within(self.root, "checkpoints/" + slug(checkpoint) + ".json") if checkpoint else None
        if path and path.is_file():
            saved = read(path)
            if saved["stamp"] == stamp:
                curve = saved["curve"]
                offset = curve[-1]["epoch"]
                weights[:] = [np.array(w, dtype=float) for w in saved["weights"]]
                rng.bit_generator.state = saved["rng"]
        for epoch in range(offset, 41):
            losses = []
            batches = np.array_split(rng.permutation(len(x)), 16)
            metrics = {}
            for index, batch in enumerate(batches):
                observe = metrics if epoch % 4 == 0 and index == len(batches)-1 else None
                losses.append(
                    update(weights, x[batch], y[batch], aux[batch], 0.12 if stamp["parent"] else 0.32, observe)
                )
            if epoch % 4 == 0:
                # Preserve legacy checkpoint points as-is. The chart separates objectives.
                curve.append(dict(epoch=epoch + 1, loss=float(np.mean(losses)), objective=OBJECTIVE))
                from native_app.inspector_feed import sample
                # The last batch owns the sampled gradients and the corresponding loss.
                sample("stage", "update", steps=epoch+1, loss=losses[-1], **metrics)
                if path:
                    save(
                        path,
                        dict(
                            stamp=stamp,
                            curve=curve,
                            rng=rng.bit_generator.state,
                            weights=[w.tolist() for w in weights],
                        ),
                    )
                progress(5 + epoch * 2, "epoch " + str(epoch + 1))
        return curve, offset
