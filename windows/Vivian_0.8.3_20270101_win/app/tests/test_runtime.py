"""离线运行时回归。所有回合只操作临时项目。"""
from uuid import uuid4
import threading
import pytest
from vivian_agent.application.events import Buffer
from vivian_agent.bootstrap.turns import TurnService
from vivian_agent.workbench.api import WorkbenchService


@pytest.fixture
def sample(tmp_path):
    """复用新建笔记的真实服务入口。"""
    wb = WorkbenchService(tmp_path)
    note = wb.create_note({"title": "demo"})["note"]["meta"]["id"]
    return wb.turns, dict(note_id=note, confirm=True, agent="fake", prompt="abc", idempotency_key=str(uuid4()))


@pytest.mark.parametrize("action", ["allow", "deny", "cancel"])
def test_runtime_decisions(sample, action):
    """等待审批时取消不再执行工具，批准或拒绝只消费一次。"""
    service, request = sample
    key = service.start(request)["turn_id"]
    assert key == service.start(request)["turn_id"]
    with pytest.raises(ValueError):
        service.start(dict(request, prompt="changed"))
    rt = service.active(key)
    seen = []
    for e in rt.stream(key):
        seen.append(e)
        if e["type"] == "ApprovalRequested":
            with pytest.raises(ValueError):
                rt.approve(key, "wrong", "allow")
            if action == "cancel":
                rt.cancel(key)
            else:
                rt.approve(key, e["data"]["tool_call_id"], action)
                with pytest.raises(ValueError):
                    rt.approve(key, e["data"]["tool_call_id"], action)
    assert [e["seq"] for e in seen] == list(range(1, len(seen)+1))
    assert seen[-1]["type"] == "TurnFinished"
    status = "cancelled" if action == "cancel" else "completed"
    assert service.snapshot(key)["status"] == status
    saved = TurnService(service.wb).start(request)
    assert saved["status"] == status and saved["seq"] == len(seen)
    assert [e["data"]["allowed"] for e in seen if e["type"] == "ToolResult"] == (
        [] if action == "cancel" else [action == "allow"])
    with pytest.raises(ValueError):
        rt.cancel(key)


def test_runtime_errors(sample):
    """异常被转换为一个错误和一个结束事件。"""
    service, request = sample
    def bad(job, req):
        raise OSError()
    service.register("bad", "error", bad)
    key = service.start(dict(request, agent="bad"))["turn_id"]
    assert [e["type"] for e in service.active(key).stream(key)] == ["TurnStarted", "AgentError", "TurnFinished"]
    with pytest.raises(ValueError):
        service.register("bad", "again", bad)
    with pytest.raises(ValueError):
        service.start(dict(request, confirm=False))


def test_cancel_mid_stream(sample):
    """在增量输出时取消，之后没有任何工具调用。"""
    service, req = sample
    key = service.start(req)["turn_id"]
    runtime = service.active(key)
    events = []
    for row in runtime.stream(key):
        events.append(row["type"])
        if row["type"] == "TextDelta":
            runtime.cancel(key)
    assert events == ["TurnStarted", "TextDelta", "TurnFinished"]
    assert service.snapshot(key)["status"] == "cancelled"


def test_shutdown_waiting(sample):
    """关闭时审批等待立即解除，持久化取消状态，不再接单。"""
    service, request = sample
    key = service.start(request)["turn_id"]
    runtime = service.active(key)
    for event in runtime.stream(key):
        if event["type"] == "ApprovalRequested":
            service.shutdown()
    assert service.events.closed
    assert service.snapshot(key)["status"] == "cancelled"
    assert TurnService(service.wb).snapshot(key)["status"] == "cancelled"
    with pytest.raises(ValueError):
        service.start(request)


def test_event_stream():
    """检查重放、过期和等待唤醒。"""
    now = [0]
    buf = Buffer(count=2, seconds=3, clock=lambda: now[0])
    start = buf.cursor
    buf.publish({"index": 1})
    after = buf.cursor
    buf.publish({"index": 2})
    buf.publish({"index": 3})
    assert [x["index"] for x in buf.after(after)] == [2, 3]
    for cursor in (start, "wrong", "epoch:4"):
        with pytest.raises(ValueError):
            buf.after(cursor)
    now[0] = 4
    with pytest.raises(ValueError):
        buf.after(after)
    pos = buf.cursor
    timer = threading.Timer(.05, lambda: buf.publish({"index": 4}))
    timer.start()
    assert buf.after(pos, 1)[0]["index"] == 4
    timer.join()
    small = Buffer(size=1)
    last = small.cursor
    small.publish({"index": 5})
    with pytest.raises(ValueError):
        small.after(last)
