"""契约层离线验证 v1 健康与旧版路由。"""
from types import SimpleNamespace
from uuid import uuid4
from vivian_agent.workbench.api import WorkbenchService

from jsonschema import Draft202012Validator
from vivian_agent.presentation import v1


def test_health_contract():
    """可选宿主离线时工作台仍然可用，正文避免泄露路径。"""
    replies = []
    h = SimpleNamespace(command="GET", path="/api/v1/health", service=SimpleNamespace(
        health=lambda: {"host": {"ok": False}}), _json=lambda msg, status: replies.append((msg, status)))
    assert v1.handle(h)
    reply, status = replies.pop()
    assert status == 200 and reply["data"]["status"] == "degraded"
    schema = {"$ref": "#/components/schemas/healthResponse", "components": v1.SPEC["components"]}
    validator = Draft202012Validator(schema)
    validator.validate(reply)
    del reply["data"]["host_online"]
    assert not validator.is_valid(reply)
    h.path = "/api/health"
    assert not v1.handle(h)
    h.path = "/api/v1/missing"
    assert v1.handle(h) and replies.pop()[1] == 404


def test_task_contract(tmp_path):
    """真实返回值必须符合契约，漏掉字段时应校验失败。"""
    wb = WorkbenchService(tmp_path)
    note = wb.create_note({"title": "qa"})["note"]["meta"]["id"]
    row = wb.turns.start(dict(agent="fake", note_id=note, prompt="q", confirm=True, idempotency_key=str(uuid4())))
    key = row["turn_id"]
    rt = wb.turns.active(key)
    rt.cancel(key)
    events = list(rt.stream(key))
    def schema(name):
        return Draft202012Validator({"$ref": "#/components/schemas/" + name, "components": v1.SPEC["components"]})
    for e in events:
        schema("Event").validate(e)
    for name, data in [("agents", dict(agents=wb.turns.catalog())), ("tools", dict(tools=wb.turns.specs())),
                       ("turn", wb.turns.snapshot(key)), ("startTurn", row)]:
        validator = schema(name + "Response")
        reply = dict(ok=True, request_id="test", data=data)
        validator.validate(reply)
        assert not validator.is_valid(dict(reply, data={}))
