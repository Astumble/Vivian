"""经用户逐次批准的可信脚本。独立解释器和临时目录不构成操作系统沙箱。"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from typing import Any, Callable

TIMEOUT = 10.0
LIMIT = 64000
LAUNCHER = r"""
import sys, json, traceback
from pathlib import Path

request = json.loads(sys.stdin.buffer.read())
reply = Path("reply.json").absolute()
scope = request["scope"]
scope["__name__"] = "__main__"
try:
    exec(compile(request["code"], request["name"], "exec"), scope)
    body = json.dumps({"value":scope["result"]}, allow_nan=False, ensure_ascii=False)
    if len(body) > 64010:
        raise OverflowError("output")
except BaseException as exc:
    frames = [f.lineno for f in traceback.extract_tb(exc.__traceback__) if f.filename == request["name"]]
    line = getattr(exc, "lineno", None) or (frames[-1] if frames else 0)
    body = json.dumps({"error":type(exc).__name__, "line":line})
reply.write_bytes(body.encode("utf8"))
"""


def terminate(child: subprocess.Popen) -> None:
    """在超时和主动停止时清理本次进程树。"""
    if child.poll() is not None:
        return
    try:
        if os.name == "nt":
            taskkill = Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"
            subprocess.run([str(taskkill), "/T", "/F", "/PID", str(child.pid)], timeout=2,
                           capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            os.killpg(child.pid, signal.SIGKILL)
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()


def unpack(path: Path, name: str) -> dict:
    """仅接受有明确成功标志及数据或失败原因的有限 JSON 对象。"""
    if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1 or path.stat().st_size > LIMIT * 4:
        raise ValueError("SCRIPT_RESULT")
    obj = json.loads(path.read_bytes())
    if "error" in obj:
        raise ValueError("SCRIPT_ERROR:" + f"{name} 第 {obj['line']} 行出错（{obj['error']}）"[:240])
    row = obj["value"]
    if (not isinstance(row, dict) or type(row.get("ok")) is not bool
            or not isinstance(row.get("report", ""), str)
            or row["ok"] and "data" not in row
            or not row["ok"] and (not isinstance(row.get("reason"), str) or not row["reason"].strip())):
        raise ValueError("SCRIPT_RESULT")
    return row


def run_one(file: dict, scope: dict, check: Callable) -> dict:
    """仅传递已预览的内容。禁止 shell、环境密钥、用户模块路径和标准输出回传。"""
    check()
    payload = json.dumps(dict(name=file["name"], code=file["text"], scope=scope),
                         ensure_ascii=False, allow_nan=False).encode("utf8")
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "TEMP", "TMP") if k in os.environ}
    with TemporaryDirectory(prefix="vivian-step-") as directory:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        with subprocess.Popen([sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", LAUNCHER],
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              env=env, cwd=directory, creationflags=flags, start_new_session=os.name != "nt") as child:
            deadline = time.monotonic() + TIMEOUT
            first = True
            try:
                while child.poll() is None:
                    check()
                    if time.monotonic() >= deadline:
                        raise ValueError("SCRIPT_TIMEOUT")
                    try:
                        child.communicate(payload if first else None, timeout=.10)
                    except subprocess.TimeoutExpired:
                        first = False
            finally:
                terminate(child)
        check()
        if child.returncode:
            raise ValueError("SCRIPT_RESULT")
        return unpack(Path(directory) / "reply.json", file["name"])


def process(files: list[dict], data: Any, previous: Any, attempt: int, check: Callable) -> dict:
    """两份并行脚本使用独立输入副本，按配置顺序合并，任意分支不合格即返工。"""
    scope = dict(data=data, upstream=previous, attempt=attempt)
    if len(files) == 1:
        return run_one(files[0], scope, check)
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="script") as pool:
        results = list(pool.map(lambda file: run_one(file, scope, check), files))
    for file, row in zip(files, results, strict=True):
        if not row["ok"]:
            return dict(ok=False, reason=file["name"] + " · " + row["reason"], data=row.get("data"))
    return dict(ok=True, data=dict(primary=results[0]["data"], parallel=results[1]["data"]))
