"""Deterministic offline feature hashing. No pretrained encoder or model downloads."""
import hashlib
from datetime import date
import json
from collections import defaultdict
from functools import lru_cache

import numpy as np

INPUT = 384
DIM = 128


def normalize(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-10)


@lru_cache(maxsize=1)
def initial_map():
    return np.random.default_rng(42).standard_normal((DIM, INPUT)) / np.sqrt(DIM)


def encode(terms):
    point = np.zeros(INPUT)
    for term, value in terms.items():
        bucket = int.from_bytes(hashlib.blake2s(term.encode(), digest_size=4).digest(), "little")
        point[bucket % INPUT] += value if bucket & (1 << 31) else -value
    return normalize(point)


def axes(points, k):
    center = points.mean(axis=0)
    _, singular, vt = np.linalg.svd((points - center) / np.sqrt(len(points)), full_matrices=False)
    rank = min(int(np.count_nonzero(singular > 1e-8)), k)
    return center, singular[:rank] ** 2, vt[:rank]


class Forest:
    """Shared-term roots, local principal-axis splits and weighted multiple paths."""
    def __init__(self, terms, points):
        self.points = points
        self.paths = [{} for _ in terms]
        self.leaves = {}
        self.splits = {}
        postings = defaultdict(list)
        for i, vector in enumerate(terms):
            for term, weight in vector.items():
                if weight > 0:
                    postings[term].append(i)
        groups = defaultdict(list)
        for term, ids in postings.items():
            if len(ids) > 1:
                groups[tuple(ids)].append(term)
        self.roots = {}
        if len(points):
            self._split("$global", np.arange(len(points)))
        for ids, words in groups.items():
            root = min(words)
            self.roots.update(dict.fromkeys(words, root))
            self._split(root, np.array(ids))
            for i in ids:
                self.paths[i][root] = sum(terms[i][t] for t in words) / np.sqrt(len(ids))
        for i, weights in enumerate(self.paths):
            if not weights:
                continue
            total = sum(weights.values())
            self.paths[i] = {k: v / total for k, v in weights.items()}

    def _split(self, name, ids):
        if len(ids) > 32:
            _, _, basis = axes(self.points[ids], 1)
            if len(basis):
                scores = self.points[ids] @ basis[0]
                pivot = float(np.median(scores))
                left = scores < pivot
                if len(ids) // 4 <= left.sum() <= 3 * len(ids) // 4:
                    self.splits[name] = basis[0], pivot
                    self._split(name + "/0", ids[left])
                    self._split(name + "/1", ids[~left])
                    return
        self.leaves[name] = ids

    def nearest(self, point, k, budget=2):
        """Best-first sibling probes. A local plane is a routing heuristic only."""
        import heapq
        queue = [(0., "$global")]
        leaves = []
        visited = 0
        levels = 0
        while queue and (len(leaves) < budget or visited < k):
            penalty, name = heapq.heappop(queue)
            while name in self.splits:
                axis, pivot = self.splits[name]
                side = float(point @ axis - pivot)
                heapq.heappush(queue, (max(penalty, abs(side)), name + ("/1" if side < 0 else "/0")))
                name += "/0" if side < 0 else "/1"
            leaf = self.leaves[name]
            levels = max(levels, name.count("/") + 1)
            visited += len(leaf)
            leaves.append(leaf)
        ids = np.sort(np.concatenate(leaves))
        sims = self.points[ids] @ point
        return ids[np.argsort(-sims, kind="stable")[:k]], visited, levels

    def route(self, query, point):
        scores = defaultdict(float)
        for term, weight in query.items():
            root = self.roots.get(term)
            if root is None:
                continue
            name = root
            while name in self.splits:
                axis, pivot = self.splits[name]
                name += "/0" if point @ axis < pivot else "/1"
            for i in self.leaves[name]:
                scores[i] += weight * self.paths[i][root]
        return scores


