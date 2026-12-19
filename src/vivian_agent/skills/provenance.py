"""
provenance：每个 skill 的来源证明（缺一字段即非法）。

所属层：领域层（skills）。
上游调用者：contract.py（校验）、staged.py（入库前）、compose.py（生成时写入）。
下游依赖：shared.errors。

为什么 provenance 是硬约束：
  自造的 skill 必须能回答「谁写的、从哪来、什么时候、基于哪个版本」。
  没有这套字段，回滚与审计都无从谈起（05 §8 的既有约定）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from vivian_agent.shared.errors import FusionError


class ProvenanceInvalid(FusionError):
    """provenance 缺失或非法（拒绝入库，不进入 staged）。"""


# 必填字段（versionRef 允许 null，但键必须存在）
REQUIRED_FIELDS: tuple[str, ...] = ("origin", "derived_from", "createdAt", "generatedBy", "versionRef")

# origin 的合法取值
ORIGINS: tuple[str, ...] = ("agent-authored", "extracted", "user")


def utc_now() -> str:
    """当前 UTC 时间（ISO8601，秒级，Z 结尾）。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass
class Provenance:
    """一条 skill 的来源证明。"""

    origin: str
    derived_from: str
    createdAt: str
    generatedBy: str
    versionRef: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """转字典（写进 frontmatter 的单行 JSON）。"""
        return {
            "origin": self.origin,
            "derived_from": self.derived_from,
            "createdAt": self.createdAt,
            "generatedBy": self.generatedBy,
            "versionRef": self.versionRef,
        }

    @staticmethod
    def from_dict(raw: dict[str, Any] | None) -> "Provenance":
        """
        从字典构造并校验（缺字段或取值非法 → ProvenanceInvalid）。

        参数：
            raw: 解析后的 provenance 字典。

        返回：
            Provenance。

        异常：
            ProvenanceInvalid: 缺字段 / origin 非法 / 空串。
        """
        if not isinstance(raw, dict):
            raise ProvenanceInvalid("provenance 必须是对象")
        missing = [key for key in REQUIRED_FIELDS if key not in raw]
        if missing:
            raise ProvenanceInvalid(f"provenance 缺少字段: {missing}")
        origin = str(raw["origin"])
        if origin not in ORIGINS:
            raise ProvenanceInvalid(f"origin 非法: {origin!r}（允许: {ORIGINS}）")
        for key in ("derived_from", "createdAt", "generatedBy"):
            if not str(raw.get(key) or "").strip():
                raise ProvenanceInvalid(f"{key} 不能为空")
        version_ref = raw.get("versionRef")
        return Provenance(
            origin=origin,
            derived_from=str(raw["derived_from"]),
            createdAt=str(raw["createdAt"]),
            generatedBy=str(raw["generatedBy"]),
            versionRef=None if version_ref is None else str(version_ref),
        )

    @staticmethod
    def for_generation(*, origin: str, derived_from: str, generated_by: str, version_ref: str | None) -> "Provenance":
        """生成侧用的构造器（自动填 createdAt）。"""
        return Provenance.from_dict(
            {
                "origin": origin,
                "derived_from": derived_from,
                "createdAt": utc_now(),
                "generatedBy": generated_by,
                "versionRef": version_ref,
            }
        )
