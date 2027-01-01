"""Local triplet adapters. The query and every unrelated record keep the frozen basis."""
from collections import defaultdict
from functools import lru_cache
import json
import sqlite3
from typing import Callable

from contracts.v1 import Feedback
import numpy as np

from .evidence import PRIORITY
from .projection import gradient, unit

WIDTH = 128


@lru_cache(maxsize=4)
def basis(dimension: int) -> np.ndarray:
    initial = np.random.default_rng(17).normal(0., WIDTH ** -.5, (WIDTH, dimension))
    initial.flags.writeable = False
    return initial


def relevant_edges(db: sqlite3.Connection, project: str, ids: list[str], ceiling: int) -> dict:
    """Load triplets touching a shortlisted node. Respect order, retractions and versions."""
    if not ids:
        return {}
    rows = db.execute("""WITH active AS (
            SELECT e.seq,e.body,e.anchor,json_extract(e.body,'$.target') AS target
            FROM v13_events e WHERE e.project=? AND e.target_project=e.project
            AND e.retracts IS NULL AND NOT EXISTS (SELECT 1 FROM v13_events r
                WHERE r.project=e.project AND r.retracts=e.event)
        ), wanted AS (SELECT value AS id FROM json_each(?)),
        parents AS (SELECT anchor FROM active WHERE anchor IN wanted OR target IN wanted
                    GROUP BY anchor ORDER BY max(seq) DESC LIMIT 32)
        SELECT a.*,n.version FROM active a
        JOIN sessions s ON s.id=a.anchor AND s.project=?
        JOIN sessions t ON t.id=a.target AND t.project=s.project
        JOIN nodes n ON n.id=t.id JOIN privacy p ON p.id=s.id JOIN privacy b ON b.id=t.id
        WHERE a.anchor IN parents AND max(p.level,b.level)<=? ORDER BY a.seq""",
        (project, json.dumps(ids), project, min(2, ceiling)))
    chosen = {}
    for row in rows:
        event = Feedback.model_validate_json(row["body"])
        pair = event.anchor, event.target
        if pair not in chosen or PRIORITY[event.origin] >= PRIORITY[chosen[pair][0].origin]:
            chosen[pair] = event, row["version"]
    edges = defaultdict(dict)
    for (anchor, key), (event, revision) in chosen.items():
        if event.observed_version == revision:
            edges[anchor][key] = event.sign * event.confidence
    return dict(edges)


def project(point: np.ndarray, whole: dict, edges: dict, observe: Callable | None) -> tuple:
    initial = basis(len(point))
    query = unit(initial @ point)
    base = {key: unit(initial @ x) for key, x in whole.items()}
    shifts, updates = defaultdict(list), 0
    for anchor, links in edges.items():
        if anchor not in whole:
            continue
        valid = {k: s for k, s in links.items() if k in whole}
        if not valid:
            continue
        weights = initial.copy()
        for pos in [k for k in valid if valid[k] > 0][:8]:
            for neg in [k for k in valid if valid[k] < 0][:8]:
                vectors = whole[anchor], whole[pos], whole[neg]
                grad = gradient(weights, *vectors)
                if grad is None:
                    continue
                before = weights
                weights = before - .15 * min(valid[pos], -valid[neg]) * grad
                updates += 1
                if observe is not None:
                    observe(updates, before, weights, grad, vectors)
        # Independent adapters share no mutable weights. Average overlapping residuals.
        for k in (anchor, *valid):
            residual = unit(weights @ whole[k]) - base[k]
            shifts[k].append(residual + .2 * valid.get(k, 0.) * base[anchor])
    adjusted = dict(base)
    angles = []
    for key, residuals in shifts.items():
        adjusted[key] = unit(base[key] + np.mean(residuals, axis=0))
        distance = np.linalg.norm(adjusted[key] - base[key])
        if distance > 1e-8:
            angles.append(float(np.degrees(2 * np.arcsin(min(1., distance / 2)))))
    stats = dict(affected=len(angles), max_degrees=max(angles, default=0.),
                 mean_degrees=sum(angles) / max(1, len(angles)))
    scores = {k: float(query @ v) for k, v in adjusted.items()}
    return scores, updates, stats, query, base, adjusted