class Progressive:
    """Signed local edges plus a replayable cosine-margin projection update."""
    def __init__(self, rate=.08):
        self.rate = rate

    def fit(self, x, lookup, votes):
        links = defaultdict(dict)
        for a, b, score in votes:
            if a in lookup and b in lookup:
                old = links[lookup[a]].get(lookup[b], 0.)
                if abs(score) >= abs(old):
                    links[lookup[a]][lookup[b]] = score
        w = initial_map().copy()
        count = 0
        for a, group in links.items():
            pos = [i for i in group if group[i] > 0]
            neg = [i for i in group if group[i] < 0]
            for p in pos[:8]:
                for n in neg[:8]:
                    batch = x[[a,p,n]]
                    raw = batch @ w.T
                    q, y, z = unit = normalize(raw)
                    if q @ (y - z) >= .35:
                        continue
                    # Derivative of signed cosine similarity through L2 normalization.
                    grad = np.stack([y-z, q, -q])
                    grad -= unit * (unit * grad).sum(1, keepdims=True)
                    grad /= np.maximum(np.linalg.norm(raw, axis=1, keepdims=True), .1)
                    w += self.rate * min(group[p], -group[n]) * (grad.T @ batch)
                    count += 1
        return w, links, count


def passages(body, tokenize):
    """Merge adjacent paragraphs on topic overlap. Bound each evidence excerpt."""
    pending, previous = "", {}
    for paragraph in body.splitlines():
        for start in range(0, len(paragraph), 360):
            chunk = paragraph[start:start+360].strip()
            if not chunk:
                continue
            terms = tokenize(chunk)
            overlap = sum(v * previous.get(k, 0.) for k, v in terms.items())
            if pending and (len(pending) + len(chunk) >= 400 or overlap < .18):
                yield pending, tokenize(pending)
                pending = ""
            pending = (pending + "\n" + chunk).strip()
            previous = terms
    if pending:
        yield pending, tokenize(pending)


