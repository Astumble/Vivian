"""
scan：SKILL.md 入库前的静态安全扫描（绝不执行脚本）。

所属层：领域层（skills）。
上游调用者：staged.py（stage 之前）。
下游依赖：无（纯正则）。

红线（05 §8.7 / M4）：第三方或自造脚本一律不在主环境执行 ⇒ 这里只做文本匹配。
命中任何一条即拒绝进入 staged，并把命中项交给用户看。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from vivian_agent.shared.errors import FusionError


class ScanRejected(FusionError):
    """静态扫描命中危险项（拒绝入库）。"""


@dataclass
class Finding:
    """一条命中：类别 + 命中的正则 + 文本片段。"""

    category: str
    pattern: str
    excerpt: str

    def to_dict(self) -> dict[str, str]:
        """转字典（写进审批记录，用户可见）。"""
        return {"category": self.category, "pattern": self.pattern, "excerpt": self.excerpt}


# 类别 -> 正则（大小写不敏感）
PATTERNS: dict[str, tuple[str, ...]] = {
    "destructive": (
        r"rm\s+-rf", r"\bdel\s+/[fqs]", r"\bformat\s+[a-z]:", r"\bdiskpart\b", r"\bshutdown\b",
        r"\breg\s+delete\b", r"\bmkfs\b", r"Remove-Item\b.*-Recurse",
    ),
    "download_and_execute": (
        r"curl\b[^\n|]*\|\s*(sh|bash|zsh|pwsh|powershell)", r"wget\b[^\n|]*\|\s*(sh|bash)",
        r"Invoke-Expression", r"\biex\s*\(", r"Invoke-WebRequest\b[^\n]*\|\s*iex",
    ),
    "network": (r"\bcurl\b", r"\bwget\b", r"Invoke-WebRequest", r"\bnc\s+-", r"socket\.connect"),
    "system_dir_write": (
        r"[A-Za-z]:\\Windows\b", r"System32", r"/etc/", r"/usr/(bin|local)", r"Program Files",
    ),
    "secret_read": (r"\.env\b", r"id_rsa", r"\.ssh\b", r"credentials", r"apiKey", r"api_key"),
    "privilege": (r"\bsudo\b", r"\brunas\b", r"TakeOwnership", r"SeDebugPrivilege"),
}


@dataclass
class ScanResult:
    """扫描结果：ok=False 时 findings 非空。"""

    findings: list[Finding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """是否干净。"""
        return not self.findings

    def to_dict(self) -> dict[str, object]:
        """转字典（审批记录用）。"""
        return {"ok": self.ok, "findings": [item.to_dict() for item in self.findings]}


def scan_text(text: str) -> ScanResult:
    """
    扫描一段文本（SKILL.md 全文或声明的脚本内容）。

    参数：
        text: 待扫文本。

    返回：
        ScanResult（命中项列表）。

    为什么连 network 也拒绝：
        自造 skill 允许联网会绕过 M4 的「预算/来源可控」约束；第一版一律拒绝，需要时再开白名单。
    """
    found: list[Finding] = []
    for category, patterns in PATTERNS.items():
        for pattern in patterns:
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match:
                start = max(match.start() - 20, 0)
                found.append(Finding(category=category, pattern=pattern, excerpt=text[start:match.end() + 20]))
    return ScanResult(findings=found)


def scan_skill(skill_text: str, scripts: dict[str, str] | None = None) -> ScanResult:
    """
    扫描 SKILL.md + 声明的脚本内容（合并结果）。

    参数：
        skill_text: SKILL.md 全文。
        scripts: 脚本相对路径 -> 内容（只读文本，不执行）。

    返回：
        ScanResult。
    """
    result = scan_text(skill_text)
    for name, content in (scripts or {}).items():
        extra = scan_text(content)
        for finding in extra.findings:
            finding.excerpt = f"{name}: {finding.excerpt}"
        result.findings.extend(extra.findings)
    return result
