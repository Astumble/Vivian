"""用合成对话检查桌面接口。模型端只绑定本地回环。"""
import json
from uuid import uuid4
import pytest

from test_commands_runtime import _Completion, _ModelServer
from test_workbench import configure, run_turn
from vivian_agent.workbench.api import WorkbenchService


def add_chat(wb: WorkbenchService, title: str) -> str:
    return wb.create_note({"title": title, "kind": "chat"})["note"]["meta"]["id"]


def test_desktop_glob_outside_project_never_prompts(tmp_path, monkeypatch) -> None:
    """只创建临时桌面目录，确认项目外搜索在弹出审批之前已被拒绝。"""
    other = tmp_path / "临时桌面"
    other.mkdir()
    (other / "outside-fixture-312.txt").write_text("sample", encoding="utf8")
    calls = [_Completion("",tool_call=("glob",{"path":str(other),"pattern":"*.txt"})),
             _Completion("结束")]
    with _ModelServer(calls) as model:
        configure(monkeypatch,tmp_path,model)
        state, events = run_turn(WorkbenchService(tmp_path / "project"),"查找文件","allow")
        assert state["status"]=="completed"
        assert not any(e["type"]=="ApprovalRequested" for e in events)
        assert not any(e["type"]=="ToolResult" and e["data"]["ok"] for e in events)
        request, followup = model.captured()
        assert not {"pwsh","bash"} & {tool["name"] for tool in request["tools"]}
        assert "outside-fixture-312" not in json.dumps(followup["messages"])
        assert any(part.get("is_error") for msg in followup["messages"] for part in msg["content"]
                   if isinstance(part,dict) and part.get("type")=="tool_result")


def exchange(wb: WorkbenchService, node: str, question: str, answer: str) -> None:
    wb.notes.append_tab(node, "log", f"## [对话 2026-12-29] 智能体 · #{uuid4().hex}\n\n"
                        f"**用户**：{question}\n\n**agent**：{answer}\n\n- 模型: Runtime/vivian\n")


def test_only_current_model_summaries_are_persisted_in_order(tmp_path, monkeypatch) -> None:
    from native_app.conversation import ConversationPanel

    wb = WorkbenchService(tmp_path / "project")
    node = add_chat(wb, "旅行")
    other = add_chat(wb, "另一个会话")
    exchange(wb, other, "别处的提问", "其他会话的消息")
    exchange(wb, node, "目的地", "杭州")
    exchange(wb, node, "仅限本地", "不发给模型")
    panel = ConversationPanel(wb)
    with _ModelServer([_Completion("目的地是杭州。"), _Completion("已确定行程。")]) as model:
        configure(monkeypatch, tmp_path, model)
        assert not panel.request({"action":"generate","node":node})["ok"]
        assert not panel.request({"action":"append","node":node,"text":"假总结"})["ok"]
        for i in range(2):
            if i:
                exchange(wb,node,"第二天安排", "西湖")
            result = panel.request({"action":"generate","node":node,"confirm":True})
            assert result["ok"], result
        bodies = model.captured()
        assert len(bodies) == 2
        evidence = json.dumps(bodies, ensure_ascii=False)
        assert "杭州" in evidence and "西湖" in evidence
        assert all(text not in evidence for text in ("其他会话","不发给模型","Runtime/vivian"))
    restored = ConversationPanel(WorkbenchService(tmp_path / "project"))
    items = restored.request(dict(action="list",node=node))["items"]
    assert [row["text"] for row in items] == ["目的地是杭州。","已确定行程。"]
    assert [row["through"] for row in items] == [1,3]
    assert items[0]["created_at"] <= items[1]["created_at"]
    assert restored.request(dict(action="list",node=other))["items"] == []
    assert "目的地是杭州。" not in wb.notes.read(node)["tabs"]["log"]


