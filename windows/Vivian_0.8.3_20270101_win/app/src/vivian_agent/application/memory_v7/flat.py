"""Exact CPU retrieval. Keep one authorized view per workbench registry, never raw text."""
from dataclasses import dataclass
from itertools import groupby
from threading import Lock
import sqlite3

import numpy as np

from .segments import acknowledgement
from .projection import unit
from .postings import Postings


def install(db: sqlite3.Connection) -> None:
    # The marker is transactional across connections/processes. Append in source order
    # when possible. A late backfill, edit, downgrade or deletion forces a new view.
    db.executescript("""
        CREATE TABLE IF NOT EXISTS v8_flat_state (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1), token BLOB, tail INTEGER, serial INTEGER);
        INSERT OR IGNORE INTO v8_flat_state VALUES(1,randomblob(16),
            coalesce((SELECT max(rowid) FROM sessions),0),0);
        CREATE TRIGGER IF NOT EXISTS flat_append AFTER INSERT ON v8_embedding BEGIN
            UPDATE v8_flat_state SET serial=serial+1,
              token=CASE WHEN (SELECT rowid FROM sessions WHERE id=new.source)
                  < tail + (new.message=-1) THEN randomblob(16) ELSE token END,
              tail=max(tail,(SELECT rowid FROM sessions WHERE id=new.source));
        END;""")
    for table, operations in (("privacy", ("UPDATE", "DELETE", "INSERT")),
                              ("nodes", ("UPDATE OF version,weight", "DELETE")),
                              ("projections", ("UPDATE", "DELETE", "INSERT")),
                              ("sessions", ("UPDATE OF project,prompt,answer", "DELETE")),
                              ("v8_embedding", ("UPDATE", "DELETE"))):
        for op in operations:
            name = f"flat_{table}_{op.split()[0]}"
            guard = ("WHEN (SELECT rowid FROM sessions WHERE id=new.id) <= (SELECT tail FROM v8_flat_state)"
                     if op == "INSERT" else "")
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS {name} AFTER {op} ON {table} {guard}
                BEGIN UPDATE v8_flat_state SET token=randomblob(16); END""")


@dataclass(frozen=True)
class Block:
    ids: list[str]
    offsets: np.ndarray
    matrix: np.ndarray
    branches: np.ndarray


def _block(rows, dimension, roots):
    ids, offsets, chunks, centers = [], [], [], []
    for key, parts in groupby(rows, lambda r: r[0]):
        records = list(parts)
        if records[0][1] != -1 or len(records) < 2:
            continue
        ids.append(key)
        offsets.append(len(chunks))
        topics = []
        for _, msg, value, part in records:
            if len(value) != dimension * 4:
                raise ValueError("INVALID_INDEX")
            chunks.append(value)
            if msg >= 0 and part and not acknowledgement(part):
                topics.append(np.frombuffer(value, dtype="<f4"))
        centers.append(unit(np.sum(topics, axis=0)) if topics else np.zeros(dimension, dtype=np.float32))
    if not ids:
        return None
    matrix = np.frombuffer(b"".join(chunks), dtype="<f4").reshape((-1, dimension))
    if not np.isfinite(matrix).all():
        raise ValueError("INVALID_INDEX")
    # Greedy creation order, independent of UUIDs, future rows and feedback. A new
    # representative never retroactively changes an older record's home branch.
    topics = np.stack(centers)
    membership = np.zeros(len(ids), dtype=np.uint16)
    nearest = np.full(len(ids), -1.)
    def attach(index, start, center):
        sim = np.einsum("ij,j->i", topics[start:], center)
        np.maximum(nearest[start:], sim, out=nearest[start:])
        membership[start:] |= ((sim >= .45).astype(np.uint16) << index)

    for i, center in enumerate(roots.values()):
        attach(i, 0, center)
    active = np.any(topics != 0, axis=1)
    while len(roots) < 12:
        unseen = np.flatnonzero(active & (nearest < .68))
        if not len(unseen):
            break
        i = unseen[0]
        attach(len(roots), i, centers[i])
        roots[ids[i]] = centers[i]
    return Block(ids, np.array(offsets), matrix, membership)


def _top(scores, limit):
    if len(scores) <= limit:
        return np.arange(len(scores))
    cut = np.partition(scores, -limit)[-limit]
    better = np.flatnonzero(scores > cut)
    return np.concatenate((better, np.flatnonzero(scores == cut)[:limit-len(better)]))


@dataclass(frozen=True)
class View:
    blocks: tuple[Block, ...]
    roots: dict[str, np.ndarray]
    turns: int

    def shortlist(self, point: np.ndarray) -> list[str]:
        """Independent quotas. Never use a branch as an access-control check."""
        active = sum(1 << i for i, v in enumerate(self.roots.values()) if v @ point >= .45)
        pools = [[], [], []]
        for b in self.blocks:
            sims = np.einsum("ij,j->i", b.matrix, point)
            whole = sims[b.offsets]
            sims[b.offsets] = -np.inf
            best = np.maximum.reduceat(sims, b.offsets)
            local = np.where(b.branches & active, .7 * best + .3 * whole, -np.inf)
            for pool, scores, k in zip(pools, (best, whole, local), (48, 32, 16)):
                pool.extend((b.ids[i], float(scores[i])) for i in _top(scores, k) if scores[i] >= .4)
        selected = {}
        for pool, k in zip(pools, (48, 32, 16)):
            for key, _ in sorted(pool, key=lambda item: -item[1])[:k]:
                selected[key] = None
        return list(selected)


class FlatIndex:
    def __init__(self) -> None:
        self.lock = Lock()
        self.words = Postings()
        self.key = None
        self.view = View((), {}, 0)
        self.tail = self.serial = 0

    def read(self, db: sqlite3.Connection, memory) -> View:
        with self.lock:
            token, tail, serial = db.execute("SELECT token,tail,serial FROM v8_flat_state").fetchone()
            key = (memory.path, memory.project, memory.ceiling, memory.model.version, token)
            reuse = self.key == key and self.serial <= serial and self.tail <= tail
            if reuse and self.serial == serial:
                return self.view
            reuse = reuse and tail > self.tail
            start = self.tail if reuse else 0
            blocks = list(self.view.blocks) if reuse else []
            roots = dict(self.view.roots) if reuse else {}
            rows = db.execute("""SELECT s.id,e.message,e.value,CASE e.message
                    WHEN 0 THEN substr(s.prompt,e.start+1,e.stop-e.start)
                    WHEN 1 THEN substr(s.answer,e.start+1,e.stop-e.start) END
                FROM sessions s INDEXED BY by_project CROSS JOIN privacy p ON p.id=s.id
                CROSS JOIN nodes n ON n.id=s.id CROSS JOIN v8_embedding e
                    ON e.project=s.project AND e.source=s.id AND e.revision=n.version
                WHERE s.project=? AND s.rowid>? AND p.level<=? AND e.encoder=?
                ORDER BY s.rowid,e.message,e.start""",
                (memory.project, start, min(memory.ceiling, 2), memory.model.version))
            batch = []
            for row in rows:
                if row[1] == -1 and len(batch) >= 4096:
                    block = _block(batch, memory.model.dimension, roots)
                    if block:
                        blocks.append(block)
                    batch.clear()
                batch.append(row)
            if batch:
                block = _block(batch, memory.model.dimension, roots)
                if block:
                    blocks.append(block)
            # Amortize repeated single-turn appends without copying the full history.
            while len(blocks) >= 2 and len(blocks[-2].matrix) + len(blocks[-1].matrix) <= 4096:
                right, left = blocks.pop(), blocks.pop()
                blocks.append(Block(left.ids + right.ids,
                    np.concatenate((left.offsets, len(left.matrix) + right.offsets)),
                    np.concatenate((left.matrix, right.matrix)),
                    np.concatenate((left.branches, right.branches))))
            self.view = View(tuple(blocks), roots, sum(len(b.ids) for b in blocks))
            self.key, self.tail, self.serial = key, tail, serial
            return self.view
