"""A time-conditioned continuous control regressor. No action IDs or pose lookup."""
from itertools import count
import math
import time

import numpy as np

from .profile import read

CHANNELS = ("AngleX", "AngleY", "AngleZ", "PositionX", "ParamEyeBallX", "ParamEyeBallY",
            "ParamMouthForm", "EyeSmile", "BrowInnerUp", "closure")
LIMITS = (24, 21, 22, 11, .95, .92, 1, 1, 1, .85)
SHAPES = ((12, 32), (32,), (32, 10), (10,))
PHASE = np.linspace(0., 1., 17)
operations = count(1)


def report(phase: str, **values) -> None:
    try:
        from native_app.inspector_feed import sample
        sample("motion", phase, **values)
    except Exception:
        pass  # Monitoring is optional and must not break animation.


def normalized(row: list, width: int = 8) -> list:
    if not isinstance(row, list) or len(row) != width or any(
        type(v) not in (int, float) or not -1 <= v <= 1 for v in row
    ):
        raise ValueError("控制量必须是指定维度的有限归一化数值")
    if width == 8 and any(row[j] < 0 for j in (1, 2, 6)):
        raise ValueError("活跃度、置信度和强调量不能为负")
    return row


def _features(signals, t):
    return np.column_stack((signals, t, np.sin(np.pi*t), np.sin(2*np.pi*t), np.cos(2*np.pi*t)))


def _design(rng, n):
    """Synthetic continuous supervision, independent of the legacy scene classifier."""
    signals = rng.uniform(-1, 1, (n, 8))
    signals[:, [1, 2, 6]] = rng.random((n, 3))
    x = _features(signals, rng.uniform(0, 1, n))
    v, a, c, f, lateral, tilt, emphasis, carry, t, arc, wave, cosine = x.T
    # Soft gaze lead, head lag, changing lean and compression. All targets are continuous.
    gaze = .67*lateral + .21*f + .16*wave
    height = .48*v + .3*f + .22*emphasis*cosine
    y = np.column_stack((
        .62*lateral + .22*tilt + .2*a*wave + .1*carry,
        .5*v + .17*f - (.14 + .48*emphasis)*wave + .1*carry,
        .63*tilt - .23*lateral + .25*a*cosine + .12*carry,
        .46*lateral + .21*tilt - .18*wave,
        gaze, height, .87*v + .12*carry, .7*v + .24*a - .05,
        .22 - .43*v + .15*f + .1*wave, .08 + .16*v + .12*emphasis - .1*cosine,
    ))
    return x, arc[:, None] * np.clip(y * (.68 + .22*c[:, None] + .19*a[:, None]), -.97, .97)


def _forward(weights, x):
    w, b, u, d = weights
    hidden = np.tanh(x @ w + b)
    raw = np.tanh(hidden @ u + d)
    return hidden, raw, x[:, 9:10] * raw


def _loss_grad(weights, x, y):
    h, raw, pred = _forward(weights, x)
    err = pred - y
    dz = (2 / err.size) * err * x[:, 9:10] * (1 - raw**2)
    dh = (dz @ weights[2].T) * (1 - h**2)
    return float(np.mean(err**2)), [x.T @ dh, dh.sum(0), h.T @ dz, dz.sum(0)]


def _norm(arrays):
    return math.sqrt(sum(float((a*a).sum()) for a in arrays))


