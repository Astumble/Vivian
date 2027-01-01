"""Low-rank metric fitted on visible, positively confirmed personal neighbors."""
from dataclasses import dataclass
import numpy as np

from ..evidence import training_data

RIDGE = .05
MAX_RANK = 8


@dataclass(frozen=True)
class LocalMetric:
    axes: np.ndarray
    variance: np.ndarray
    weights: np.ndarray
    residual: float
    fallback: str | None

    def explain(self, delta):
        v = np.asarray(delta, dtype=float)
        if v.shape != (self.axes.shape[1],) or not np.isfinite(v).all():
            raise ValueError("INVALID_DELTA")
        residual = self.residual * float(v @ v)
        terms = self.weights * (self.axes @ v)**2
        return dict(distance2=residual + float(terms.sum()), residual=residual,
                    contributions=terms.tolist(), fallback=self.fallback)


def fit_local(anchor, positives, negatives, *, rank=MAX_RANK):
    """Weighted population covariance. Negative signals only affect margin updates."""
    origin = np.asarray(anchor, dtype=float)
    if origin.ndim != 1 or not origin.size or not np.isfinite(origin).all():
        raise ValueError("INVALID_ANCHOR")
    if type(rank) is not int or not 1 <= rank <= MAX_RANK:
        raise ValueError("INVALID_RANK")
    def samples(items):
        for point, confidence in items:
            v = np.asarray(point, dtype=float)
            if v.shape != origin.shape or not np.isfinite(v).all() or not 0 <= confidence <= 1:
                raise ValueError("INVALID_SAMPLE")
            if confidence and np.linalg.norm(v) > 1e-12:
                yield v, confidence

    pos, neg = list(samples(positives)), list(samples(negatives))
    def fallback(reason):
        return LocalMetric(np.empty((0, origin.size)), np.empty(0), np.empty(0), 1., reason)

    if len(pos) < 3 or np.linalg.norm(origin) <= 1e-12:
        return fallback("INSUFFICIENT_DATA")
    points, confidence = map(np.asarray, zip(*pos))
    centered = points - np.average(points, axis=0, weights=confidence)
    weighted = centered * np.sqrt(confidence[:, None] / confidence.sum())
    values, vectors = np.linalg.eigh(weighted.T @ weighted)
    keep = np.flatnonzero(values > max(1e-10, values[-1]*1e-8))[::-1]
    if len(keep) < 2:
        return fallback("LOW_RANK")
    # A repeated eigenvalue defines a subspace, not an identifiable axis.
    groups = []
    for idx in keep:
        if not groups or not np.isclose(values[idx], values[groups[-1][0]], rtol=1e-7, atol=1e-12):
            groups.append([])
        groups[-1].append(idx)
    selected, tied = [], []
    for group in groups:
        start = len(selected)
        if start + len(group) > rank:
            break
        selected.extend(group)
        if len(group) > 1:
            tied.append(slice(start, len(selected)))
    if not selected:
        return fallback("TIED_RANK_BOUNDARY")
    variance = values[selected]
    axes = vectors[:, selected].T.copy()
    weights = RIDGE / (variance + RIDGE)
    for block in tied:
        weights[block] = weights[block].mean()
    # Projected gradient on a pairwise hinge loss. Keep the covariance axes fixed.
    for p, wp in pos:
        for n, wn in neg:
            a, b = origin - p, origin - n
            grad = (axes @ a)**2 - (axes @ b)**2
            for block in tied:
                grad[block] = grad[block].mean()
            if weights @ grad + RIDGE * (a @ a - b @ b) + .2 > 0:
                weights = np.clip(weights - .1 * wp * wn * grad, 0., 4.)
    return LocalMetric(axes, variance, weights, RIDGE, None)


class Metric:
    def __init__(self, memory):
        self.m = memory

    def fit(self, snapshot, anchor, *, rank=MAX_RANK):
        projection = self.m.projection.train(snapshot)
        docs, events, watermark = training_data(self.m, snapshot)
        vectors = projection["vectors"]
        if watermark != projection["watermark"] or docs.keys() != vectors.keys():
            raise ValueError("STALE_TRAINING_VIEW")
        pos, neg = [], []
        for _, event in events:
            if event.anchor == anchor and event.origin in ("test", "user"):
                (pos if event.sign > 0 else neg).append((vectors[event.target], event.confidence))
        return fit_local(vectors[anchor], pos, neg, rank=rank)
