"""本地 HTTP 的版本化入口。路径与错误码从随包的契约加载。"""
import json
import re
from urllib.parse import urlsplit, parse_qs, unquote
from uuid import UUID
from jsonschema import Draft202012Validator

from vivian_agent.build_info import PRODUCT, ROOT
from vivian_agent.application.resources import ResourceFailure
from vivian_agent.presentation.resources import execute, request_parameters
from vivian_agent.shared.telemetry import RequestTrace

SPEC = json.loads((ROOT / "contracts/api/v1/openapi.json").read_text("utf8"))
PREFIX = SPEC["servers"][0]["url"]
ERRORS = SPEC["x-errors"]
RESOURCES = {op["operationId"]: op for methods in SPEC["paths"].values()
             for op in methods.values() if op.get("x-workbench")}
RULES = [(method.upper(), re.compile(PREFIX + path.replace("{id}", "([^/]+)" if op.get("x-workbench")
                                                      else "([a-zA-Z0-9_-]+)")), op["operationId"])
         for path, methods in SPEC["paths"].items() for method, op in methods.items()]


def handle(handler) -> bool:
    """只接管 v1 请求，旧接口继续沿用原响应。"""
    url = urlsplit(handler.path)
    if not url.path.startswith(PREFIX + "/"):
        return False
    trace = RequestTrace(handler.command)
    try:
        for method, pattern, operation in RULES:
            match = pattern.fullmatch(unquote(url.path))
            if method != handler.command or not match:
                continue
            if operation in RESOURCES:
                key = match[1] if match.groups() else ""
                result = execute(handler, RESOURCES[operation], key, url.query, body)
            elif operation == "health":
                online = bool(handler.service.health()["host"].get("ok"))
                result = {"status": "ready" if online else "degraded", "product": PRODUCT, "host_online": online}
            else:
                result = dispatch(handler, operation, match[1] if match.groups() else "", url.query)
                if result is None:
                    return True
            status = 202 if operation == "startTurn" else 200
            handler._json({"ok": True, "data": result, "request_id": trace.id}, status)
            trace.finish(status)
            return True
        raise ValueError("NOT_FOUND")
    except ResourceFailure as error:
        status = ERRORS[error.code]
        trace.finish(status, error.code)
        handler._json({"ok": False, "request_id": trace.id, "error": {
            "code": error.code, "message": error.message, "retryable": False,
            "details": error.details}}, status)
        return True
    except Exception as exc:
        name = str(exc) if isinstance(exc, ValueError) else ""
        code = name if name in ERRORS else "INTERNAL_ERROR"
        status = ERRORS[code]
        trace.finish(status, code)
        handler._json({"ok": False, "request_id": trace.id, "error": {
            "code": code, "message": "操作未完成，请核对请求及任务状态。", "retryable": status == 503}}, status)
        return True


def dispatch(handler, operation, key, query):
    """只允许已声明的运行时命令。"""
    turns = handler.service.workbench.turns
    if operation == "hiveCommand":
        from vivian_agent.hive.desktop import desktop
        return desktop(handler.service.workbench, body(handler, "HiveCommand"))
    if operation == "orchestrate":
        return turns.orchestration.command(body(handler, "GraphCommand"))
    if operation == "agents":
        return {"agents": turns.catalog()}
    if operation == "tools":
        return {"tools": turns.specs()}
    if operation == "events":
        since = handler.headers.get("Last-Event-ID") or parse_qs(query).get("since", [""])[0]
        send_stream(handler, turns.events, since or turns.events.cursor)
        return None
    if operation == "latestTurn":
        params = request_parameters(SPEC["paths"]["/turns"]["get"], "", query)
        return {"turn": turns.latest(**params)}
    if operation == "turn":
        return turns.snapshot(key)
    if operation == "startTurn":
        request = body(handler, "TurnStart")
        try:
            request["idempotency_key"] = str(UUID(request["idempotency_key"]))
        except ValueError:
            raise ValueError("INVALID_ARGUMENT") from None
        return turns.start(request)
    if operation == "approve":
        payload = body(handler, "Approval")
        turn = payload["turn_id"]
        rt = turns.active(turn)
        if not rt:
            raise ValueError("TURN_ALREADY_FINISHED")
        rt.approve(turn, key, payload["decision"])
        return turns.snapshot(turn)
    if operation == "cancel":
        rt = turns.active(key)
        if not rt:
            raise ValueError("TURN_ALREADY_FINISHED")
        rt.cancel(key)
        return turns.snapshot(key)
    raise ValueError("NOT_FOUND")


def body(handler, name):
    """任务上限 1 MiB。笔记保存还携带编辑前的完整正文。"""
    length = handler.headers.get("Content-Length", "")
    limit = 32 * 1048576 if name == "PatchNoteRequest" else 1048576
    if not length.isdecimal() or not 0 < int(length) <= limit:
        raise ValueError("INVALID_ARGUMENT")
    try:
        data = json.loads(handler.rfile.read(int(length)))
    except (UnicodeError, ValueError):
        raise ValueError("INVALID_JSON") from None
    if not Draft202012Validator(SPEC["components"]["schemas"][name]).is_valid(data):
        raise ValueError("SCHEMA_VALIDATION_FAILED")
    return data


def send_stream(handler, events, cursor):
    """分批发送事件。连接建立前报告过期，建立后让客户端重新获取快照。"""
    items = events.after(cursor, timeout=0)
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Connection", "close")
    handler.end_headers()
    handler.close_connection = True
    try:
        handler.connection.settimeout(20)
        while not events.closed:
            for event in items:
                cursor = event["event_id"]
                raw = json.dumps(event, ensure_ascii=False)
                handler.wfile.write(f"id: {cursor}\ndata: {raw}\n\n".encode())
            if not items:
                handler.wfile.write(b": pulse\n\n")
            handler.wfile.flush()
            items = events.after(cursor)
    except (OSError, ValueError):
        return
