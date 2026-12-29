"""
contract：SKILL.md 的结构契约（frontmatter 字段 + 正文三段式 + 工具声明）。

所属层：领域层（skills）。
上游调用者：compose.py（渲染）、staged.py（校验）、tests_ours。
下游依赖：provenance.py、shared.errors。

与 Raven 读侧对齐（Phase 0）：运行时只读 frontmatter 的 name / description（+ 可选 requires），
所以本契约保证这两项一定存在；其余字段是我们自加的，Raven 当字符串忽略，不影响它解析。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from vivian_agent.shared.errors import FusionError
from vivian_agent.skills.provenance import Provenance, ProvenanceInvalid

# 正文三段式（顺序即契约）
SECTIONS: tuple[str, ...] = ("何时使用", "步骤", "验证")

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")


class ContractInvalid(FusionError):
    """SKILL.md 结构不合法（拒绝入库）。"""


@dataclass
class SkillDoc:
    """一份 SKILL.md 的结构化表示。"""

    name: str
    description: str
    body: dict[str, str]
    provenance: Provenance
    requires: list[dict[str, Any]] = field(default_factory=list)
    tools: list[dict[str, Any]] = field(default_factory=list)

    def validate(self) -> list[str]:
        """
        校验结构与语义，返回错误列表（空 = 合法）。

        返回：
            错误描述列表；调用方决定抛异常还是展示。
        """
        errors: list[str] = []
        if not NAME_PATTERN.match(self.name):
            errors.append(f"name 非法（要求 kebab-case，2-64 位）: {self.name!r}")
        if not self.description.strip():
            errors.append("description 不能为空（Raven 读侧靠它检索）")
        for section in SECTIONS:
            if not str(self.body.get(section) or "").strip():
                errors.append(f"正文缺少或为空的段落: {section}")
        if list(self.body.keys()) != list(SECTIONS):
            errors.append(f"正文段落顺序必须是 {list(SECTIONS)}，实际 {list(self.body.keys())}")
        for tool in self.tools:
            if not isinstance(tool, dict) or not tool.get("name"):
                errors.append(f"tools 项必须含 name: {tool!r}")
            elif tool.get("kind") not in (None, "builtin", "script"):
                errors.append(f"tools.kind 只允许 builtin/script: {tool!r}")
            elif tool.get("kind") == "script" and not tool.get("path"):
                errors.append(f"script 工具必须声明 path: {tool!r}")
        return errors

    def render(self) -> str:
        """
        渲染成 SKILL.md 文本（frontmatter + 三段式正文）。

        返回：
            完整文本。

        异常：
            ContractInvalid: 结构不合法（渲染不合法文档没有意义）。
        """
        errors = self.validate()
        if errors:
            raise ContractInvalid("; ".join(errors))
        lines = ["---", f"name: {self.name}", f"description: {self.description}"]
        if self.requires:
            lines.append(f"requires: {json.dumps(self.requires, ensure_ascii=False)}")
        if self.tools:
            lines.append(f"tools: {json.dumps(self.tools, ensure_ascii=False)}")
        lines.append(f"provenance: {json.dumps(self.provenance.to_dict(), ensure_ascii=False)}")
        lines.append("---")
        lines.append("")
        for section in SECTIONS:
            lines.append(f"## {section}")
            lines.append("")
            lines.append(str(self.body[section]).strip())
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"


def parse_skill_md(text: str) -> SkillDoc:
    """
    解析 SKILL.md 文本（最小 YAML 子集：key: value；requires/tools/provenance 是单行 JSON）。

    参数：
        text: 文件全文。

    返回：
        SkillDoc。

    异常：
        ContractInvalid: frontmatter 缺失/不闭合/provenance 非法。
    """
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, flags=re.DOTALL)
    if not match:
        raise ContractInvalid("缺少 frontmatter（--- ... --- 包裹）")
    raw_frontmatter, body_text = match.group(1), match.group(2)
    fields: dict[str, str] = {}
    for line in raw_frontmatter.splitlines():
        if not line.strip():
            continue
        if ":" not in line:
            raise ContractInvalid(f"frontmatter 行无法解析: {line!r}")
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    missing = [key for key in ("name", "description", "provenance") if not fields.get(key)]
    if missing:
        raise ContractInvalid(f"frontmatter 缺少字段: {missing}")
    try:
        provenance = Provenance.from_dict(json.loads(fields["provenance"]))
    except (json.JSONDecodeError, ProvenanceInvalid) as error:
        raise ContractInvalid(f"provenance 非法: {error}") from error
    body = _parse_sections(body_text)
    return SkillDoc(
        name=fields["name"],
        description=fields["description"],
        body=body,
        provenance=provenance,
        requires=_parse_json_list(fields.get("requires")),
        tools=_parse_json_list(fields.get("tools")),
    )


def _parse_json_list(value: str | None) -> list[dict[str, Any]]:
    """把可选的单行 JSON 列表解析成列表（缺省为空）。"""
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as error:
        raise ContractInvalid(f"requires/tools 不是合法 JSON: {value!r}") from error
    if not isinstance(parsed, list):
        raise ContractInvalid(f"requires/tools 必须是 JSON 列表: {value!r}")
    return [item for item in parsed if isinstance(item, dict)]


def _parse_sections(body_text: str) -> dict[str, str]:
    """把正文按二级标题拆成字典（保持出现顺序）。"""
    sections: dict[str, str] = {}
    current: str | None = None
    buffer: list[str] = []
    for line in body_text.splitlines():
        if line.startswith("## "):
            if current is not None:
                sections[current] = "\n".join(buffer).strip()
            current = line[3:].strip()
            buffer = []
        elif current is not None:
            buffer.append(line)
    if current is not None:
        sections[current] = "\n".join(buffer).strip()
    return sections
