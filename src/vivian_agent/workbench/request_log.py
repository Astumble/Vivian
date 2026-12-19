"""Recover the outcome of repeated requests without dispatching another agent turn."""
import hashlib
import json
import threading
import uuid

from vivian_agent.workbench.records import Records


class RequestLog:
    def __init__(self, directory, records=None):
        self.records = records or Records(directory.parent)
        self.directory = directory
        self.lock = threading.Lock()

    def run(self, key, note_id, payload, call):
        if key is None:
            return call()
        try:
            key = str(uuid.UUID(str(key)))
        except ValueError:
            return {"ok": False, "error": "请求标识无效"}
        digest = hashlib.sha256(json.dumps([note_id, payload], sort_keys=True).encode()).hexdigest()
        path = self.directory / (key + ".json")
        with self.lock:
            self.directory.mkdir(parents=True, exist_ok=True)
            if self.records.exists(path):
                row = self.records.read(path)
                if row["digest"] != digest:
                    return {"ok": False, "error": "请求标识已用于其他内容", "request_conflict": True}
                return row.get("result") or {"ok": False, "pending": True,
                                             "error": "回合已提交，请核对执行记录后再决定是否重新发送"}
            self.records.write(path, {"digest": digest})
        result = call()
        self.records.write(path, {"digest": digest, "result": result})
        return result

