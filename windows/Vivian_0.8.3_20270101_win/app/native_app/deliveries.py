"""桌面模板共用交付流程。界面只带回选择和摘要，写入前重新读取工作区并核对预览。"""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

from native_app.delivery_files import (
    base_for, candidates, checked, code_plan, digest, fingerprint, guard, move_plan, relocate,
)
from native_app.templates import TEMPLATES
from vivian_agent.hive.service import Hive, identity
from vivian_agent.workbench.contract import default_tabs


def encode(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True).encode()


def knowledge(wb: Any, ids: list[str]) -> tuple[dict, dict]:
    """按笔记编号保留原文与本地出处。用户的来源链接按原文保留，不推测外部来源。"""
    if not isinstance(ids, list) or not 1 <= len(ids) <= 30 or len(set(ids)) != len(ids):
        raise ValueError("请至少选择一份来源笔记。")
    sources, files = [], {}
    index = ["# 知识索引", ""]
    for key in ids:
        if key not in wb.notes.ids():
            raise ValueError("来源笔记已不存在。")
        note = wb.notes.read(key)
        title = note["meta"]["title"]
        if note["meta"]["kind"] != "note":
            raise ValueError("请选择普通笔记。")
        defaults = default_tabs(title)
        parts = []
        for name in ("task", "context"):
            raw = note["tabs"][name].strip()
            if name == "task" and raw.startswith("# "):
                defaults[name] = default_tabs(raw.splitlines()[0][2:])[name]
            clean = raw.removeprefix(defaults[name].strip()).strip()
            if clean:
                parts.append(clean)
        body = "\n\n".join(parts)
        if not body:
            raise ValueError("请先保存来源正文，或取消勾选空笔记：" + title)
        name = key + ".md"
        sources.append(dict(id=key, title=title, sha256=digest(body.encode())))
        files[name] = f"# {title}\n\n来源 · 当前流程图笔记 {key}（任务与上下文）\n\n{body}\n"
        safe = title.replace("[", "［").replace("]", "］").replace("\n", " ")
        index.append(f"- [{safe}]({name}) · {key}")
    files["index.md"] = "\n".join(index) + "\n"
    return dict(sources=sources), files


def plan(wb: Any, data: dict, read: Any) -> tuple[dict, dict, str]:
    kind = data["template"]
    if kind == "code":
        return code_plan(wb, data, read)
    if kind == "wiki":
        meta, files = knowledge(wb, data["notes"])
        return meta, files, ""
    if kind == "files":
        moves = move_plan(wb, data["node"], data["names"])
        lines = [f"- {m['source']} → {m['target']}" for m in moves]
        files = {"changes.md": "# 文件整理清单\n\n" + "\n".join(lines) + "\n",
                 "rollback.json": encode(moves).decode()}
        return dict(node=data["node"], moves=moves), files, ""
    raise ValueError("请选择有效模板。")


def preview(wb: Any, data: dict, read: Any) -> tuple[dict, str]:
    meta, files, after = plan(wb, data, read)
    dest = checked(wb.workspace, "Deliveries")
    keys = [meta["node"]] if "node" in meta else [s["id"] for s in meta["sources"]]
    for key in keys:
        guard(wb, key, dest)
    card = dict(template=data["template"], meta=meta, files=files)
    if len(encode(card)) > 4_000_000:
        raise ValueError("交付内容过大，请分批选择。")
    return dict(card, signature=digest(encode(card))), after


def room_review(wb: Any, data: dict, card: dict, config: dict) -> dict:
    """只发送用户看过并确认的预览，不读取房间原始对话或启动客户端。"""
    rid = config.get("rooms", {}).get(config.get("review"))
    if not rid or rid != data.get("room"):
        raise ValueError("请先在模板复核节点关联房间。")
    hive = Hive(wb.root, stopped=wb.flows.stopped)
    request = "delivery-" + card["signature"]
    task = identity(rid, "human", request)
    body = review_text(card)
    if data["action"] == "send-review":
        if len(body) > 4000:
            raise ValueError("复核文本超过 4000 字，可缩小范围或进行本地审查。")
        room = hive.call(rid, "human")
        if room["demo"] or room["mode"] != "divide":
            raise ValueError("模板需关联普通分工房间。")
        room = hive.call(rid, "human", dict(op="add", title="审查交付 " + card["signature"][:10],
                                            detail=body), request)
    else:
        room = hive.call(rid, "human")
    found = room["tasks"].get(task)
    if not found or found["detail"] != body.strip() or next(reversed(room["tasks"])) != task:
        raise ValueError("没有匹配本次预览的复核，请重新提交。")
    return dict(room=rid, task=task, status=room["status"], review=room["review"], summary=room["summary"])


