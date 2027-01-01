"""Local attention pooling and a small learned pairwise ranking head."""
from collections import defaultdict
import numpy as np

# Peak, soft evidence pool, whole turn, personal cosine, inverse temperature.
_INITIAL = np.array([.64, .06, .20, .10, 6.])


def _features(q, z, key, whole, parts, adjusted, beta):
    scores = parts[key] @ q
    weights = np.exp(beta * (scores - scores.max()))
    weights /= weights.sum()
    pooled = float(weights @ scores)
    variance = float(weights @ (scores - pooled) ** 2)
    return np.array([scores.max(), pooled, whole[key] @ q, adjusted[key] @ z]), variance


def _adapters(whole, parts, adjusted, edges):
    # Train on the original anchor, never the incoming search or the result order.
    changes = defaultdict(list)
    for anchor, links in edges.items():
        if anchor not in whole:
            continue
        links = {k: s for k, s in links.items() if k in parts}
        params = _INITIAL.copy()
        changed = False
        for pos in [k for k in links if links[k] > 0][:8]:
            for neg in [k for k in links if links[k] < 0][:8]:
                def features(k):
                    return _features(whole[anchor], adjusted[anchor], k, whole, parts,
                                     adjusted, params[-1])
                p, vp = features(pos)
                n, vn = features(neg)
                if params[:-1] @ (p - n) >= .25:
                    continue
                # d(sum softmax(beta*s)*s)/d beta is the weighted variance.
                direction = np.append(p - n, params[1] * (vp - vn))
                params += .10 * min(links[pos], -links[neg]) * direction / max(1., np.linalg.norm(direction))
                params = np.clip(params, _INITIAL - [.1, .05, .1, .08, 2.],
                                 _INITIAL + [.1, .05, .1, .08, 2.])
                changed = True
        if changed:
            for key in links:
                changes[key].append(params)
    return {key: np.mean(values, axis=0) for key, values in changes.items()}


def rerank(hits: list, point: np.ndarray, projected: np.ndarray, whole: dict, fragments: dict,
           adjusted: dict, edges: dict, multipliers: dict, budget: int) -> dict:
    selected = [hit for hit in hits if "routes" in hit][:budget]
    needed = {h["id"] for h in selected}
    for links in edges.values():
        needed.update(links)
    matrices = {k: np.stack(fragments[k]) for k in needed if k in fragments}
    adapters = _adapters(whole, matrices, adjusted, edges)
    trained = 0
    for hit in selected:
        k, routes = hit["id"], hit["routes"]
        if k not in matrices:
            continue
        params = adapters.get(k, _INITIAL)
        f, _ = _features(point, projected, k, whole, matrices, adjusted, params[-1])
        prior, _ = _features(point, projected, k, whole, matrices, adjusted, _INITIAL[-1])
        fit = float(params[:-1] @ f)
        learned = float(fit - _INITIAL[:-1] @ prior)
        routes.update(attention=float(f[1]), learned=learned)
        hit["score"] = routes["sparse"] + multipliers[k] * (fit + .035 * routes["forest"])
        trained += int(k in adapters)
    return dict(compared=len(selected), trained=trained)