def fit(seed: int, *, clips=(), progress=None, opid: int = 0) -> dict:
    """Train a new candidate, with optional explicit edited curves. Never activate implicitly."""
    rng = np.random.default_rng(seed)
    x, y = _design(rng, 4096)
    vx, vy = _design(np.random.default_rng([712331, 7]), 768)
    weights = [rng.normal(0, .2, size) if len(size) == 2 else np.zeros(size) for size in SHAPES]
    m, v = ([np.zeros_like(w) for w in weights] for _ in range(2))
    if clips:
        cx = np.vstack([_features(np.tile(row["signal"], (17, 1)), PHASE) for row in clips])
        cy = np.vstack([row["points"] for row in clips])

    def mse(samples, targets):
        return float(np.mean((_forward(weights, samples)[2] - targets)**2))

    info = dict(seed=seed, synthetic=len(x), validation_size=len(vx), authored=len(clips),
                initial_loss=mse(x, y), initial_validation=mse(vx, vy))
    if clips:
        info["initial_authored"] = mse(cx, cy)
    steps = 600
    for k in range(1, steps+1):
        indices = rng.integers(len(x), size=128)
        bx, by = x[indices], y[indices]
        if clips:
            chosen = rng.integers(len(cx), size=64)
            bx, by = np.vstack((bx, cx[chosen])), np.vstack((by, cy[chosen]))
        loss, grads = _loss_grad(weights, bx, by)
        grad = _norm(grads)
        if not math.isfinite(loss + grad):
            raise ValueError("训练出现非有限数值")
        sampled = k == 1 or k % 60 == 0
        before = [w.copy() for w in weights] if sampled and opid else None
        for i, g in enumerate(grads):
            m[i] = .9*m[i] + .1*g
            v[i] = .999*v[i] + .001*g*g
            rate = .012 if k <= 450 else .004
            weights[i] -= rate * (m[i]/(1-.9**k)) / (np.sqrt(v[i]/(1-.999**k)) + 1e-8)
        if sampled:
            if progress:
                progress(round(96*k/steps))
            if before is not None:
                # loss and gradients precede Adam. Measure the actual step, including both biases.
                delta = _norm(w - old for w, old in zip(weights, before))
                report("train", opid=opid, steps=k, loss=loss, grad=grad, progress=k/steps,
                       val=mse(vx, vy), delta=delta, layers=[_norm(grads[:2]), _norm(grads[2:])])
    info.update(loss=mse(x, y), validation=mse(vx, vy), steps=steps, grad=grad)
    if clips:
        info["authored_loss"] = mse(cx, cy)
    return dict(version=1, info=info, weights=[w.tolist() for w in weights])


def load_weights(path) -> dict:
    model = read(path)
    if not isinstance(model, dict) or model.get("version") != 1 or not isinstance(model.get("info"), dict):
        raise ValueError("生成器格式不兼容")
    weights = [np.array(w, dtype=float) for w in model["weights"]]
    if tuple(w.shape for w in weights) != SHAPES or any(not np.all(np.abs(w) < 100) for w in weights):
        raise ValueError("生成器权重不兼容")
    return dict(info=model["info"], weights=weights)


def predict(model: dict, signal: list, *, opid: int = 0, parent: int = 0) -> list:
    x = _features(np.tile(normalized(signal), (len(PHASE), 1)), PHASE)
    start = time.perf_counter()
    h, raw, points = _forward([np.asarray(w) for w in model["weights"]], x)
    ms = (time.perf_counter()-start)*1000
    points[[0, -1]] = 0  # Exact neutral boundaries, including floating point sin(pi).
    if opid:
        for i in (4, 8, 12):
            report("step", opid=opid, inputs=x[i].tolist(), hidden=h[i].tolist(),
                   controls=raw[i].tolist(), ms=ms, progress=float(PHASE[i]),
                   **({"trace": points[:, 0].tolist()} if i == 12 else {}),
                   **({"parent": parent} if parent else {}))
    return points.tolist()


def as_frames(points: list, duration: float, gain: float) -> list:
    """Normalized points to Cubism controls. The player additionally enforces model limits."""
    frames = []
    for i, row in enumerate(points):
        values = {k: value * limit * gain for k, value, limit in zip(CHANNELS, row, LIMITS)}
        values["ParamEyeLOpen"] = values["ParamEyeROpen"] = 1 - max(0., values.pop("closure"))
        frames.append(dict(time=duration*i/(len(points)-1), values=values))
    return frames
