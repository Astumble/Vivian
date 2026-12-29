"""桌面本地节点的文件绑定、逐次审批和可追溯输出。"""
import csv
from io import StringIO
import json
from typing import Any

from native_app.delivery_files import base_for, checked, digest, guard
from native_app.script_process import LIMIT, process
from vivian_agent.hive.service import Hive
from vivian_agent.workbench.agent_areas import directory, plain

SCRIPT = "python-script"
LOCAL = {SCRIPT, "note-input", "note-report"}


def encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def decode(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return text


def parse(file: dict | None) -> Any:
    """支持 UTF-8 CSV 表格或 JSON。拒绝重复列、缺失字段和多余字段。"""
    if not file:
        return None
    try:
        if file["name"].lower().endswith(".json"):
            result = json.loads(file["text"])
            encode(result)
            return result
        reader = csv.DictReader(StringIO(file["text"], newline=""), strict=True)
        cols = reader.fieldnames or []
        if not cols or len(set(cols)) != len(cols) or not all(item.strip() for item in cols):
            raise ValueError
        rows = []
        for row in reader:
            if None in row or None in row.values() or len(rows) >= 20000:
                raise ValueError
            rows.append(row)
        return rows
    except (ValueError, csv.Error, RecursionError):
        raise ValueError("SCRIPT_INPUT") from None


def snapshot(wb: Any, key: str, name: str, code: bool) -> dict:
    """一次读取同时提供预览、指纹和执行内容。"""
    try:
        path = checked(base_for(wb, key), name)
        if path.suffix.lower() not in ((".py",) if code else (".csv", ".json")):
            raise ValueError
        limit = 65536 if code else 524288
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ValueError
        return dict(name=name, sha256=digest(raw), text=raw.decode("utf-8-sig"), size=len(raw))
    except (ValueError, OSError):
        raise ValueError("SCRIPT_FILE") from None


def receipt(run: Any, key: str, output: str, report: bool) -> dict:
    """按运行编号和步骤保存，不覆盖已有工件。"""
    rel = f"Runs/{run.id}/{len(run.row['history']) + 1:02}/" + ("report.md" if report else "result.json")
    path = checked(run.wb.workspace, rel)
    guard(run.wb, key, path)
    raw = output.encode("utf8")
    path.parent.mkdir(parents=True, exist_ok=True)
    with checked(run.wb.workspace, rel).open("xb") as stream:
        stream.write(raw)
    return dict(path=rel, sha256=digest(raw))


def read_result(wb: Any, run_id: str, index: int) -> dict:
    """仅查看当前运行已登记的指定步骤。客户端不能传文件路径。"""
    row = wb.turns.orchestration.command({"action": "status"})["run"]
    if not row or row["id"] != run_id or type(index) is not int or not 0 <= index < len(row["history"]):
        raise ValueError("运行记录已变化。")
    step = row["history"][index]
    item = step.get("artifact")
    if not item or step["note"] not in wb.notes.ids():
        raise ValueError("找不到输出节点。")
    if not wb.zones.enforce(wb.notes.read_meta(step["note"]), "read")["allowed"]:
        raise ValueError("无权读取该节点。")
    names = (f"Runs/{run_id}/{index+1:02}/result.json", f"Runs/{run_id}/{index+1:02}/report.md")
    if item["path"] not in names:
        raise ValueError("输出路径无效。")
    path = checked(wb.workspace, item["path"])
    with path.open("rb") as stream:
        raw = stream.read(4 * LIMIT + 1)
    if len(raw) > 4 * LIMIT or digest(raw) != item["sha256"]:
        raise ValueError("文件内容已变化，请核对磁盘记录。")
    return dict(content=raw.decode("utf8"), path=str(path), sha256=item["sha256"])


def verify(run: Any) -> None:
    """恢复前核实所有已交付文件，避免覆盖修改或沿用不一致结果。"""
    for step in run.row["history"]:
        if item := step.get("artifact"):
            try:
                path = checked(run.wb.workspace, item["path"])
                if path.stat().st_size > LIMIT * 4 or digest(path.read_bytes()) != item["sha256"]:
                    raise ValueError
            except (ValueError, OSError):
                raise ValueError("ARTIFACT_CHANGED") from None


def markdown(value: Any, previous: str) -> str:
    if isinstance(value, dict) and isinstance(value.get("report"), str) and value["report"].strip():
        return value["report"]
    return previous or "（无上游输出）"


def report_body(run: Any, previous: str) -> str:
    """紧邻复核的报告沿用已核对的分析结果，另附房间摘要。"""
    value = decode(previous)
    history = run.row["history"]
    if (len(history) >= 2 and run.plan["steps"][history[-1]["note"]]["agent"] == "hive-room"
            and run.plan["steps"][history[-2]["note"]]["agent"] == SCRIPT
            and isinstance(value, dict) and value.get("status") == "completed"):
        item = history[-2]["artifact"]
        raw = checked(run.wb.workspace, item["path"]).read_bytes()
        if digest(raw) != item["sha256"]:
            raise ValueError("ARTIFACT_CHANGED")
        text = raw.decode("utf8")
        return markdown(decode(text), text) + "\n\n## 蜂巢复核\n\n" + value["summary"] + "\n\n房间 " + value["room"]
    return markdown(value, previous)


class LocalNodes:
    """仅在桌面宿主显式安装。"""

    def __init__(self, wb: Any) -> None:
        self.wb = wb

    def validate(self, key: str, step: dict, starting: bool) -> bool:
        """保存允许尚未授权的脚本，启动前验证类型、文件及权限。"""
        if step["agent"] not in LOCAL:
            return False
        meta = self.wb.notes.read_meta(key)
        if step["agent"] == SCRIPT:
            if meta["kind"] != "script":
                raise ValueError("INVALID_ARGUMENT")
            if starting:
                if self.wb.zones.resolve(meta)["capability"] != "danger":
                    raise ValueError("PERMISSION_DENIED")
                parse(self.bundle(key, step)["source"])
        elif meta["kind"] not in ("note", "chat"):
            raise ValueError("INVALID_ARGUMENT")
        return True

    def check_dependencies(self, key: str, step: dict, row: dict) -> None:
        """不创建目录、不执行脚本、不调用 Agent。启动时重复检查。"""
        wb, agent = self.wb, step["agent"]
        meta = wb.notes.read_meta(key)
        if agent in (SCRIPT, "note-report"):
            try:
                out = checked(wb.workspace, "Runs")
                if out.exists() and not out.is_dir():
                    raise ValueError
                guard(wb, key, out / ("0" * 32) / "01" / ("result.json" if agent == SCRIPT else "report.md"))
            except (ValueError, OSError):
                raise ValueError("OUTPUT_DENIED") from None
            row["directory"] = f"Scripts/{key} · 每个脚本在独立临时目录执行" if agent == SCRIPT else "Runs"
        elif agent == "hive-room":
            if meta["kind"] not in ("hive", "tasks", "discussion"):
                raise ValueError("INVALID_ARGUMENT")
            rid = wb.room_binding(key)
            if not rid:
                row["warning"] = "批准后新建房间，需手动接入成员"
                return
            try:
                room = Hive(wb.root).inspect_room(rid)
            except (ValueError, OSError):
                raise ValueError("ROOM_MISSING") from None
            row["directory"] = f"Agents/{rid}/席位"
            if room["status"] == "paused":
                raise ValueError("ROOM_PAUSED")
            if room["demo"]:
                row["warning"] = "演练房间，只读取复核结果"
            elif not any(s["level"] >= 1 and s["provider"] != "unbound" for s in room["seats"].values()):
                row["warning"] = "尚无可执行成员，需人工接入"
            else:
                row["warning"] = "请核实席位在线状态，已启动的客户端可能计费"
        elif agent not in ("stub", "note-input"):
            relative = directory(meta.get("agent_area", ""))
            row["directory"] = relative
            try:
                folder = plain(wb.workspace / relative)
                if folder.exists() and not folder.is_dir():
                    raise ValueError
            except (ValueError, OSError):
                raise ValueError("DIRECTORY_INVALID") from None
            if wb.turns.transports.get(agent) == "local-cli":
                if not wb.zones.enforce(meta, "write_path", path=relative)["allowed"]:
                    raise ValueError("PERMISSION_DENIED")
                row["warning"] = "外部客户端可能计费，登录与会话需在调用时验证"

    def bundle(self, key: str, step: dict) -> dict:
        """按声明路径读取，所有分支共用同一份数据快照。"""
        files = [snapshot(self.wb, key, step["file"], True)]
        if step.get("parallel"):
            files.append(snapshot(self.wb, key, step["parallel"], True))
        source = snapshot(self.wb, key, step["source"], False) if step.get("source") else None
        return dict(files=files, source=source)

    def preview(self, run: Any, key: str) -> dict:
        verify(run)
        step = run.plan["steps"][key]
        if step["agent"] == "note-report":
            return dict(report=report_body(run, run.row["output"]))
        if step["agent"] == SCRIPT:
            bundle = self.bundle(key, step)
            run.check_bundle(key, bundle)
            if source := bundle["source"]:
                source["text"] = source["text"][:1600]
            return bundle
        return {}

    def script(self, run: Any, key: str, step: dict, value: Any) -> str:
        bundle = self.bundle(key, step)
        run.check_bundle(key, bundle)
        meta = self.wb.notes.read_meta(key)
        if self.wb.zones.resolve(meta)["capability"] != "danger":
            raise ValueError("PERMISSION_DENIED")
        data = parse(bundle["source"])
        for file in bundle["files"]:
            run.check(key)
            self.wb.zones.approve(meta["zone_id"], "exec", path=file["name"] + "#" + file["sha256"], actor="user")
            if not self.wb.zones.enforce(meta, "exec")["allowed"]:
                raise ValueError("PERMISSION_DENIED")
        attempt = 1 + sum(item["note"] == key for item in run.row["history"])
        from vivian_agent.workbench.journal import Journal
        log = Journal(self.wb.root, key)
        log("start", agent="脚本", workflow=run.id, attempt=attempt)
        log("ToolCallRequested", tool_call_id=log.run, name="Python",
            arguments=[file["name"] for file in bundle["files"]])
        try:
            row = process(bundle["files"], data, value, attempt, run.check)
            run.check(key)
            output = encode(row)
            if len(output) > LIMIT:
                raise ValueError("SCRIPT_RESULT")
        except Exception as exc:
            log("ToolResult", name="Python", tool_call_id=log.run, ok=False, error=type(exc).__name__)
            log("finish", status="failed")
            raise
        log("ToolResult", name="Python", tool_call_id=log.run, ok=True, output=row)
        log("finish", status="completed")
        return output

    def execute(self, run: Any, key: str, step: dict, previous: str) -> str:
        """从笔记读取输入，执行指定脚本，或追加已审批的报告。"""
        verify(run)
        value = decode(previous)
        if step["agent"] == SCRIPT:
            return self.script(run, key, step, value)
        if step["agent"] == "note-input":
            tabs = self.wb.notes.read(key)["tabs"]
            return encode(dict(task=tabs.get("task", ""), context=tabs.get("context", ""), upstream=value))
        return report_body(run, previous)

    def record(self, run: Any, key: str, output: str) -> dict:
        agent = run.plan["steps"][key]["agent"]
        if agent not in (SCRIPT, "note-report"):
            return {}
        run.check(key)
        report = agent == "note-report"
        item = receipt(run, key, output, report)
        if report:
            self.wb.notes.append_tab(key, "log", f"\n\n## 编排报告 · {run.id[:8]}\n\n{output}\n\n{item['path']}\n")
        return dict(artifact=item)
