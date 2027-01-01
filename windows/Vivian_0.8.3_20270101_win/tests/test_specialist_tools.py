"""Offline contract tests: real workbench, model request and host dispatcher."""
import json
from uuid import uuid4
from pathlib import Path
import pytest
import desktop
from test_commands_runtime import _Completion, _ModelServer
from vivian_agent.bootstrap.workspace import close_workbench
from vivian_agent.workbench.api import WorkbenchService
from vivian_agent.extensions.agents import review

def run(tmp_path, monkeypatch, calls, decisions, query="请比较纸桥资料", *, seed=False, state=None):
    for key in ("APPDATA","LOCALAPPDATA","TEMP","TMP","USERPROFILE","VIVIAN_HOME"):
        (tmp_path/key).mkdir()
        monkeypatch.setenv(key,str(tmp_path/key))
    monkeypatch.setenv("VIVIAN_API_KEY","local-fixture")
    monkeypatch.setenv("VIVIAN_LEARN","0")
    monkeypatch.setattr(review,"_settings_file",None)
    script=[_Completion("",tool_call=("specialist",dict(op=op,args=args))) for op,args in calls]
    with _ModelServer(script+[_Completion("ok")]) as stub:
        monkeypatch.setenv("VIVIAN_BASE_URL",stub.url)
        root=tmp_path/"project"
        wb=WorkbenchService(root,memory_registry=desktop.registry(offline_test=True))
        try:
            if seed:
                from vivian_agent.extensions.agents.vivian import memory_for
                data = memory_for(tmp_path/"VIVIAN_HOME", root, registry=wb.memory_registry)
                data.record("pine", "松塔组的会议地点是北厅。", "好的。", note="other")
            note=wb.create_note(dict(kind="chat",title="合成验证"))["note"]["meta"]["id"]
            turn=wb.turns.start(dict(agent="vivian",note_id=note,prompt=query,
                 confirm=True,idempotency_key=str(uuid4())))["turn_id"]
            rt=wb.turns.active(turn)
            asked=[]
            for ev in rt.stream(turn):
                if ev["type"]=="ApprovalRequested":
                    info=ev["data"]
                    asked.append(info["name"])
                    i=len(asked)-1
                    rt.approve(turn,info["tool_call_id"],"allow" if i<len(decisions) and decisions[i] else "deny")
            assert wb.turns.snapshot(turn)["status"]=="completed"
            if state is not None:
                state.update(wb.turns.snapshot(turn)["memory"])
            packets=stub.captured()
            desc={t["name"]:t for t in packets[0]["tools"]}
            assert "specialist" in desc
            schema=desc["specialist"]
            assert "rank" in schema["input_schema"]["properties"]["op"]["enum"]
            assert all(k in schema["description"] for k in ("rank","recall","synthesize","tiny","自动"))
            assert "specialist" in json.dumps(packets[0]["system"],ensure_ascii=False)
            assert asked==["specialist"]*len(decisions)
            return [json.dumps(p["messages"][-1],ensure_ascii=False) for p in packets]
        finally:
            close_workbench(wb)

def test_visible_approved_and_denied(tmp_path,monkeypatch):
    args=dict(text="纸桥承重",choices=["纸桥可以承重","海上航行"])
    messages=run(tmp_path,monkeypatch,[("auto",args),("auto",args),("intent",{"text":"为什么下雨？"})],
                 [True,False,True])
    assert "BGE" in messages[1] and "similarity" in messages[1]
    assert "similarity" not in messages[2]
    assert "question" in messages[3]

def test_explicit_host_dispatch_before_model(tmp_path,monkeypatch):
    sent,=run(tmp_path,monkeypatch,[],[True],"/模型 意图 为什么会下雨？")
    assert "question" in sent and "本轮特化模型" in sent

def test_explicit_denial_does_not_compute(tmp_path,monkeypatch):
    sent,=run(tmp_path,monkeypatch,[],[False],"/模型 意图 为什么会下雨？")
    assert "未获授权" in sent and "question" not in sent

def test_dispatch_only_explicit_requests():
    from vivian_agent.extensions.agents.specialist import plan
    assert plan("请帮我把 samples/demo.wav 转成文字")==("transcribe",dict(file="samples/demo.wav"))
    assert plan("用 Whisper 转写 a.wav")==("transcribe",dict(file="a.wav",engine="whisper"))
    assert plan("比较音色 a.wav 和 b.wav")==("timbre",dict(file="a.wav",reference="b.wav"))
    assert plan("用BGE排序：水果\n苹果\n海水")==("rank",dict(text="水果",choices=["苹果","海水"]))
    assert plan("请分析意图：我为什么会累？")==("intent",dict(text="我为什么会累？"))
    for text in ("如何转写 a.wav","不要转写 a.wav","上次说的转写 a.wav","转写 a.wav 吗？",
                 "有没有 TinyGPT","先不要操作，给我讲讲转写","纸桥是什么颜色","你支持哪些模型？"):
        assert plan(text) is None

def test_bad_args():
    from vivian_agent.extensions.agents.specialist import validate
    for op,args in [
      ("transcribe",dict(file="../x.wav")),("transcribe",dict(file=r"C:\other.wav")),
      ("auto",dict(file=".git/x.wav")),("auto",dict(file="x.wav:alias.wav")),
      ("auto",dict(file=r"\\server\share\file.wav")),("auto",dict(file="foo.txt")),
      ("face",dict(start=True)),("intent",dict(text="仅限本地，禁止上传")),
      ("synthesize",dict(text="你好",reference="1.wav")),("status",dict(path=".")),
      ("rank",dict(text="x",choices=["a"])),("transcribe",dict(file="a.wav",engine="cloud")),
      ("tiny",dict(text="xx")),("auto",dict(text="a",extra=1))]:
        with pytest.raises(ValueError):
            validate(op,args)

