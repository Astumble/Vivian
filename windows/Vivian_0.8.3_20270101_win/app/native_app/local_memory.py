"""Local recall and explicit comparisons for the authenticated desktop window."""
from vivian_agent.application.memory_v7.privacy import disclose
from vivian_agent.extensions.agents.vivian import memory_for, memory_home


class InspectorSelection:
    """Selection-only desktop bridge. It cannot start a search or write memory."""

    def __init__(self, workbench, *, active=True):
        self.wb = workbench
        from native_app.inspector_feed import vector_event
        if active:
            vector_event("bind", workbench)

    def request(self, data):
        from native_app.inspector_feed import vector_event
        from vivian_agent.workbench.contract import valid_note_id
        if not isinstance(data, dict) or data.keys() != {"note"}:
            raise ValueError("INVALID_NOTE")
        note = data["note"]
        if note is not None and (not isinstance(note, str) or not valid_note_id(note)):
            raise ValueError("INVALID_NOTE")
        latest = getattr(self.wb, "_last_recall", None)
        if latest and latest[0] != note:
            self.wb._last_recall = None
        return dict(ok=True, enabled=bool(vector_event("focus", self.wb, note)))


class MemoryPanel:
    def __init__(self, workbench, *, active=True):
        self.wb = workbench
        self.selection = InspectorSelection(workbench, active=active)

    def request(self, data):
        action = data["action"]
        if action == "focus":
            # Compatibility for in-process callers predating the selection bridge.
            return self.selection.request({"note": data.get("note")})
        query = data.get("query")
        if action == "search" and (not isinstance(query, str) or not query.strip() or len(query) > 4000):
            raise ValueError("INVALID_QUERY")
        m = memory_for(memory_home(), self.wb.workspace, registry=self.wb.memory_registry)
        if action == "search":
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
            latest = getattr(self.wb, "_last_recall", None)
            sent = latest[2] if latest and latest[:2] == (data["note"], key) else {}
            for row in db.execute("""SELECT s.id,n.summary,p.level,n.version FROM presented r
                JOIN sessions s ON s.id=r.target JOIN nodes n ON n.id=r.target
                JOIN privacy p ON p.id=r.target WHERE r.session=? AND s.project=?
                AND n.version=r.version ORDER BY r.rowid""", (key, m.project)):
                text = disclose(row["summary"], level=row["level"], ceiling=min(2, m.ceiling))
                if text:
                    item = dict(id=row["id"], summary=text)
                    excerpt = sent.get((row["id"], row["version"]))
                    if excerpt and disclose(excerpt, level=row["level"], ceiling=min(2, m.ceiling)) == excerpt:
                        item["submitted"] = excerpt
                    items.append(item)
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
