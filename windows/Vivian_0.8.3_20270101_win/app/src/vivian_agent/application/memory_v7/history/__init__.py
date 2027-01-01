"""Read-only local task and note links. No inferred edges from text similarity."""
from graphlib import CycleError, TopologicalSorter

STATEMENTS = (
    "CREATE INDEX IF NOT EXISTS v15_parent ON sessions(project,parent)",
    "CREATE INDEX IF NOT EXISTS v15_previous ON threads(note,previous)",
)


def replay_order(rows):
    graph = {}
    for key, parent, previous in rows:
        if key in graph:
            raise ValueError("DUPLICATE_NODE")
        graph[key] = tuple(dict.fromkeys(k for k in (parent, previous) if k is not None))
    if any(k not in graph for edges in graph.values() for k in edges):
        raise ValueError("MISSING_NODE")
    try:
        return list(TopologicalSorter(graph).static_order())
    except CycleError:
        raise ValueError("HISTORY_CYCLE") from None


class History:
    def __init__(self, memory):
        self.m = memory

    def order(self):
        with self.m.connect() as db:
            return replay_order(db.execute("""SELECT s.id,s.parent,t.previous
                FROM sessions s LEFT JOIN threads t USING(id)
                WHERE s.project=? ORDER BY s.rowid""", (self.m.project,)))

    def neighbors(self, key):
        with self.m.connect() as db:
            db.execute("BEGIN")
            source = self.m._get(db, key)
            project = source["project"]
            note = db.execute("SELECT note,previous FROM threads WHERE id=?", (key,)).fetchone()
            children = [row[0] for row in db.execute("""SELECT id FROM sessions
                WHERE project=? AND parent=? ORDER BY rowid""", (project, key))]
            following = []
            previous = None
            if note:
                following = [row[0] for row in db.execute("""SELECT s.id FROM sessions s
                    JOIN threads t USING(id) WHERE s.project=? AND t.note=? AND t.previous=?
                    ORDER BY s.rowid""", (project, note["note"], key))]
                if note["previous"] and db.execute("""SELECT 1 FROM sessions JOIN threads USING(id)
                        WHERE id=? AND project=? AND note=?""", (note["previous"], project, note["note"])).fetchone():
                    previous = note["previous"]
            parent = source["parent"]
            if parent and not db.execute("SELECT 1 FROM sessions WHERE id=? AND project=?",
                                         (parent, project)).fetchone():
                parent = None
            return dict(parent=parent, children=children, previous=previous, next=following)

    def expand(self, query, limit=5):
        if type(limit) is not int or not 1 <= limit <= 20:
            raise ValueError("INVALID_LIMIT")
        seeds = [h["id"] for h in self.m.search(query, limit)]
        found = dict.fromkeys(seeds)
        for key in seeds:
            if len(found) >= limit:
                break
            links = self.neighbors(key)
            for other in (links["parent"], *links["children"], links["previous"], *links["next"]):
                if other is not None:
                    found[other] = None
                if len(found) >= limit:
                    break
        return list(found)
