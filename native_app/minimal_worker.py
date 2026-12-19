"""One UTF-8 JSON turn on stdio. Only the desktop chooses the code and data roots."""
import contextlib
import json
from pathlib import Path
import sys


EVENTS = "--events" in sys.argv


def publish(data):
    """独立的行协议仅供新版进程使用。"""
    sys.__stdout__.buffer.write(json.dumps(data).encode() + b"\n")
    sys.__stdout__.buffer.flush()


def make_dispatch(allowed, dispatch_tool, calls, entries, demo):
    def dispatch(name, arguments):
        if name not in allowed:
            return json.dumps({"ok": False, "error": "工具未启用"})
        if EVENTS:
            params = json.loads(arguments) if isinstance(arguments, str) else arguments
            if not isinstance(params, dict):
                return json.dumps({"ok": False, "error": "工具参数必须是对象"})
            publish({"tool": name, "arguments": params})
            decision = json.loads(sys.stdin.buffer.readline())
            if decision.get("allow") is not True:
                publish({"result": {"name": name, "tool_call_id": decision["id"], "allowed": False}})
                return json.dumps({"ok": False, "error": "用户拒绝操作"})
        raw = dispatch_tool(name, arguments)
        result = json.loads(raw)
        if EVENTS:
            publish({"result": {"name": name, "tool_call_id": decision["id"], "allowed": True,
                                "ok": bool(result.get("ok"))}})
        calls.append(name + ("" if result.get("ok") else "（失败）"))
        if demo and result.get("ok"):
            entries.extend(item["path"] for item in result["entries"][:30])
        return raw

    return dispatch


def client_for(profile, config):
    if not profile:
        from agent.llm_client import create_llm_client
        return create_llm_client()
    from agent.llm_client import OpenAILLMClient
    return OpenAILLMClient(model_name=profile["model"], api_key=profile["secret"],
                           base_url=profile["endpoint"], timeout_seconds=config.REQUEST_TIMEOUT_SECONDS)


def turn(data):
    from agent import config, prompts
    from agent.agent import Agent
    from agent.llm_client import DemoLLMClient, LLMClientError
    from System_tools import TOOLS, dispatch_tool, set_workspace_root

    demo = data["demo"]
    if not demo and not data.get("profile") and config.DEMO_MODE:
        return {"ok": False, "error": "minimal_agent 已设置 AGENT_DEMO_MODE=1，请选择离线演示或关闭该设置。"}
    if not demo and not data.get("profile") and not config.read_api_key():
        return {"ok": False, "error": "请在工作台顶部「模型设置」配置 API Key，或选择离线演示。"}
    root = Path(data["root"])
    if root.resolve() != root or set_workspace_root(root) != root:
        return {"ok": False, "error": "智能体工作目录无效。"}
    allowed = {"list_files"} if demo else {"list_files", "read_file", "write_file"}
    tools = [item for item in TOOLS if item["function"]["name"] in allowed]
    calls = []
    entries = []

    dispatch = make_dispatch(allowed, dispatch_tool, calls, entries, demo)
    profile = data.get("profile") if not demo else None
    try:
        client = DemoLLMClient() if demo else client_for(profile, config)
        agent = Agent(llm_client=client, system_prompt=prompts.SYSTEM_PROMPT, tools=tools,
                      dispatch_tool=dispatch, max_tool_steps=config.MAX_TOOL_STEPS)
        agent._history = data["history"]
        answer = agent.chat(data["text"])
    except LLMClientError as exc:
        # Raw SDK errors may include credentials, headers or request contents.
        code = getattr(exc.__cause__, "status_code", None)
        hint = {401: "密钥无效", 403: "无访问权限", 404: "接口或模型不存在", 429: "请求受限或额度不足"}
        return {"ok": False, "error": "模型调用失败，" + hint.get(code, "请检查网络、模型名和接口配置") + "。"}
    except RuntimeError as exc:
        if isinstance(exc.__cause__, ImportError):
            return {"ok": False, "error": "Minimal 运行环境缺少 openai 依赖，请运行 scripts/bootstrap.ps1。"}
        return {"ok": False, "error": "无法初始化模型，请检查 minimal_agent 的配置和 openai 依赖。"}
    if demo and "list_files" in calls:
        answer += f"\n\n{root.name}（最多显示 30 项）\n" + ("\n".join(entries) or "目录为空")
    return {"ok": True, "text": answer, "history": agent._history,
            "model": "DemoLLMClient" if demo else (profile["model"] if profile else config.MODEL_NAME),
            "provider": profile["name"] if profile else "Minimal",
            "tools": calls}


if __name__ == "__main__":
    sys.path.insert(0, sys.argv[1])
    try:
        with contextlib.redirect_stdout(sys.stderr):
            output = turn(json.loads(sys.stdin.buffer.readline() if EVENTS else sys.stdin.buffer.read()))
    except Exception as exc:
        output = {"ok": False, "error": f"Minimal Agent 执行失败（{type(exc).__name__}），请检查项目依赖与目录权限。"}
    if EVENTS:
        publish(output)
    else:
        sys.stdout.buffer.write(json.dumps(output).encode())
