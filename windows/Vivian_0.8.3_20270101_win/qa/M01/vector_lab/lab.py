"""本轮显式输入的 BGE 向量实验。每个窗口独占一个内存连接。"""
from collections.abc import Callable
from pathlib import Path
import sqlite3
from uuid import uuid4

from contracts.v1 import Scope
from vivian_agent.application.memory_policy import classify
from vivian_agent.application.memory_v7.semantic import LocalBGE
from .monitor import Monitor

WORK = Path(__file__).resolve().parents[3]


def validate(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 400 or classify(value) != 1:
        raise ValueError("仅接收 1 到 400 字的普通合成文本，请去除隐私内容。")
    return value.strip()


class Lab:
    def __init__(self, root: Path | None, emit: Callable, status: Callable = lambda value: None):
        # root 只为兼容原调用签名。避免初始化工作台、任务日志或用户记忆目录。
        project = uuid4().hex
        scope = Scope(version="1", project_id=project, readable=(project,), writable=(project,),
                      privacy=1, policy_version="1", purpose="research")
        self.model = LocalBGE(WORK / "models/bge-small-zh-v1.5")
        self.status, self.emit = status, emit
        self.last, self.undo, self.dirty = None, [], None
        self.comparison_turns = set()
        self.sources = {}
        self.monitor = Monitor(project, self._frame, self._change)
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA temp_store=MEMORY")
            self.db.execute("PRAGMA foreign_keys=ON")
            registry = self.monitor.registry(self.model, self.db)
            self.memory = registry.open(Path(":memory:"), scope)
        except Exception:
            self.db.close()
            raise

    def _frame(self, frame):
        active = {item["anchor"] for item in self.undo}
        for node in frame["nodes"]:
            if node["id"] in self.comparison_turns:
                node["comparison"] = True
                label = "比较回合" if node["id"] in active else "比较已撤销"
                node["title"] = label + " · " + node["title"]
        self.last = frame
        frame["undo"] = len(self.undo)
        self.emit(frame)

    def _change(self, kind):
        self.dirty = kind
        self.status(kind)

    def search(self, query: str, name: str = "检索") -> dict:
        query = validate(query)
        if not self.db.execute("SELECT 1 FROM v8_embedding LIMIT 1").fetchone():
            raise ValueError("请先写入本轮问答，再检索。")
        count = self.monitor.count
        self.dirty = None
        with self.monitor.label(name):
            hits, _ = self.memory.recall(query, "")
        if self.monitor.count == count:
            raise RuntimeError(self.dirty or "没有捕获到向量帧")
        return dict(ok=True, hits=hits, trace=self.memory.trace)

    def _record(self, question, answer="", presented=(), *, note=None):
        key = uuid4().hex
        if not self.memory.record(key, question, answer, note=note or key, presented=presented) or not self.memory.vector_info(key):
            raise RuntimeError("本机 BGE 未能建立索引，请检查模型或输入。")
        return key

    def load_candidates(self, candidates: list[str]) -> list[str]:
        """供单测显式提交本轮候选，保留输入顺序，不生成答复。"""
        if not isinstance(candidates, list) or not candidates:
            raise ValueError("请提供本轮候选。")
        texts = [validate(item) for item in candidates]
        return [self._record(text) for text in texts]

    def add(self, question: str, answer: str) -> None:
        question, answer = validate(question), validate(answer)
        validate(question + "\n" + answer)
        self._record(question, answer)
        self.search(question, "写入并检索")

    def linked(self, data: dict) -> dict:
        """原生联动控件只可访问本窗口实际返回的来源和本轮比较。"""
        action = data["action"]
        if action == "search":
            return self.search(data["query"], "联动检索")
        if action == "turn":
            query, answer = validate(data["question"]), validate(data["answer"])
            validate(query + "\n" + answer)
            self.monitor.enabled = False
            try:
                hits = self.memory.search(query)
            finally:
                self.monitor.enabled = True
            note = uuid4().hex
            anchor = self._record(query, answer, hits, note=note)
            self.sources[(anchor, note)] = [dict(id=h["id"], summary=h["summary"]) for h in hits]
            self.search(query, "联动写入")
            return dict(anchor=anchor, note=note)
        anchor = data["anchor"]
        items = self.sources.get((anchor, data["note"]))
        if items is None:
            raise ValueError("本轮来源不可用。")
        event = next((e["event"] for e in reversed(self.undo) if e["anchor"] == anchor), None)
        if action == "sources":
            return dict(ok=True, items=items, event=event, index=self.memory.vector_info(anchor))
        if data.get("confirm") is not True:
            raise ValueError("请先确认比较或撤销。")
        if action == "compare":
            event = self._feedback(anchor, data["positive"], data["negative"], items, linked=True)
            return dict(ok=True, event=event)
        if action == "retract" and type(data.get("event")) is int and event == data["event"]:
            self._retract(event, linked=True)
            return dict(ok=True)
        raise ValueError("无效的记忆操作。")

    def _feedback(self, anchor, positive, negative, items, *, linked=False):
        if positive == negative or not {positive, negative} <= {h["id"] for h in items}:
            raise ValueError("请选择本次检索中的两个不同来源。")
        event = self.memory.feedback(anchor, positive, negative, source="user")
        self.undo.append(dict(anchor=anchor, event=event))
        self.search(self.last["query"], "联动反馈" if linked else "反馈")
        return event

    def compare(self, positive: str, negative: str) -> None:
        if not self.last or positive == negative or not {positive, negative} <= {h["id"] for h in self.last["hits"]}:
            raise ValueError("请选择本次检索中的两个不同来源。")
        # 比较锚点只编码用户已提交的查询，不附加任何预设答复。
        anchor = self._record(self.last["query"])
        self.comparison_turns.add(anchor)
        self._feedback(anchor, positive, negative, self.last["hits"])

    def _retract(self, event, *, linked=False):
        self.memory.retract(event)
        self.undo = [e for e in self.undo if e["event"] != event]
        self.search(self.last["query"], "联动撤销" if linked else "撤销")

    def retract(self) -> None:
        if not self.undo:
            raise ValueError("当前没有可撤销的比较。")
        self._retract(self.undo[-1]["event"])

    def close(self) -> None:
        self.db.close()
        self.last = None
        self.sources.clear()
        self.undo.clear()
        self.comparison_turns.clear()
        self.monitor.prior.clear()
        self.monitor.axes = None
        self.memory = self.model = None