class PersonalSpace:
    def __init__(self, rows, votes, tokenize, learner=None):
        self.rows = rows
        self.lookup = {row["id"]: i for i, row in enumerate(rows)}
        self.terms = [json.loads(row["payload"]) for row in rows]
        self.x = np.array([encode(v) for v in self.terms]).reshape(-1, INPUT)
        self.mapping, self.links, self.triplets = (learner or Progressive()).fit(self.x, self.lookup, votes)
        self.z = normalize(self.x @ self.mapping.T)
        base = self.z.copy()
        for i, edges in self.links.items():
            for j, strength in edges.items():
                self.z[j] += .12 * strength * base[i]
                self.z[i] += .12 * strength * base[j]
        self.z = normalize(self.z)
        self.forest = Forest(self.terms, self.z)
        self.history = defaultdict(list)
        self.threads = defaultdict(list)
        self.excerpts = defaultdict(list)
        self.postings = defaultdict(list)
        facts = defaultdict(list)
        for i, row in enumerate(rows):
            if row["body"]:
                for text, vector in passages(row["body"], tokenize):
                    j = len(self.excerpts[i])
                    self.excerpts[i].append(text)
                    for term, value in vector.items():
                        self.postings[term].append((i,j,value))
            parent = self.lookup.get(row["parent"])
            previous = self.lookup.get(row["previous"])
            if previous is not None:
                self.threads[previous].append(i)
                self.threads[i].append(previous)
            if parent is not None:
                self.history[i].append(parent)
                self.history[parent].append(i)
            if row["fact"]:
                facts[row["fact"]].append(i)
        self.hidden, self.disputed = set(), set()
        for group in facts.values():
            if len(group) > 1:
                verified = [i for i in group if rows[i]["confirmed"]]
                if verified:
                    winner = max(verified, key=lambda i: rows[i]["stamp"])
                    self.hidden.update(set(group) - {winner})
                else:
                    self.disputed.update(group)

    def probe(self, query, k, leaves):
        point = normalize(self.mapping @ encode(query))
        approx, visited, levels = self.forest.nearest(point, k, leaves)
        exact = np.argsort(-(self.z @ point), kind="stable")[:k]
        return dict(exact=[self.rows[i]["id"] for i in exact],
                    approx=[self.rows[i]["id"] for i in approx],
                    recall=len(set(exact) & set(approx)) / len(exact),
                    total=len(self.rows), visited=visited, levels=levels)

    def describe(self, key):
        i = self.lookup[key]
        ids = np.argsort(-(self.z @ self.z[i]), kind="stable")[:32]
        center, variance, basis = axes(self.z[ids], 8)
        origin, _, pcs = axes(self.z, 3)
        xyz = (self.z[i] - origin) @ pcs.T
        return dict(point=self.z[i].tolist(), xyz=np.pad(xyz, (0, 3-len(xyz))).tolist(),
                    center=center.tolist(), variance=variance.tolist(), axes=basis.tolist(),
                    encoder="hash384-v1", samples=len(ids), branches=self.forest.paths[i],
                    triplets=self.triplets, passages=max(1,len(self.excerpts[i])))

    def rank(self, query, hits, project, as_of, recipe):
        today = date.fromisoformat(as_of) if as_of else date.today()
        shared = [hit for hit in hits if hit["project"] != project]
        if not self.rows:
            return shared
        base = encode(query)
        point = normalize(self.mapping @ base)
        local, visited, _ = self.forest.nearest(point, 32, recipe.leaves)
        branches = self.forest.route(query, point)
        lexical = {self.lookup[h["id"]]: h["score"] / h["weight"]
                   for h in hits if h["project"] == project}
        fragments = defaultdict(float)
        for term, weight in query.items():
            for i, j, value in self.postings.get(term, ()):
                fragments[i,j] += weight * value
        excerpts = {}
        for (i,j), score in fragments.items():
            if score >= max(.025, lexical.get(i, 0.)):
                lexical[i] = score
                excerpts[i] = self.excerpts[i][j]
        # Hash collisions alone are not sufficient evidence for a match.
        for i in local[:20]:
            if i not in lexical and self.x[i] @ base > .18:
                overlap = sum(v * self.terms[i].get(t, 0.) for t, v in query.items())
                if overlap > .025:
                    lexical[i] = overlap
        history = defaultdict(float)
        previous = defaultdict(float)
        for i, score in lexical.items():
            if score > .15:
                for other in self.history[i]:
                    history[other] = max(history[other], score)
                for other in self.threads[i]:
                    previous[other] = max(previous[other], score)
        feedback = defaultdict(float)
        for i, overlap in lexical.items():
            for j, confidence in self.links.get(i, {}).items():
                feedback[j] += overlap * confidence
        candidates = set(lexical) | set(history) | set(previous) | set(branches)
        candidates.update(i for i in feedback if feedback[i] > 0)
        if not candidates:
            return shared
        if recipe.ellipse:
            _, variance, basis = axes(self.z[local], 8)
        # Inverse of a low-rank covariance with isotropic residual, centered on query.
        residual = .05
        trust = .12 if len(query) < 3 else .22
        ranked = []
        for i in sorted(candidates - self.hidden, reverse=True):
            row = self.rows[i]
            personal = float(self.z[i] @ point)
            age = max(0, (today - date.fromisoformat(row["created"][:10])).days)
            half = {"temporary": 7, "general": 180, "preference": 365}.get(row["kind"])
            freshness = .2 + .8 * 2 ** (-age / half) if half else 1.
            delta = self.z[i] - point
            distance = delta @ delta
            if recipe.ellipse:
                distance -= ((basis @ delta) ** 2) @ (variance / (variance + residual))
            shape = 1 / (1 + max(0., distance) / residual)
            word = lexical.get(i, 0.)
            branch = min(1., branches.get(i, 0.))
            link = history.get(i, 0.)
            score = ((.82-trust)*word + trust*max(0., personal) + .10*branch +
                     .08*shape + .16*link + .09*previous[i] + .5*np.clip(feedback[i], -1., 1.)) * row["weight"]
            score *= freshness
            if score > .025:
                ranked.append(dict(id=row["id"], project=project, version=row["version"],
                                   conflict=i in self.disputed,
                                   summary=excerpts.get(i, row["summary"]), weight=row["weight"], score=float(score),
                                   routes=dict(freshness=freshness, lexical=float(word), personal=personal, visited=visited,
                                               branch=float(branch), history=float(link), ellipse=float(shape),
                                               previous=float(previous[i]), feedback=float(feedback[i]))))
        return sorted(ranked + shared, key=lambda h: -h["score"])
