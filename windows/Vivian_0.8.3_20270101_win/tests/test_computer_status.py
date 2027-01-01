"""Only a synthetic machine, including the full SDK approval round trip."""
from http.client import HTTPConnection
import json
from urllib.parse import urlsplit

from test_agent_startup import job_for
from test_commands_runtime import _Completion, _ModelServer
from vivian_agent.extensions.agents import engine, review, stage_tool
from vivian_agent.extensions.agents.tool_bridge import ToolBridge


def test_stats_reader_uses_only_fixed_fields_and_project_volume(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from vivian_agent.extensions.agents import computer_status as status
    monkeypatch.setattr(status,"sys",SimpleNamespace(platform="win32",
        getwindowsversion=lambda: SimpleNamespace(build=1234)))
    monkeypatch.setattr(status,"os",SimpleNamespace(cpu_count=lambda: 4))
    monkeypatch.setattr(status,"_memory",lambda:dict(ram_total_mib=8192,ram_free_mib=4096))
    visits=[]
    def usage(path):
        visits.append(path)
        return SimpleNamespace(total=10<<20,free=4<<20)
    monkeypatch.setattr(status,"shutil",SimpleNamespace(disk_usage=usage))
    result=status.overview(tmp_path,"overview",{})
    assert visits==[tmp_path] and result["project_free_mib"]==4 and result["cpu_threads"]==4
    assert all(type(v) in (bool,int) or v=="Windows" for v in result.values())


def test_fixed_overview_needs_no_click_but_each_call_is_single_use(tmp_path):
    job = job_for(False, [])
    seen, approvals = [], []
    job.ask = lambda info, *_: approvals.append(info["name"]) or False
    job.computer_status = lambda op, args: seen.append(op) or {"ok":True, "cpu_threads":8}
    scope = [True]
    def check():
        if not scope[0]:
            raise PermissionError()
    bridge = ToolBridge(job,tmp_path,check,("chat",0,0,"safe"))
    def ask(call,op="overview",**kwargs):
        payload = dict(tool="computer_status",args=dict(op=op,args=kwargs))
        return bridge.ask(dict(sessionId=job.state["turn_id"],toolName=payload["tool"],callId=call,
                               reason=json.dumps(payload)))
    with stage_tool.transport(bridge) as env:
        assert ask("once")
        assert not ask("once")
        assert not approvals
        assert not ask("bad",path="../")
        assert not ask("extra","shell")
        assert ask("changed")
        assert not approvals
        for name in ("read", "glob", "grep", "read_image", "write", "edit"):
            for index in range(2):
                payload=dict(tool=name, args={"path":"."})
                assert not bridge.ask(dict(sessionId=job.state["turn_id"],toolName=name,
                    callId=f"{name}-{index}",reason=json.dumps(payload)))
            assert approvals.count(name)==2
        url=urlsplit(env["VIVIAN_STAGE_ENDPOINT"])
        def read(call):
            conn=HTTPConnection(url.hostname,url.port,timeout=2)
            try:
                conn.request("POST",url.path,json.dumps({"call":call}),
                             headers={"Authorization":"Bearer "+env["VIVIAN_STAGE_GRANT"]})
                response=conn.getresponse()
                response.read()
                return response.status
            finally:
                conn.close()
        assert read("bad")==403 and read("once")==200 and read("once")==403
        scope[0]=False
        assert read("changed")==403
        assert seen==["overview"]
    assert not bridge.grants


def test_offline_harness_status_returns_only_synthetic_snapshot(tmp_path, monkeypatch):
    for name in ("LOCALAPPDATA","APPDATA","USERPROFILE","VIVIAN_HOME","TEMP","TMP"):
        (tmp_path / name).mkdir()
        monkeypatch.setenv(name,str(tmp_path / name))
    monkeypatch.setattr(review,"_settings_file",None)
    monkeypatch.setenv("VIVIAN_API_KEY","local-fixture")
    root=tmp_path/"project"
    root.mkdir()
    args=dict(op="overview",args={})
    job=job_for(False,[])
    approvals=[]
    job.ask=lambda info,*_: approvals.append(info["name"]) or False
    job.computer_status=lambda op,args: {"ok":True,"cpu_threads":8, "ram_free_mib":12345}
    with _ModelServer([_Completion("",tool_call=("computer_status",args)),_Completion("ok")]) as stub:
        monkeypatch.setenv("VIVIAN_BASE_URL",stub.url)
        assert engine.execute(job,root,tmp_path/"runtime","fixture",lambda:None,("x",0,0,"safe"))=="ok"
        assert not approvals
        assert "12345" in json.dumps(stub.captured()[-1])

