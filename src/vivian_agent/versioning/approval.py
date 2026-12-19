"""
人工确认门禁：本层只提供**接口 + 一个 CLI 实现**，策略本体属 M4。

所属层：领域层（versioning）。
上游调用者：activate。
下游依赖：shared.errors。

为什么必须存在：PROMPT-SPEC §3.2「启用新版本必须人工确认，不可协商」。
M2 的实现依赖 DSH 的 `ctx.approval.request`（TypeScript API），Raven（Python）侧不存在，
所以这里把「谁来确认」抽象成 `ApprovalGate` 协议：M4 可以换成策略引擎 / GUI，本层不用改。

⚠️ 本层**不提供**「自动批准」的实现：那等于把不可协商的门禁关掉。测试里请自行注入假门禁。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from vivian_agent.shared.errors import ApprovalDenied


@dataclass(frozen=True)
class ApprovalRequest:
    """请人确认时展示的信息（够人做判断，又不泄露笔记内容）。"""

    version_id: str
    content_hash: str
    file_count: int
    source: str
    parent: str | None
    reason: str


@runtime_checkable
class ApprovalGate(Protocol):
    """
    人工确认门禁的协议（结构化类型：不需要继承，实现这个方法即可）。

    实现方约定：**通过就正常返回，不通过就抛 `ApprovalDenied`**。
    这样调用方不需要判断布尔值，也不会出现「忘了检查返回值」的漏洞。
    """

    def require(self, request: ApprovalRequest) -> None:
        """通过则返回；不通过抛 `ApprovalDenied`。"""
        ...
