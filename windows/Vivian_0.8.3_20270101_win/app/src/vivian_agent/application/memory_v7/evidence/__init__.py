"""Append-only feedback for downstream learners. Do not train on mere exposure."""
from uuid import uuid4
from contracts.v1 import Feedback, Retract

STATEMENTS = (
    """CREATE TABLE v13_events(
        seq INTEGER PRIMARY KEY, project TEXT, event TEXT, body TEXT, anchor TEXT,
        target_project TEXT, origin TEXT, policy TEXT, batch TEXT, retracts TEXT,
        created TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(project,event), UNIQUE(project,retracts))""",
    "CREATE INDEX v13_by_anchor ON v13_events(project,anchor,seq)",
    "CREATE INDEX v13_batch ON v13_events(project,batch)",
)
PRIORITY = {"user": 3, "test": 2, "model": 1}


class Ledger:
    def __init__(self, memory):
        self.m = memory

    def add(self, event):
        if not isinstance(event, (Feedback, Retract)) or event.project_id != self.m.project:
            raise PermissionError("PROJECT_DENIED")
        with self.m.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._append(db, event)

    def _append(self, db, event, batch=None):
        project = self.m.project
        body = event.model_dump_json()
        prior = db.execute("SELECT body,target_project FROM v13_events WHERE project=? AND event=?",
                           (project, event.event_id)).fetchone()
        if prior:
            if prior["target_project"] not in self.m.writable:
                raise PermissionError("PROJECT_DENIED")
            if body != prior["body"]:
                raise ValueError("EVENT_CONFLICT")
            return False
        if isinstance(event, Retract):
            row = db.execute("""SELECT * FROM v13_events WHERE project=? AND event=?
                                AND retracts IS NULL""", (project, event.retracts)).fetchone()
            if not row:
                raise KeyError("UNKNOWN_EVENT")
            if row["batch"] != batch:
                raise ValueError("USE_ORIGINAL_UNDO")
            if row["target_project"] not in self.m.writable:
                raise PermissionError("PROJECT_DENIED")
            if db.execute("SELECT 1 FROM v13_events WHERE project=? AND retracts=?",
                          (project, event.retracts)).fetchone():
                raise ValueError("ALREADY_RETRACTED")
            anchor, target, origin = row["anchor"], row["target_project"], row["origin"]
            retracts = event.retracts
        else:
            self.m._get(db, event.anchor, own=True)
            source = self.m._get(db, event.target)
            if source["project"] not in self.m.writable:
                raise PermissionError("PROJECT_DENIED")
            if event.observed_version != source["version"]:
                raise ValueError("STALE_SOURCE")
            if event.origin != "user" and not batch and not db.execute(
                    "SELECT 1 FROM presented WHERE session=? AND target=? AND version=?",
                    (event.anchor, event.target, event.observed_version)).fetchone():
                raise ValueError("MISSING_ATTRIBUTION")
            anchor, target, origin = event.anchor, source["project"], event.origin
            retracts = None
        policy = getattr(getattr(self.m, "scope", None), "policy_version", "local-v1")
        db.execute("""INSERT INTO v13_events(project,event,body,anchor,target_project,origin,policy,batch,retracts)
                      VALUES(?,?,?,?,?,?,?,?,?)""",
                   (project, event.event_id, body, anchor, target, origin, policy, batch, retracts))
        return True

    def _capture(self, db, batch, anchor, target, origin, score, version):
        # The legacy adapter already validated the explicit pair or the reviewed source.
        event = Feedback(version="1", kind="feedback", project_id=self.m.project, event_id=uuid4().hex,
                         anchor=anchor, target=target, origin=origin, sign=1 if score > 0 else -1,
                         confidence=abs(score), observed_version=version)
        self._append(db, event, batch)

    def _undo(self, db, batch):
        ids = db.execute("""SELECT event FROM v13_events
                            WHERE project=? AND batch=? AND retracts IS NULL ORDER BY seq""",
                         (self.m.project, batch)).fetchall()
        for row in ids:
            event = Retract(version="1", kind="retract", project_id=self.m.project,
                            event_id=uuid4().hex, retracts=row[0])
            self._append(db, event, batch)

    def replay(self, anchor, *, exclude=()):
        return {key: e.sign * e.confidence for key, e in self.effective(anchor, exclude=exclude).items()}

    def effective(self, anchor, *, exclude=()):
        """Latest correction at the strongest available tier wins independently per edge."""
        with self.m.connect() as db:
            db.execute("BEGIN")
            self.m._get(db, anchor, own=True)
            active = {}
            for row in db.execute("SELECT * FROM v13_events WHERE project=? AND anchor=? ORDER BY seq",
                                  (self.m.project, anchor)):
                if row["event"] in exclude or row["target_project"] not in self.m.writable:
                    continue
                if row["retracts"]:
                    active.pop(row["retracts"], None)
                else:
                    active[row["event"]] = Feedback.model_validate_json(row["body"])
        chosen = {}
        for event in active.values():
            current = chosen.get(event.target)
            if not current or PRIORITY[event.origin] >= PRIORITY[current.origin]:
                chosen[event.target] = event
        return chosen


def training_data(memory, snapshot):
    """Freeze effective, current-version local edges in their original event order."""
    docs = memory.vectors.read(snapshot)
    with memory.connect() as db:
        db.execute("BEGIN")
        allowed = dict(db.execute("""SELECT s.id,n.version FROM sessions s JOIN nodes n USING(id)
            JOIN privacy p USING(id) WHERE s.project=? AND p.level<=?""",
            (memory.project, min(memory.ceiling, 2))))
        docs = {d.source_id: d for d in docs if d.source_version == allowed.get(d.source_id)}
        rows = db.execute("SELECT * FROM v13_events WHERE project=? ORDER BY seq",
                          (memory.project,)).fetchall()
    removed = {r["retracts"] for r in rows if r["retracts"]}
    effective = {}
    for r in rows:
        if r["retracts"] or r["event"] in removed or r["target_project"] != memory.project:
            continue
        event = Feedback.model_validate_json(r["body"])
        key = event.anchor, event.target
        if (event.anchor not in docs or event.target not in docs or event.anchor == event.target
                or event.observed_version != docs[event.target].source_version):
            continue
        if key not in effective or PRIORITY[event.origin] >= PRIORITY[effective[key][1].origin]:
            effective[key] = (r["seq"], event)
    return docs, sorted(effective.values()), rows[-1]["seq"] if rows else 0