def test_vivian_tool_is_scoped_and_requires_approval(tmp_path, monkeypatch) -> None:
    from native_app.conversation import ConversationPanel

    wb = WorkbenchService(tmp_path / "project")
    node = add_chat(wb,"本次")
    exchange(wb,node,"地点","西湖")
    exchange(wb,add_chat(wb,"其他"),"另一次","钱塘江")
    wb.turns.conversation = ConversationPanel(wb)
    calls = [_Completion("",tool_call=("conversation",{"op":op,"args":args}))
             for op,args in [("history",{}),("jump",{"round":1}),("summarize",{})]]
    with _ModelServer([*calls,_Completion("收到")]) as model:
        configure(monkeypatch,tmp_path,model)
        result = wb.turns.start(dict(agent="vivian", note_id=node, prompt="回看",
                                     confirm=True,idempotency_key=str(uuid4())))
        runtime = wb.turns.active(result["turn_id"])
        decisions = []
        jumps = []
        for event in runtime.stream(result["turn_id"]):
            if event["type"] == "ApprovalRequested":
                decision = "deny" if len(decisions) == 2 else "allow"
                decisions.append(decision)
                runtime.approve(result["turn_id"],event["data"]["tool_call_id"],decision)
            if event["type"] == "ToolResult" and event["data"].get("conversation"):
                jumps.append(event["data"]["conversation"])
        assert decisions == ["allow","allow","deny"]
        assert {"op":"jump","round":1} in jumps
        requests = model.captured()
        text = json.dumps(requests[-1]["messages"],ensure_ascii=False)
        assert "西湖" in text and "钱塘江" not in text and len(requests)==4
        assert wb.turns.conversation.request(dict(action="list",node=node))["items"] == []


def test_vivian_summary_tool_uses_model_and_redacts_result(tmp_path, monkeypatch) -> None:
    from native_app.conversation import ConversationPanel

    wb = WorkbenchService(tmp_path / "project")
    node = add_chat(wb,"计划")
    exchange(wb,node,"出行方式","步行")
    panel = wb.turns.conversation = ConversationPanel(wb)
    assert not panel.tool(node,"history",{"node":node})["ok"]
    assert not panel.tool(node,"jump",{"round":True})["ok"]
    assert not panel.tool(node,"summarize",{"text":"自行编写"})["ok"]
    calls = [_Completion("",tool_call=("conversation",{"op":"summarize","args":{}})),
             _Completion("已选步行。联系地址 test@example.org"),
             _Completion("",tool_call=("conversation",{"op":"summaries","args":{}})),
             _Completion("已完成")]
    with _ModelServer(calls) as model:
        configure(monkeypatch,tmp_path,model)
        key = wb.turns.start(dict(agent="vivian",note_id=node,prompt="总结并读取",
                                  confirm=True,idempotency_key=str(uuid4())))["turn_id"]
        runtime = wb.turns.active(key)
        approvals = []
        for event in runtime.stream(key):
            if event["type"] == "ApprovalRequested":
                approvals.append(event["data"]["description"])
                runtime.approve(key,event["data"]["tool_call_id"],"allow")
        assert len(approvals)==2 and "计费" in approvals[0]
        requests = model.captured()
        assert len(requests)==4
        assert "步行" in json.dumps(requests[1]["messages"],ensure_ascii=False)
        assert "总结并读取" not in json.dumps(requests[1]["messages"],ensure_ascii=False)
        forwarded = json.dumps(requests[-1]["messages"],ensure_ascii=False)
        assert "已选步行" in forwarded and "[已脱敏]" in forwarded and "test@example.org" not in forwarded
        assert len(panel.request(dict(action="list",node=node))["items"])==1


def test_cancelled_or_failed_summary_keeps_queue_unchanged(tmp_path, monkeypatch) -> None:
    from native_app.conversation import ConversationPanel

    wb = WorkbenchService(tmp_path / "project")
    node = add_chat(wb,"示例")
    panel = ConversationPanel(wb)
    with _ModelServer([_Completion("完成后已取消"),_Completion("仅限本地")]) as model:
        configure(monkeypatch,tmp_path,model)
        assert not panel.request(dict(action="generate",node=node,confirm=True))["ok"]
        assert not model.captured()
        exchange(wb,node,"去哪儿","杭州")

        def check() -> None:
            if model.captured():
                raise PermissionError

        with pytest.raises(PermissionError):
            panel.tool(node,"summarize",{},check)
        assert not panel.request(dict(action="generate",node=node,confirm=True))["ok"]
        assert len(model.captured())==2
        assert panel.request(dict(action="list",node=node))==dict(ok=True,items=[],busy=False)
