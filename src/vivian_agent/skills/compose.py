"""
compose：根据目标生成一份 SKILL.md（确定性模板，不调模型）。

所属层：领域层（skills）。
上游调用者：cli / staged.py（先 compose 再 stage）、tests_ours。
下游依赖：contract.py、provenance.py。

为什么是模板而不是 LLM：
  M5 第一版要先把「结构 + provenance + 安检 + 审批」的闭环跑通；模型生成可后置。
  模板生成是确定性的 ⇒ 可测试、可复现、不花钱；生成器标识写进 provenance.generatedBy。
  模型生成接入时只需替换本模块的 compose_skill 实现，契约不变。
"""

from __future__ import annotations

from typing import Any

from vivian_agent.skills.contract import SECTIONS, SkillDoc
from vivian_agent.skills.provenance import Provenance, ProvenanceInvalid

# 生成器标识（写进 provenance.generatedBy）
GENERATOR = "vivian_agent/skills/compose.py"


def compose_skill(
    *,
    name: str,
    goal: str,
    when_to_use: str,
    steps: list[str],
    verify: str,
    origin: str,
    derived_from: str,
    version_ref: str | None = None,
    description: str | None = None,
    requires: list[dict[str, Any]] | None = None,
    tools: list[dict[str, Any]] | None = None,
) -> SkillDoc:
    """
    根据目标与步骤组合出一份合法的 SkillDoc（未落盘）。

    参数：
        name: kebab-case 名称（同时是目录名）。
        goal: 这个 skill 要达成什么（写进 description 与「何时使用」的开头）。
        when_to_use: 何时使用（「何时使用」段正文）。
        steps: 步骤列表（「步骤」段，自动编号）。
        verify: 如何验证（「验证」段）。
        origin: provenance.origin（agent-authored / extracted / user）。
        derived_from: 来源（候选 id 或 URL）。
        version_ref: 生成时基于的版本 id，可为 None。
        description: 可选一句话描述（缺省由 goal 截断）。
        requires / tools: 可选的依赖声明与工具声明。

    返回：
        SkillDoc（调用方 render() 后入库）。

    异常：
        ProvenanceInvalid: provenance 参数非法。
    """
    body = {
        SECTIONS[0]: when_to_use.strip() or goal.strip(),
        SECTIONS[1]: "\n".join(f"{index}. {step.strip()}" for index, step in enumerate(steps, start=1)),
        SECTIONS[2]: verify.strip(),
    }
    provenance = Provenance.for_generation(
        origin=origin,
        derived_from=derived_from,
        generated_by=GENERATOR,
        version_ref=version_ref,
    )
    text = description or goal
    summary = text.strip().replace("\n", " ")[:120]
    return SkillDoc(
        name=name,
        description=summary,
        body=body,
        provenance=provenance,
        requires=list(requires or []),
        tools=list(tools or []),
    )
