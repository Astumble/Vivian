"""脚本编辑器的可选单次 CLI 建议。只发送选区和指令，模型返回值只能进入审查窗口。"""
from pathlib import Path
import re
from threading import Lock, Event
from typing import Any

from native_app import clients
from native_app.delivery_files import checked


class Suggestions:
    """以工作区为范围，一次只运行一项建议；网络或窗口中断后不自动重试。"""

    def __init__(self, wb: Any) -> None:
        self.wb = wb
        self.lock = Lock()
        self.active: dict[str, Event] = {}
        self.used: set[str] = set()

    def run(self, data: dict, read: Any) -> dict:
        request = data["request"]
        if not re.fullmatch("[a-f0-9]{32}", request):
            raise ValueError("无效请求。")
        with self.lock:
            if data["action"] == "stop-suggestion":
                if request in self.active:
                    self.active[request].set()
                return {}
            if data.get("confirm") is not True or self.active or request in self.used:
                raise ValueError("请确认本次发送，或等待上次建议完成。")
            self.used.add(request)
            stop = self.active[request] = Event()
        try:
            return self.suggest(data, read, stop, checked(self.wb.workspace, "Agents/Selection/" + request))
        finally:
            with self.lock:
                self.active.pop(request, None)

    def suggest(self, data: dict, read: Any, stop: Event, root: Path) -> dict:
        source = read(self.wb, dict(data, action="read"))
        if not source["rev"] or source["rev"] != data["rev"]:
            raise ValueError("文件已变化，请重新打开。")
        body = source["content"].replace("\r\n", "\n").replace("\r", "\n").encode("utf-16-le")
        a, b = data["start"], data["end"]
        if type(a) is not int or type(b) is not int or not 0 <= a < b <= len(body) // 2:
            raise ValueError("请先选择代码。")
        text = body[2*a:2*b].decode("utf-16-le")
        instruction = data["instruction"].strip()
        if len(text) > 32000 or not 1 <= len(instruction) <= 2000:
            raise ValueError("选区上限 32000 字，指令须为 1 至 2000 字。")
        agent = data["client"]
        prefix = clients.discover()[agent][1]
        scope = self.wb.turns.guard(dict(note_id=data["node"]))

        def guard() -> None:
            if self.wb.turns.closing or stop.is_set() or scope != self.wb.turns.guard(dict(note_id=data["node"])):
                raise ValueError("已停止或权限已变化。")
            meta = self.wb.notes.read_meta(data["node"])
            if not self.wb.zones.enforce(meta, "write_path", path=str(root))["allowed"]:
                raise ValueError("目录无权限。")

        guard()
        root.mkdir(parents=True, exist_ok=False)
        prompt = ("只返回替换选区的纯文本，保留缩进，不加代码围栏。不调用工具，不访问文件。\n"
                  f"要求：{instruction}\n选区如下：\n{text}")
        answer = clients.execute(prefix, agent, root, prompt, guard, verbatim=True)
        guard()
        if read(self.wb, dict(data, action="read"))["rev"] != data["rev"]:
            raise ValueError("文件在等待时已被修改，请保留当前版本。")
        return dict(replacement=answer)
