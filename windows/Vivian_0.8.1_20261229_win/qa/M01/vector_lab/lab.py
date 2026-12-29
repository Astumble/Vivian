"""Vivian 本地实验台，独占临时工作区和 BGE 模型，运行真实记忆服务。"""
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
import os

from native_app.local_memory import MemoryPanel
from vivian_agent.application.memory_policy import classify
from vivian_agent.application.memory_v7.semantic import LocalBGE
from vivian_agent.extensions.agents import engine, vivian
from vivian_agent.workbench.api import WorkbenchService
from .monitor import Monitor

WORK = Path(__file__).resolve().parents[3]
SAMPLE_QUERY = "请帮我介绍一下青松号的配置。"
ROBOTS = [
    ("青松号", "深蓝色", "二号频道", "体育馆", "甲柜"),
    ("白桦号", "橘黄色", "四号频道", "图书馆", "乙柜"),
    ("云杉号", "玫红色", "六号频道", "音乐厅", "丙柜"),
    ("银杏号", "青灰色", "八号频道", "报告厅", "丁柜"),
    ("海棠号", "淡绿色", "十号频道", "教学楼", "戊柜"),
    ("木棉号", "米白色", "十二号频道", "实验楼", "己柜"),
]
TOPICS = [
    ("封面图片用哪种文件格式？", "这本手册的封面图片约定统一使用无损的 PNG 格式。"),
    ("工作室例会是哪天？", "例会更正到周五早上。"),
    ("会议纪要怎么写？", "待办事项统一放到开头。"),
    ("北区资料柜标签", "标签用琥珀色。"),
    ("南区资料柜位置", "资料柜在图书室外。"),
    ("展览入口的标志", "入口悬挂纸鹤。"),
    ("我的日历从哪天开始一周？", "周视图从星期三开始。"),
    ("舞台灯的调试模式", "调光先进行单灯测试。"),
    ("自制机器人怎么称呼？", "我们叫它栗子号。"),
    ("温室传感器采样频率", "每半分钟读取一次探头数据。"),
    ("模型车的底盘材料", "试验车采用铝合金底盘。"),
    ("新概念怎么解释？", "先给一个例子。"),
]
OPTIONS = [
    ("周报排版", "按时间顺序列清单", "按项目分栏"),
    ("网页导航", "放在顶部", "放在左侧"),
    ("地图缩放", "滚动鼠标滚轮", "用加减号按键"),
    ("资料备份", "保存为压缩包", "导出为纯文本"),
    ("阅读配色", "使用浅色背景", "使用深色背景"),
    ("角色打招呼", "点头示意", "举手挥动"),
    ("图标样式", "用细线条", "用填充色块"),
    ("会议摘要", "放到归档区", "放到草稿区"),
    ("校园路线", "图解介绍", "文字介绍"),
    ("书架整理", "按时间顺序", "按类别整理"),
]


def examples():
    for row in ROBOTS:
        for attr, value in zip(("机身颜色", "通信频道", "测试地点", "存放柜编号"), row[1:]):
            yield f"{row[0]} · {attr}", f"{row[0]}的{attr}是{value}。"
    yield from TOPICS
    for name, a, b in OPTIONS:
        for option in (a, b):
            yield f"{name} · {option}", f"{name}可以{option}。"


