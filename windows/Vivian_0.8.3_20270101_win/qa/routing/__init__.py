"""Offline principal-axis routing. All rankings break distance ties by source index."""
from dataclasses import dataclass
from heapq import heappop, heappush
from itertools import count

import numpy as np


def _rank(points, query, ids):
    ids = np.asarray(ids, dtype=int)
    delta = points[ids] - query
    squared = np.einsum("ij,ij->i", delta, delta)
    return ids[np.lexsort((ids, squared))[:5]].tolist()


def exact(points, query):
    return dict(ids=_rank(points, query, np.arange(len(points))), visited=len(points))


def _order(rows):
    centered = rows - rows.mean(axis=0)
    axis = np.linalg.eigh(centered.T @ centered)[1][:, -1]
    if axis[np.argmax(np.abs(axis))] < 0:
        axis = -axis
    return np.argsort(centered @ axis, kind="stable")


@dataclass(slots=True)
class Node:
    ids: np.ndarray
    center: np.ndarray
    radius: float
    children: tuple


class AxisTree:
    def __init__(self, points, growth, leaf_size=16):
        self.points = np.array(points, dtype=float, copy=True)
        if (self.points.ndim != 2 or not self.points.size or not np.isfinite(self.points).all()
                or type(leaf_size) is not int or leaf_size < 1 or growth not in ("top", "bottom", "hybrid")):
            raise ValueError("INVALID_TREE")
        self.points.setflags(write=False)
        self.growth = growth
        self.leaf_size = leaf_size
        self.root = self._build(np.arange(len(points)), 0)

    def _node(self, ids, children=()):
        rows = self.points[ids]
        center = rows.mean(axis=0)
        return Node(ids, center, float(np.linalg.norm(rows-center, axis=1).max()), children)

    def _bottom(self, ids):
        # Form leaves along the principal axis. Refit on centroids at each merge level.
        nodes = [self._node(ids[i:i+self.leaf_size]) for i in range(0, len(ids), self.leaf_size)]
        while len(nodes) > 1:
            order = _order(np.array([node.center for node in nodes]))
            nodes = [nodes[i] for i in order]
            merged = []
            for i in range(0, len(nodes)-1, 2):
                a, b = nodes[i:i+2]
                merged.append(self._node(np.concatenate((a.ids, b.ids)), (a, b)))
            if len(nodes) % 2:
                merged.append(nodes[-1])
            nodes = merged
        return nodes[0]

    def _build(self, ids, depth):
        if len(ids) <= self.leaf_size:
            return self._node(ids)
        ids = ids[_order(self.points[ids])]
        if self.growth == "bottom" or (self.growth == "hybrid" and depth >= 2):
            return self._bottom(ids)
        mid = len(ids)//2
        return self._node(ids, (self._build(ids[:mid], depth+1), self._build(ids[mid:], depth+1)))

    def append(self, point):
        return AxisTree(np.vstack((self.points, point)), self.growth, self.leaf_size)

    def search(self, query, budget, strategy):
        q = np.asarray(query, dtype=float)
        if (type(budget) is not int or budget < 1 or strategy not in ("fixed", "adaptive")
                or q.shape != self.points.shape[1:] or not np.isfinite(q).all()):
            raise ValueError("INVALID_SEARCH")
        queue = [(0., 0., 0, self.root)]
        seen, serial, best = [], count(1), []
        adaptive = strategy == "adaptive" and budget < len(self.points)
        while queue and len(seen) < budget:
            bound, _, _, node = heappop(queue)
            if adaptive and len(best) == 5 and bound**2 > best[-1][0] + 1e-12:
                break
            if not node.children:
                ids = node.ids[:budget-len(seen)]
                seen.extend(ids.tolist())
                if adaptive:
                    delta = self.points[ids] - q
                    distances = np.einsum("ij,ij->i", delta, delta)
                    best = sorted(best + list(zip(distances.tolist(), ids.tolist())))[:5]
            for child in node.children:
                distance = float(np.linalg.norm(child.center - q))
                priority = max(0., distance-child.radius) if strategy == "adaptive" else distance
                heappush(queue, (priority, distance, next(serial), child))
        ids = [i for _, i in best] if adaptive else _rank(self.points, q, seen)
        return dict(ids=ids, visited=len(seen))


def compare_forest(memory, snapshot, anchor, *, budget):
    """Same visible V19 membership and V18 coordinates for every route. Exclude the query itself."""
    space = memory.projection.train(snapshot)
    view = memory.forest.view(snapshot)
    vectors = space["vectors"]
    if view["watermark"] != space["watermark"] or view["members"].keys() != vectors.keys():
        raise ValueError("STALE_TRAINING_VIEW")
    q = np.asarray(vectors[anchor])
    keys = sorted(vectors.keys() - {anchor})
    if not keys:
        return []
    points = np.asarray([vectors[k] for k in keys])
    gold = [keys[i] for i in exact(points, q)["ids"]]
    runs = []
    for growth in ("top", "bottom", "hybrid"):
        tree = AxisTree(points, growth)
        for strategy in ("fixed", "adaptive"):
            result = tree.search(q, budget, strategy)
            ids = [keys[i] for i in result["ids"]]
            runs.append(dict(growth=growth, strategy=strategy, ids=ids, exact=gold,
                             visited=result["visited"], recall5=len(set(ids) & set(gold))/len(gold)))
    return runs