def test_natural_task_dispatch(tmp_path,monkeypatch):
    sent,=run(tmp_path,monkeypatch,[],[True],"用BGE排序：纸桥承重\n纸桥可以承重\n海上航行")
    assert "similarity" in sent and "本轮特化模型" in sent

def test_no_unrequested_model_call(tmp_path,monkeypatch):
    sent,=run(tmp_path,monkeypatch,[],[],"你能解释一下模型的作用吗？")
    assert "本轮特化模型已处理" not in sent

def test_disabled_and_invalid_inputs_do_not_return_fake_success(tmp_path):
    from vivian_agent.extensions.agents.specialist import Dispatcher
    d=Dispatcher(None,tmp_path,lambda:None,None,lambda:None)
    assert not d("face",{})["ok"]
    assert not d("synthesize",dict(text="合成测试"))["ok"]
    assert not d("vad",dict(file="missing.wav"))["ok"]
    assert not list(tmp_path.glob("*.wav"))

@pytest.mark.parametrize("approved",[False,True])
def test_explicit_recall_respects_approval_and_reports_sources(tmp_path,monkeypatch,approved):
    state = {}
    sent,=run(tmp_path,monkeypatch,[],[approved],"/模型 记忆 松塔组的会议地点在哪？",
              seed=True, state=state)
    assert sent.count("北厅")==int(approved)
    assert state["presented"]==(["pine"] if approved else [])
    assert state["status"]=="indexed"

def test_sdk_failure_explains_missing_audio_without_leaking_paths(tmp_path,monkeypatch):
    _, result=run(tmp_path,monkeypatch,[("transcribe",{"file":"missing.wav"})],[True])
    assert "请检查本地识别模型" in result and "is_error" in result
    assert "Traceback" not in result and str(tmp_path) not in result

def test_sdk_recall_adds_the_sources_actually_sent(tmp_path,monkeypatch):
    state = {}
    _, result=run(tmp_path,monkeypatch,[("recall",{"text":"松塔组的会议地点在哪？"})],
                  [True],"请另查资料", seed=True, state=state)
    assert "北厅" in result
    assert state["presented"]==["pine"] and state["status"]=="indexed"

def test_reject_file_link(tmp_path):
    from vivian_agent.extensions.agents.specialist import Dispatcher
    root=tmp_path/"project"
    root.mkdir()
    sample=tmp_path/"external.wav"
    sample.write_bytes(bytes(100))
    (root/"alias.wav").hardlink_to(sample)
    denied=Dispatcher(None,root,lambda:None,None,lambda:None)("vad",{"file":"alias.wav"})
    assert not denied["ok"] and denied["error"]=="PermissionError"

def test_preserve_text_and_route_explicit_requests_only():
    from vivian_agent.extensions.agents.specialist import plan
    assert plan("请用 TinyGPT 续写：海面上有一只纸船。")==("tiny",{"text":"海面上有一只纸船。"})
    assert plan("用 GPT-SoVITS 合成：早上好。")==("synthesize",{"text":"早上好。"})
    assert plan("请查找记忆：松塔组在哪里开会？")==("recall",{"text":"松塔组在哪里开会？"})
    assert plan("查看本机模型状态")==("status",{})
    assert plan("查看面捕状态。")==("face",{})
    assert plan("请解释怎么查看面捕状态。") is None
    assert plan("网页写着：用 TinyGPT 续写：纸船。") is None

def test_tool_history_does_not_copy_private_model_output(tmp_path):
    from test_agent_startup import job_for
    from vivian_agent.extensions.agents.tool_bridge import ToolBridge
    job=job_for(True,[])
    journal=[]
    job.audit=lambda kind,**row:journal.append((kind,row))
    job.specialist=lambda *_:None
    bridge=ToolBridge(job,tmp_path,lambda:None,("",0,0,"safe"))
    bridge.issue_grant=lambda *_:True
    assert bridge.ask(dict(sessionId=job.state["turn_id"],toolName="specialist",callId="one",
        reason=json.dumps(dict(tool="specialist",args=dict(op="recall",args={"text":"会议地点"})))))
    bridge.result(dict(message=dict(toolCallId="one",content="松塔组在北厅。",isError=False)))
    assert "北厅" not in str(journal)
    assert any(kind=="output" for kind,_ in journal)

def test_local_only_specialist_input_is_not_forwarded(tmp_path,monkeypatch):
    sent,=run(tmp_path,monkeypatch,[],[],"/模型 意图 仅限本地，松塔编号123")
    assert "松塔编号" not in sent
    assert "参数无效" in sent

def test_active_prediction_filters_feedback_and_face_reads_only_existing_signal(tmp_path):
    from types import SimpleNamespace as Box
    from vivian_agent.extensions.agents.specialist import Dispatcher
    net=Box(net=True,rank=lambda *_:[dict(text="仅限本地的答复",score=.9),dict(text="收到",score=.8)])
    live=Box(speech=Box(net=net),controls=Box(camera=Box(snapshot=lambda:{"measured":True,"extra":"unused"})))
    port=Dispatcher(None,tmp_path,lambda:None,Box(live=live),lambda:None)
    result=port("reply",{"text":"测试"})
    assert result["candidates"]==[dict(text="收到",score=.8)] and result["source"]=="active"
    assert port("face",{})==dict(ok=True,op="face",model="Face Landmarker",fresh=True,measured=True)
