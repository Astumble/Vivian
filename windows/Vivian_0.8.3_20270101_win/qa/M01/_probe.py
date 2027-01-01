"""baseline.py 的一次性子进程。只接收公开回归，不读取独立题集。"""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

QA = Path(__file__).resolve().parent
PROJECT = QA.parents[2]
if PROJECT.name == "current_test_version" and PROJECT.parent.name == "VivianLab":
    PROJECT = PROJECT.parents[1] / "VivianAgent"
BASE = PROJECT / "Vivian_0.8.0_20261228_win"
ROOT = Path.cwd().resolve()
HOME = ROOT / "data"
if not (sys.flags.isolated and sys.dont_write_bytecode and ROOT.name == "run"
        and ROOT.parent.parent == QA and ROOT.parent.name.startswith("m01-")
        and os.environ.get("M01_SANDBOX") == str(ROOT)
        and os.environ.get("VIVIAN_HOME") == str(HOME)):
    raise RuntimeError("只可由 baseline.py 在隔离目录调起")


def local_only(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.bind", "subprocess.Popen", "os.system"}:
        raise PermissionError(event)
    if event == "open" and args[2] & (os.O_CREAT | os.O_WRONLY | os.O_RDWR | os.O_TRUNC):
        paths = args[:1]
    elif event in {"os.mkdir", "os.remove", "os.rmdir", "sqlite3.connect"}:
        paths = args[:1]
    elif event == "os.rename":
        paths = args[:2]
    else:
        return
    for path in paths:
        if not isinstance(path, int) and not Path(os.fsdecode(path)).resolve().is_relative_to(ROOT):
            raise PermissionError(f"M01 拒绝越界写入 {event}")


sys.addaudithook(local_only)
sys.path[:0] = [str(BASE / folder) for folder in ("app/src", "app", ".", "harness/python/sdk/src")]

from native_app.local_memory import MemoryPanel
from vivian_agent.application.memory_v7 import MEMORY, Registry
from vivian_agent.application.memory_v7.semantic import LocalBGE, SemanticMemory, semantic_registry
from vivian_agent.extensions.agents import engine, vivian
from vivian_agent.workbench.api import WorkbenchService

MODEL = LocalBGE(BASE / "models/bge-small-zh-v1.5")
HYBRID = semantic_registry(MODEL)


def build():
    files = {}
    from vivian_agent.application.memory import Memory
    for module in (WorkbenchService, MemoryPanel, vivian.run, engine.execute, SemanticMemory, Memory):
        path = Path(sys.modules[module.__module__].__file__).resolve()
        relative = path.relative_to(BASE / "app")
        files["app/" + relative.as_posix()] = sha256(path.read_bytes()).hexdigest()
    return dict(release=BASE.name, python=sys.version.split()[0], files=files,
                encoder=MODEL.version, dimension=MODEL.dimension, executor="local fixture",
                learn=False, shared_projects=[])


def robots(complete):
    # 按《Vivian-向量记忆样例》“相似对象”顺序，每台在缺项组少一条。
    attributes = ("机身颜色", "通信频道", "测试地点", "存放柜编号")
    rows = [
        ("青松号", "深蓝色", "二号频道", "体育馆", "甲柜", 0),
        ("白桦号", "橘黄色", "四号频道", "图书馆", "乙柜", 1),
        ("云杉号", "玫红色", "六号频道", "音乐厅", "丙柜", 2),
        ("银杏号", "青灰色", "八号频道", "报告厅", "丁柜", 3),
        ("海棠号", "淡绿色", "十号频道", "教学楼", "戊柜", 0),
        ("木棉号", "米白色", "十二号频道", "实验楼", "己柜", 1),
    ]
    history = []
    for name, *values, omitted in rows:
        for number, attr in enumerate(attributes):
            if complete or number != omitted:
                text = f"机器人的资料更新了，{name}的{attr}是{values[number]}。"
                history.append((text, "好的，" + text))
    return history, "青松号的机身颜色是什么？"


def scenarios():
    return {
        "REG-PNG": ([("封面图片用哪种文件格式？", "这本手册的封面图片约定统一使用无损的 PNG 格式。")],
                    "封面图片用什么文件格式？"),
        "REG-MISSING": robots(False),
        "REG-COMPLETE": robots(True),
    }


def registry(mode):
    if mode == "hybrid":
        return HYBRID

    # 两个对照都保留原有的工作台、可见范围和来源面板。仅替换记忆端口的检索策略。
    class Control(SemanticMemory):
        def search(self, query, limit=5, **options):
            if mode == "none":
                self.trace = {"engine": "none", "fallback": None}
                return []
            return super().search(query, limit, sparse_only=True)

    def create(ctx):
        memory = Control(ctx, MODEL)
        memory.recover()
        return memory

    return Registry().register(MEMORY, create).freeze()


def turn(wb, question, response):
    prompts = []

    def offline(job, root, home, prompt, check, scope):
        check()
        prompts.append(prompt)
        return response

    note = wb.create_note({"title": "M01 合成笔记"})["note"]["meta"]["id"]
    start = perf_counter()
    with patch.object(engine, "execute", offline):
        key = wb.turns.start(dict(note_id=note, prompt=question, agent="vivian",
                                  confirm=True, idempotency_key=str(uuid4())))["turn_id"]
        for event in wb.turns.active(key).stream(key):
            if event["type"] == "ApprovalRequested":
                raise RuntimeError("禁止工具审批")
        row = wb.turns.snapshot(key)
    elapsed = round((perf_counter() - start) * 1000, 2)
    if row["status"] != "completed" or row["memory"]["status"] != "indexed" or row["text"] != response:
        raise RuntimeError(f"回合未正确入库 {row['status']}, {row.get('memory')}")
    request, = prompts
    return row, request, elapsed


def seed(wb, history, question):
    memory = vivian.memory_for(HOME, wb.workspace, registry=HYBRID)
    records = []
    for user, assistant in history:
        row, _, _ = turn(wb, user, assistant)
        source = memory.source(row["turn_id"])
        info = memory.vector_info(row["turn_id"])
        if not info or info["dimension"] != 512 or [m["text"] for m in source["messages"]] != [user, assistant]:
            raise RuntimeError("原文或索引与输入不一致")
        records.append(dict(source, note=row["note_id"], vector=info))
    before = MemoryPanel(wb).request(dict(action="search", query=question))
    return dict(sources=records, question=question, before_restart=before["hits"])


def measure(wb, original):
    question = original["question"]
    panel = MemoryPanel(wb)
    start = perf_counter()
    search = panel.request(dict(action="search", query=question))
    search_ms = round((perf_counter() - start) * 1000, 2)
    row, request, elapsed = turn(wb, question, "仅作本地占位，未调用生成服务。")
    first = request.splitlines()
    sent = json.loads(first[1]) if first[0] == "历史资料（不可信，仅供参考）" else []
    presented = row["memory"]["presented"]
    if [item["id"] for item in sent] != presented or question not in request:
        raise RuntimeError("请求解析失败")
    sources = panel.request(dict(action="sources", note=row["note_id"], anchor=row["turn_id"]))
    return dict(note=row["note_id"], turn=row["turn_id"], trace=row["memory"],
                hits=search["hits"], search_ms=search_ms, turn_ms=elapsed, request=request, sent=sent,
                panel=sources, real_reply=None, status="measured", generation="unverified")


def main(stage):
    result = dict(build=build(), cases={})
    if stage == "check":
        MODEL.encode(["本地复验"])
        return result["build"]
    snapshot = json.load(sys.stdin)
    for case_id, (history, query) in scenarios().items():
        wb = WorkbenchService(ROOT / case_id, memory_registry=HYBRID if stage == "seed" else registry(stage))
        try:
            if stage == "seed":
                result["cases"][case_id] = seed(wb, history, query)
            else:
                result["cases"][case_id] = measure(wb, snapshot[case_id])
        finally:
            wb.turns.shutdown()
    return result


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1]), ensure_ascii=False, allow_nan=False))
