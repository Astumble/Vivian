"""Local recall and explicit comparisons for the authenticated desktop window."""
from vivian_agent.application.memory_v7.privacy import disclose
from vivian_agent.extensions.agents.vivian import memory_for, memory_home


class MemoryPanel:
    def __init__(self, workbench):
        self.wb = workbench

    def request(self, data):
        m = memory_for(memory_home(), self.wb.workspace, registry=self.wb.memory_registry)
        action = data["action"]
        if action == "search":
            query = data.get("query")
            if not isinstance(query, str) or not query.strip() or len(query) > 4000:
                raise ValueError("INVALID_QUERY")
            from vivian_agent.application.memory_v7.integration import retrieve
            hits, _, trace = retrieve(m, query, "")
            return dict(ok=True, hits=hits, trace=trace)

        key = data["anchor"]
        with m.connect() as db:
            db.execute("BEGIN")
            if not db.execute("""SELECT 1 FROM threads t JOIN sessions s USING(id)
                JOIN privacy p USING(id) WHERE t.note=? AND s.id=? AND s.project=? AND p.level<=?""",
                              (data["note"], key, m.project, min(m.ceiling, 2))).fetchone():
                raise PermissionError("TURN_UNAVAILABLE")
            items = []
            for row in db.execute("""SELECT s.id,n.summary,p.level FROM presented r
                JOIN sessions s ON s.id=r.target JOIN nodes n ON n.id=r.target
                JOIN privacy p ON p.id=r.target WHERE r.session=? AND s.project=?
                AND n.version=r.version ORDER BY r.rowid""", (key, m.project)):
                text = disclose(row["summary"], level=row["level"], ceiling=min(2, m.ceiling))
                if text:
                    items.append(dict(id=row["id"], summary=text))
            active = db.execute("""SELECT id FROM comparisons WHERE anchor=? AND project=?
                AND active=1 AND source='user' ORDER BY id DESC LIMIT 1""", (key, m.project)).fetchone()
        event = active[0] if active else None
        if action == "sources":
            return dict(ok=True, items=items, event=event, index=m.vector_info(key))
        if data.get("confirm") is not True:
            raise PermissionError("CONFIRM_REQUIRED")
        if action == "compare":
            pos, neg = data["positive"], data["negative"]
            if pos == neg or not {pos, neg} <= {r["id"] for r in items}:
                raise PermissionError("SOURCE_DENIED")
            return dict(ok=True, event=m.feedback(key, pos, neg, source="user"))
        if action == "retract" and event and type(data.get("event")) is int and data["event"] == event:
            m.retract(event)
            return dict(ok=True)
        raise PermissionError("INVALID_REQUEST")
