"""
命令行侧的人工确认门禁实现（print / input 只能在 cli 层用，CODE-STANDARD §1.2）。

所属层：cli。
上游调用者：cli.versioning_cli 的 activate 命令。
下游依赖：vivian_agent.versioning.approval（协议与请求数据类）、shared.errors。

为什么把它从 versioning/approval.py 搬出来：
  CODE-STANDARD 规定「用 logging，不要 print（cli 层除外）」。协议与请求数据类属领域层；
  而「在终端问 y/N」是最典型的 CLI 行为，放在这里才不越界。
"""

from __future__ import annotations

import sys

from vivian_agent.shared.errors import ApprovalDenied
from vivian_agent.versioning.approval import ApprovalRequest


class CliApprovalGate:
    """
    命令行确认实现：在交互终端里问 y/N。

    **fail-closed**：没有交互终端（管道 / 无人值守 / CI）一律拒绝，
    因为「没人可问」不等于「默许」。
    """

    def __init__(self, *, assume_yes: bool = False) -> None:
        """
        参数：
            assume_yes: 仅给 selfcheck/测试用（脚本化验证必须能自动通过）。
                        生产调用不要传 True —— 它绕过人工确认。
        """
        self._assume_yes = assume_yes

    def require(self, request: ApprovalRequest) -> None:
        """
        请求人工确认；未通过抛 ApprovalDenied。

        参数：
            request: 要展示给用户的信息。

        异常：
            ApprovalDenied: 用户拒绝，或当前没有交互终端。
        """
        if self._assume_yes:
            return
        if not sys.stdin.isatty():
            raise ApprovalDenied("没有交互终端：无法取得人工确认（fail-closed）")
        print(f"即将启用版本 {request.version_id}（{request.file_count} 个文件，树哈希 {request.content_hash[:12]}…）")
        answer = input("确认启用？输入 yes 继续：").strip().lower()
        if answer not in {"yes", "y"}:
            raise ApprovalDenied("用户未确认")
