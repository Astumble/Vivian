"""Durable intent in the private memory DB, gated by the host's terminal snapshot."""
import hashlib
import json
import sqlite3

from contracts.v1 import TurnCommitted
from vivian_agent.application.memory import Memory
from vivian_agent.application.memory_policy import classify
from vivian_agent.application.memory_v7 import Context
from vivian_agent.infrastructure.turn_store import TurnStore


def _digest(event, payload, answer):
    data = json.dumps([event.model_dump(mode="json"), payload, answer],
                      sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


class JournalMemory(Memory):
    """One project and one trusted task store per instance. No task execution."""

    def __init__(self, ctx: Context, turns: TurnStore):
        self.scope = ctx.scope
        self.turns = turns
        super().__init__(ctx.database, ctx.scope.project_id, shared=ctx.scope.readable,
                         writable=ctx.scope.writable, ceiling=ctx.scope.privacy)

    def prepare(self, event: TurnCommitted, prompt: str, answer: str, *,
                presented=(), privacy=1) -> bool:
        """Persist before committing the task. An intent alone is never a success."""
        self.scope.require(event, write=True)
        if event.project_id != self.project or event.message_ids != (event.turn_id + "/0", event.turn_id + "/1"):
            raise ValueError("TURN_CONFLICT")
        level = classify(prompt + "\n" + answer, privacy)
        if level == 4:
            with self.connect() as db:
                if db.execute("""SELECT 1 FROM v7_turn_journal
                                 WHERE project=? AND (event_id=? OR turn_id=?)""",
                              (self.project, event.event_id, event.turn_id)).fetchone():
                    raise ValueError("TURN_CONFLICT")
            return False
        payload = dict(prompt=prompt, privacy=level,
                       presented=[dict(id=h["id"], version=h["version"]) for h in presented])
        digest = _digest(event, payload, answer)
        with self.connect() as db:
            result = db.execute("""INSERT INTO v7_turn_journal
                       (project,event_id,turn_id,event,digest,payload,state)
                       VALUES(?,?,?,?,?,?,'pending') ON CONFLICT DO NOTHING""",
                       (event.project_id, event.event_id, event.turn_id, event.model_dump_json(),
                        digest, json.dumps(payload)))
            if not result.rowcount:
                prior = db.execute("""SELECT digest,state FROM v7_turn_journal
                                    WHERE project=? AND event_id=? AND turn_id=?""",
                                   (event.project_id, event.event_id, event.turn_id)).fetchone()
                if not prior or prior["digest"] != digest:
                    raise ValueError("TURN_CONFLICT")
                return prior["state"] != "discarded"
        return True

    def _verify_index(self, event, payload, answer):
        # Sessions are immutable, but summaries, vectors and versions can change.
        with self.connect() as db:
            current = db.execute("""SELECT s.project,s.parent,s.prompt,s.answer,t.note,t.previous,p.level
                FROM sessions s JOIN nodes USING(id) LEFT JOIN threads t USING(id)
                LEFT JOIN privacy p USING(id) WHERE s.id=?""", (event.turn_id,)).fetchone()
            hits = db.execute("SELECT target,version FROM presented WHERE session=? ORDER BY target",
                              (event.turn_id,)).fetchall()
        expected = (self.project, event.parent_id, payload["prompt"], answer,
                    event.note_id, event.previous_id, payload["privacy"])
        if (not current or tuple(current) != expected or [tuple(h) for h in hits] !=
                sorted((h["id"], h["version"]) for h in payload["presented"])):
            raise ValueError("TURN_CONFLICT") from None

    def _deliver(self, row):
        event = TurnCommitted.model_validate_json(row["event"])
        self.scope.require(event, write=True)
        task = self.turns.lookup(event.turn_id)
        if task and task["status"] in ("cancelled", "failed", "interrupted"):
            with self.connect() as db:
                db.execute("""UPDATE v7_turn_journal SET state='discarded', payload=NULL
                              WHERE seq=? AND state='pending'""", (row["seq"],))
            return False
        if not task or task["status"] != "completed":
            return False
        payload = json.loads(row["payload"])
        if (task.get("agent") != "vivian" or task["note_id"] != event.note_id or task["turn_id"] != event.turn_id
                or _digest(event, payload, task["text"]) != row["digest"]):
            raise ValueError("TURN_CONFLICT")
        # A grant can expire between task persistence and indexing. Never replay stale links.
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM sessions WHERE id=?", (event.turn_id,)).fetchone():
                payload["presented"] = [h for h in payload["presented"]
                                        if (target := db.execute("SELECT project FROM sessions WHERE id=?",
                                                                 (h["id"],)).fetchone())
                                        and target[0] in self.projects]
        try:
            if not super().record(event.turn_id, answer=task["text"], parent=event.parent_id,
                                  note=event.note_id, previous=event.previous_id, **payload):
                return False
        except sqlite3.IntegrityError:
            self._verify_index(event, payload, task["text"])
        with self.connect() as db:
            return bool(db.execute("""UPDATE v7_turn_journal SET state='indexed',payload=NULL
                                    WHERE seq=? AND state='pending'""", (row["seq"],)).rowcount)

    def recover(self, turn_id=None) -> int:
        """Report newly acknowledged events, including indices from a previous run."""
        with self.connect() as db:
            rows = db.execute("""SELECT * FROM v7_turn_journal
                              WHERE project=? AND state='pending' AND (? IS NULL OR turn_id=?) ORDER BY seq""",
                              (self.project, turn_id, turn_id)).fetchall()
        return sum(self._deliver(row) for row in rows)

    def events(self) -> list[TurnCommitted]:
        with self.connect() as db:
            return [TurnCommitted.model_validate_json(row[0]) for row in db.execute(
                "SELECT event FROM v7_turn_journal WHERE project=? AND state='indexed' ORDER BY seq",
                (self.project,))]
