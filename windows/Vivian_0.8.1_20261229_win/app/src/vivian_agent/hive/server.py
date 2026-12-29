"""受信本机宿主通过标准输入输出接入 MCP。一次启动只服务一个已绑定的本机席位。"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import time
from typing import Any

from mcp.server.fastmcp import FastMCP

from vivian_agent.config import WORKBENCH_DIR
from vivian_agent.infrastructure.storage import DB, JsonRepository, SQLiteRepository
from .rules import require
from .service import Connection, Hive

Row = dict[str, Any]


def server(link: Connection) -> FastMCP:
    """五个工具共享受限连接，禁用 HTTP 监听。"""
    app = FastMCP("Vivian Hive")
    register_queries(app, link)
    register_commands(app, link)
    return app


def register_queries(app: FastMCP, link: Connection) -> None:
    """注册公开状态、任务详情和并行等待。"""
    @app.tool()
    def peers() -> Row:
        """查看当前房间成员、绑定会话、席位和未读数。"""
        state = link.call()
        return dict(room=link.room, actor=link.actor, seats=state["seats"], unread=state["unread"],
                    candidates=state["candidates"], policy=state["policy"], mode=state["mode"],
                    status=state["status"], goal=state["goal"], seq=state["seq"])

    @app.tool()
    def read(cursor: int = 0, task: str = "", message: str = "", limit: int = 50) -> Row:
        """读取授权范围内的对话或指定任务、消息全文。cursor 是排他的消息序号。"""
        require(1 <= limit <= 100)
        state = link.call(cursor=0 if message else cursor)
        if task:
            require(task in state["tasks"], "NOT_FOUND")
            return dict(task=state["tasks"][task])
        if message:
            row = next((m for m in state["messages"] if m["id"] == message), None)
            require(row, "NOT_FOUND")
            return dict(message=row)
        rows = state["messages"][:limit]
        return dict(messages=rows, cursor=rows[-1]["seq"] if rows else state["seq"],
                    more=len(state["messages"]) > limit)

    @app.tool()
    async def wait(question_ids: list[str], cursor: int = 0, timeout_seconds: int = 150) -> Row:
        """并行等候指定提问，遇到来问、暂停或无待答问题时立即返回。"""
        end = time.monotonic() + min(150, max(0, timeout_seconds))
        while True:
            result = await asyncio.to_thread(link.poll, question_ids, cursor)
            if result["status"] != "waiting":
                return result
            remaining = end - time.monotonic()
            if remaining <= 0:
                return dict(result, status="timeout")
            await asyncio.sleep(min(0.5, remaining))


def register_commands(app: FastMCP, link: Connection) -> None:
    """所有写入均要求幂等请求号，禁止利用参数更改发送者或房间。"""
    @app.tool()
    def send(request_id: str, content: str = "", to: str = "*", kind: str = "message",
             reply_to: str = "", mentions: list[str] | None = None, task: str = "",
             expect_reply: bool = False) -> Row:
        """发送 message、question、answer 或 withdraw。私信目标为席位 ID，公共广播使用 *。"""
        require(request_id.strip())
        if expect_reply:
            require(kind in ("question", "message"))
            kind = "question"
        data = dict(op="send", content=content, to=to, kind=kind, reply_to=reply_to,
                    mentions=mentions or [], task=task)
        result = link.call(data, request_id)
        return dict(id=result["event_id"], status=result["status"], seq=result["seq"])

    @app.tool()
    def work(action: str, request_id: str = "", task: str = "", base: str = "", title: str = "",
             detail: str = "", content: str = "", deps: list[str] | None = None,
             artifacts: list[str] | None = None, target: str = "", profile: str = "",
             name: str = "", cursor: int = 0) -> Row:
        """list 查任务。add 新建。take/decline/step/done/drop/ask 用 task 和 base 修订号。
        review 用复核号作 base。invite 指定 profile 或临时 name。cursor 确认已读。写入需 request_id。
        """
        if action == "list":
            result = link.call()
        else:
            require(request_id.strip() and action != "send")
            payload = dict(op=action, task=task, base=base, title=title, detail=detail, content=content,
                           deps=deps or [], artifacts=artifacts or [], target=target,
                           profile=profile, name=name, cursor=cursor)
            result = link.call(payload, request_id)
        return {k: result[k] for k in ("event_id", "tasks", "review", "reviewer", "summary", "status", "seq")}


def main() -> None:
    """可信用户首次单独绑定，之后不带 --bind 复用席位。凭据禁止出现在命令行。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--room", required=True)
    parser.add_argument("--seat", required=True)
    parser.add_argument("--bind", action="store_true")
    args = parser.parse_args()
    root = args.workspace.resolve(strict=True) / WORKBENCH_DIR
    require(root.is_dir() and not root.is_symlink() and not root.is_junction())
    repo = SQLiteRepository(root) if (root / DB).exists() else JsonRepository(root)

    def stopped() -> bool:
        """从原工作台实时读取急停状态，缺失或损坏时禁止执行。"""
        try:
            return json.loads(repo.read("flows/state.json")).get("stopped") is not False
        except (OSError, ValueError, KeyError):
            return True

    secret = os.environ.pop("VIVIAN_HIVE_SECRET", "")
    hive = Hive(root, stopped=stopped)
    if args.bind:
        hive.bind(args.room, args.seat, secret)
        return
    link = Connection(hive, args.room, args.seat, secret)
    link.call()
    server(link).run(transport="stdio")


if __name__ == "__main__":
    main()