def review_text(card: dict) -> str:
    return "\n\n".join(f"【{name}】\n{body}" for name, body in card["files"].items())


def commit(wb: Any, data: dict, card: dict, after: str, read: Any, write: Any, review: dict) -> dict:
    """先写清单和回滚材料。崩溃留下待核对记录，禁止无提示重放。"""
    key = data["request"]
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("请重新生成预览。")
    dest = checked(wb.workspace, "Deliveries/" + key)
    if dest.exists():
        raise ValueError("本次交付已记录，请查看历史。")
    dest.mkdir(parents=True)
    meta, files, kind = card["meta"], card["files"], card["template"]
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    record = dict(id=key, created=stamp, template=kind, meta=meta, signature=card["signature"],
                  review=review, status="pending", files={n: digest(t.encode()) for n, t in files.items()})
    for name, body in files.items():
        with checked(dest, name).open("xb") as out:
            out.write(body.encode())
    manifest = checked(dest, "manifest.json")
    write(manifest, encode(record))
    if kind == "code":
        read(wb, dict(action="save", node=meta["node"], file=meta["file"], rev=meta["before"], content=after))
    if kind == "files":
        relocate(wb, meta["node"], meta["moves"])
    record["status"] = "done"
    write(manifest, encode(record))
    return dict(path=str(dest), record=record)


def item(root: Path, key: str) -> dict:
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("无效的交付编号。")
    path = checked(root, key + "/manifest.json")
    if path.stat().st_size > 2_000_000:
        raise ValueError("清单过大。")
    record = json.loads(path.read_bytes())
    if record["id"] != key or record["template"] not in TEMPLATES:
        raise ValueError("无效的交付记录。")
    return record


def history(wb: Any, data: dict, write: Any) -> dict:
    root = checked(wb.workspace, "Deliveries")
    key = data.get("id")
    if not key:
        records = []
        if root.is_dir():
            for folder in root.iterdir():
                try:
                    record = item(root, folder.name)
                    records.append({k: record[k] for k in ("id", "template", "status", "created")})
                except (OSError, ValueError, TypeError, KeyError):
                    continue
        return dict(path=str(root), records=sorted(records, key=lambda r: r["created"], reverse=True))
    record = item(root, key)
    dest = checked(root, key)
    files = {}
    for name, expected in record["files"].items():
        path = checked(dest, name)
        if path.stat().st_size > 4_000_000 or fingerprint(path) != expected:
            raise ValueError("交付文件已变化，请核对原始记录。")
        files[name] = path.read_bytes().decode()
    card = dict(template=record["template"], meta=record["meta"], files=files)
    if digest(encode(card)) != record["signature"]:
        raise ValueError("清单与审查内容不一致。")
    if data["action"] == "rollback":
        if record["template"] != "files" or record["status"] not in ("pending", "done"):
            raise ValueError("本记录不能回滚。")
        if data.get("confirm") is not True or data.get("signature") != record["signature"]:
            raise ValueError("请先核对回滚清单。")
        guard(wb, record["meta"]["node"], dest)
        relocate(wb, record["meta"]["node"], record["meta"]["moves"], reverse=True)
        record.update(status="reverted", reverted=datetime.now(timezone.utc).isoformat())
        write(checked(dest, "manifest.json"), encode(record))
    return dict(record=record, path=str(dest), files=files)


def deliver(wb: Any, data: dict, config: dict, read: Any, write: Any) -> dict:
    """本地请求共用 Studio 的互斥锁，确认时按相同规则重新生成完整预览。"""
    action = data["action"]
    if action in ("history", "rollback"):
        return history(wb, data, write)
    if action == "inventory":
        base = base_for(wb, data["node"])
        return dict(files=candidates(base), folder=str(base))
    card, after = preview(wb, data, read)
    if action == "preview":
        return dict(card, reviewSize=len(review_text(card)))
    if data.get("signature") != card["signature"] or data.get("confirm") is not True:
        raise ValueError("预览已过期，请重新检查内容。")
    if action in ("send-review", "check-review"):
        return dict(result=room_review(wb, data, card, config))
    review = {}
    if data.get("room"):
        review = room_review(wb, data, card, config)
        if review["status"] != "completed" or review["review"] != data.get("review"):
            raise ValueError("请先查看当前轮次的复核结果。")
    return commit(wb, data, card, after, read, write, review)