def validate(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 400 or classify(value) != 1:
        raise ValueError("仅接收 1 到 400 字的普通合成文本，请去除隐私内容。")
    return value.strip()


class Lab:
    def __init__(self, root, emit, status=lambda value: None):
        self.home = root / "data"
        if self.home != vivian.memory_home() or self.home.exists() or os.getenv("VIVIAN_LEARN") != "0":
            raise RuntimeError("需要新的隔离数据目录")
        project = root / "project"
        scope = vivian.project_scope(project)
        if len(scope.readable) != 1:
            raise RuntimeError("实验台不接受共享项目")
        self.model = LocalBGE(WORK / "models/bge-small-zh-v1.5")
        self.status, self.emit = status, emit
        self.last, self.undo, self.dirty = None, [], None
        self.monitor = Monitor(scope.project_id, self._frame, self._change)
        self.wb = WorkbenchService(project, memory_registry=self.monitor.registry(self.model))
        self.panel = MemoryPanel(self.wb)

    def _frame(self, frame):
        self.last = frame
        frame["undo"] = len(self.undo)
        self.emit(frame)

    def _change(self, kind):
        self.dirty = kind
        self.status(kind)

    def seed(self):
        memory = vivian.memory_for(self.home, self.wb.workspace, registry=self.wb.memory_registry)
        self.monitor.enabled = False
        records = list(examples())
        try:
            for i, (user, answer) in enumerate(records, 1):
                if i == 1 or i % 4 == 0:
                    self.status(f"正在建立本地索引 · {i} / {len(records)}")
                key = f"S{i:03d}"
                if not memory.record(key, user, answer, note="note-" + key) or memory.index_error:
                    raise RuntimeError("示例索引失败")
        finally:
            self.monitor.enabled = True
        self.search(SAMPLE_QUERY)

    def search(self, query, name="检索"):
        count = self.monitor.count
        self.dirty = None
        with self.monitor.label(name):
            result = self.panel.request(dict(action="search", query=validate(query)))
        if self.monitor.count == count:
            raise RuntimeError(self.dirty or "没有捕获到向量帧")
        return result

    def _turn(self, question, answer):
        # 隔离进程，单线程提交。真实 Vivian 工作台入库，只用给定合成答复替代外部执行器。
        question, answer = validate(question), validate(answer)
        validate(question + "\n" + answer)
        note = self.wb.create_note({"title": "向量观察"})["note"]["meta"]["id"]

        def offline(job, root, home, prompt, check, scope):
            check()
            return answer

        turns = self.wb.turns
        with patch.object(engine, "execute", offline), self.monitor.label("回合检索"):
            key = turns.start(dict(agent="vivian", note_id=note, prompt=question, confirm=True,
                                    idempotency_key=str(uuid4())))["turn_id"]
            for event in turns.active(key).stream(key):
                if event["type"] == "ApprovalRequested":
                    turns.active(key).cancel(key)
                    raise RuntimeError("禁止调用工具")
            state = turns.snapshot(key)
        if state["status"] != "completed" or state["memory"]["status"] != "indexed":
            raise RuntimeError("工作台回合未成功入库")
        return dict(anchor=key, note=note)

    def add(self, question, answer):
        current = self.last["query"]
        self._turn(question, answer)
        self.search(current, "入库")

    def linked(self, data):
        """来自 Vivian 原生记忆组件的请求。回合和事件都由原服务校验。"""
        action = data["action"]
        if action == "search":
            with self.monitor.label("联动检索"):
                return self.panel.request(dict(action="search", query=validate(data["query"])))
        if action == "turn":
            anchor = self._turn(data["question"], data["answer"])
            self.search(data["question"], "联动入库")
            return anchor
        if action not in ("sources", "compare", "retract"):
            raise ValueError("未知记忆操作")
        result = self.panel.request(data)
        if action == "compare":
            self.undo.append(dict(anchor=data["anchor"], note=data["note"], event=result["event"]))
            self.search(self.last["query"], "联动反馈")
        elif action == "retract":
            self.undo = [item for item in self.undo if item["event"] != data["event"]]
            self.search(self.last["query"], "联动撤销")
        return result

    def compare(self, positive, negative):
        query = self.last["query"]
        if positive == negative or not {positive, negative} <= {h["id"] for h in self.last["hits"]}:
            raise ValueError("请选择本次检索中的两个不同来源。")
        anchor = self._turn(query, "本轮用于比较两条历史来源。")
        result = self.panel.request(dict(action="compare", **anchor, positive=positive,
                                         negative=negative, confirm=True))
        self.undo.append(dict(**anchor, event=result["event"]))
        self.search(query, "反馈")

    def retract(self):
        if not self.undo:
            raise ValueError("当前没有可撤销的比较。")
        self.panel.request(dict(action="retract", **self.undo[-1], confirm=True))
        self.undo.pop()
        self.search(self.last["query"], "撤销")

    def close(self):
        self.wb.turns.shutdown()
