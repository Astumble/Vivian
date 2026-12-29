"""
候选：发现层的原始条目、归一化、去重与廉价初筛（不调模型、不执行第三方代码）。

所属层：领域层（evolution）。
上游调用者：discovery.py、evaluate.py、promote.py、cli。
下游依赖：shared.hashing、budget.py（通过调用方传入 limits）。

为什么初筛必须廉价：
  一次发现可能看到几十条仓库，而深抽（拉 README / 源码）贵（API 配额 + 时间）。
  先用纯本地规则过一遍，只让少数进深抽；这一步不调模型。

安全边界：本模块只解析 JSON 文本，**没有** subprocess / eval / exec / import 第三方代码的路径。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from vivian_agent.shared.hashing import sha256_text


@dataclass
class Candidate:
    """一条候选（来源 + provenance + 初筛结果）。"""

    candidate_id: str
    name: str
    url: str
    source: str
    stars: int = 0
    heat: int = 0
    license: str = ""
    updated_at: str = ""
    description: str = ""
    mechanism: str = ""
    readme_excerpt: str = ""
    score: int = 0
    accepted: bool = False
    reject_reason: str = ""
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """转字典（写进 candidates.json）。"""
        return {
            "candidate_id": self.candidate_id,
            "name": self.name,
            "url": self.url,
            "source": self.source,
            "stars": self.stars,
            "heat": self.heat,
            "license": self.license,
            "updated_at": self.updated_at,
            "description": self.description,
            "mechanism": self.mechanism,
            "readme_excerpt": self.readme_excerpt,
            "score": self.score,
            "accepted": self.accepted,
            "reject_reason": self.reject_reason,
            "provenance": self.provenance,
        }


# 描述/README 里出现这些词，说明它至少讲了一个可执行的机制，值得深看。
MECHANISM_KEYWORDS = (
    "agent", "framework", "runtime", "tool", "skill", "plugin", "mcp",
    "orchestrat", "pipeline", "workflow", "memory", "prompt",
)


def make_candidate(source: str, raw: dict[str, Any]) -> Candidate:
    """
    把某个源返回的原始条目归一化成 Candidate（只做字段映射，不判断好坏）。

    参数：
        source: 源名（github / npm / huggingface / arxiv）。
        raw: 源适配器给出的统一形状（见 discovery.py 各 adapter）。

    返回：
        Candidate（accepted 仍为 False，等初筛）。
    """
    url = str(raw.get("url", ""))
    candidate_id = sha256_text(f"{source}:{url}")[:12]
    return Candidate(
        candidate_id=candidate_id,
        name=str(raw.get("name", "")),
        url=url,
        source=source,
        stars=int(raw.get("stars") or 0),
        heat=int(raw.get("heat") or 0),
        license=str(raw.get("license") or "").lower(),
        updated_at=str(raw.get("updated_at") or ""),
        description=str(raw.get("description") or ""),
        provenance={
            "source": source,
            "full_name": str(raw.get("full_name") or ""),
            "source_url": url,
            "discovered_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "heat_stars": int(raw.get("stars") or 0),
            "license": str(raw.get("license") or ""),
        },
    )


def dedupe(items: list[Candidate]) -> list[Candidate]:
    """按 candidate_id 去重，保留第一次出现的（同 URL 只留一条）。"""
    seen: set[str] = set()
    unique: list[Candidate] = []
    for item in items:
        if item.candidate_id in seen:
            continue
        seen.add(item.candidate_id)
        unique.append(item)
    return unique


def cheap_screen(
    item: Candidate,
    *,
    limits: Any,
    known_urls: set[str],
    now: datetime | None = None,
) -> Candidate:
    """
    廉价初筛：只按本地规则判值不值得深抽（不调模型、不联网、不执行第三方代码）。

    参数：
        item: 待筛候选。
        limits: BudgetLimits（提供 min_stars / max_age_days / allowed_licenses）。
        known_urls: 已经在版本库/历史里的仓库 URL（去重）。
        now: 可注入当前时间（测试用）。

    返回：
        原地更新后的 item（accepted / score / reject_reason）。
    """
    moment = now or datetime.now(timezone.utc)
    score = 0
    reasons: list[str] = []
    if item.url in known_urls:
        return _reject(item, "已经处理过的仓库（去重）")
    # 热度：GitHub 看 star，其它源（npm/HF）看各自的 heat 代理值。
    popular = item.stars >= limits.min_stars or item.heat >= limits.min_heat
    if not popular:
        reasons.append(f"热度不足（stars {item.stars} / heat {item.heat}）")
    else:
        score += 2
    if item.license not in limits.allowed_licenses:
        reasons.append(f"license {item.license or '(none)'} 不在允许清单")
    else:
        score += 2
    age_days = age_days_since(item.updated_at, moment)
    if age_days is not None and age_days > limits.max_age_days:
        reasons.append(f"最近更新 {age_days} 天前 > {limits.max_age_days}")
    elif age_days is not None:
        score += 1
    text = f"{item.name} {item.description} {item.readme_excerpt}".lower()
    hits = [word for word in MECHANISM_KEYWORDS if word in text]
    if hits:
        score += min(len(hits), 3)
        item.mechanism = ",".join(hits[:5])
    else:
        reasons.append("描述里没有可执行机制的关键词")
    item.score = score
    if reasons:
        return _reject(item, "; ".join(reasons))
    item.accepted = True
    return item


def _reject(item: Candidate, reason: str) -> Candidate:
    """标记为不合格（保留在报告里，便于解释为什么没深抽它）。"""
    item.accepted = False
    item.reject_reason = reason
    return item


def age_days_since(updated_at: str, now: datetime) -> int | None:
    """把源给的 ISO 时间换算成多少天前；解析不了就返回 None（不因此拒绝）。"""
    if not updated_at:
        return None
    text = updated_at.replace("Z", "+00:00")
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return max(int((now - moment).total_seconds() // 86400), 0)


def write_report(path: Path, report: dict[str, Any]) -> None:
    """把发现报告（含 candidates + 预算消耗）原子写盘到 candidates.json。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
