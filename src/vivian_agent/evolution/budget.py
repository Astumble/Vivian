"""
预算上限：单次发现任务能花多少（源数 / 候选数 / 时长 / API 调用数）。

所属层：领域层（evolution）。
上游调用者：discovery.py、candidates.py、cli。
下游依赖：shared.errors（FusionError）。

为什么必须独立成文件并且"从配置读"：
  M4 的红线之一是预算上限不可绕过（05 §8.7）。把上限散落在循环里就一定会被绕过；
  这里把上限做成显式对象，每消耗一次就记一次账，超了直接抛 BudgetExceeded 而不是静默继续。

学习提示：
  这是配额/令牌桶思路的最朴素版本：先定上限，再在每次动作前 consume()；
  用异常当信号，比返回 False 更难被忽略。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from vivian_agent.shared.errors import FusionError


class BudgetExceeded(FusionError):
    """预算用完（源数 / 候选数 / 时长 / API 调用任一超限）⇒ 立刻停，不做扫到完为止。"""


# 默认上限：刻意保守。真跑发现层时用 --config 覆盖，不要改这里。
DEFAULT_LIMITS: dict[str, Any] = {
    "max_sources": 4,
    "max_candidates": 20,
    "max_deep_extracts": 3,
    "max_api_calls": 30,
    "max_seconds": 120,
    "min_stars": 50,
    "min_heat": 50,
    "max_age_days": 365,
    "allowed_licenses": ["mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc", "mpl-2.0"],
}


@dataclass
class BudgetLimits:
    """一组预算上限（从 JSON 配置读，缺省用 DEFAULT_LIMITS）。"""

    max_sources: int = 4
    max_candidates: int = 20
    max_deep_extracts: int = 3
    max_api_calls: int = 30
    max_seconds: float = 120.0
    min_stars: int = 50
    min_heat: int = 50
    max_age_days: int = 365
    allowed_licenses: list[str] = field(default_factory=lambda: list(DEFAULT_LIMITS["allowed_licenses"]))

    @staticmethod
    def from_dict(raw: dict[str, Any] | None) -> "BudgetLimits":
        """从字典构造（未知键忽略，缺省值兜底）；支持只覆盖一部分键。"""
        merged = {**DEFAULT_LIMITS, **(raw or {})}
        return BudgetLimits(
            max_sources=int(merged["max_sources"]),
            max_candidates=int(merged["max_candidates"]),
            max_deep_extracts=int(merged["max_deep_extracts"]),
            max_api_calls=int(merged["max_api_calls"]),
            max_seconds=float(merged["max_seconds"]),
            min_stars=int(merged["min_stars"]),
            min_heat=int(merged["min_heat"]),
            max_age_days=int(merged["max_age_days"]),
            allowed_licenses=[str(x).lower() for x in merged["allowed_licenses"]],
        )

    def to_dict(self) -> dict[str, Any]:
        """转回字典（写进 candidates.json 的预算记录，便于事后核对）。"""
        return {
            "max_sources": self.max_sources,
            "max_candidates": self.max_candidates,
            "max_deep_extracts": self.max_deep_extracts,
            "max_api_calls": self.max_api_calls,
            "max_seconds": self.max_seconds,
            "min_stars": self.min_stars,
            "min_heat": self.min_heat,
            "max_age_days": self.max_age_days,
            "allowed_licenses": list(self.allowed_licenses),
        }


def load_limits(path: Path | None) -> BudgetLimits:
    """
    从 JSON 文件读预算；文件不存在则用默认值。

    参数：
        path: 配置路径（建议 工作区根/.m4/config.json），可为 None。

    返回：
        BudgetLimits。

    异常：
        ValueError: 文件存在但不是合法 JSON 对象（宁可报错，不要静默用默认值）。
    """
    if path is None or not path.is_file():
        return BudgetLimits.from_dict(None)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"预算配置必须是 JSON 对象: {path}")
    return BudgetLimits.from_dict(raw)


class BudgetTracker:
    """运行期记账器：每做一次动作就 consume，超限立刻抛 BudgetExceeded。"""

    def __init__(self, limits: BudgetLimits, *, clock: Callable[[], float] = time.monotonic) -> None:
        """
        参数：
            limits: 预算上限。
            clock: 可注入时钟（测试里用假时钟验证"时长超限"）。
        """
        self.limits = limits
        self._clock = clock
        self._started = clock()
        self.api_calls = 0
        self.sources_used = 0
        self.deep_extracts = 0
        self.candidates_kept = 0

    # --- 每种消耗都有对应的 consume_*；缺一个就会有人绕过它 ---
    def consume_source(self, name: str) -> None:
        """占用一个源配额；超限抛 BudgetExceeded。"""
        if self.sources_used >= self.limits.max_sources:
            raise BudgetExceeded(f"源数超限（max_sources={self.limits.max_sources}），跳过源 {name}")
        self.sources_used += 1

    def consume_api_call(self, what: str) -> None:
        """占用一次 API 调用配额；同时检查总时长。"""
        self._check_time()
        if self.api_calls >= self.limits.max_api_calls:
            raise BudgetExceeded(f"API 调用超限（max_api_calls={self.limits.max_api_calls}），停止：{what}")
        self.api_calls += 1

    def consume_deep_extract(self, what: str) -> None:
        """占用一次深抽配额（深抽最贵，单独限）。"""
        if self.deep_extracts >= self.limits.max_deep_extracts:
            raise BudgetExceeded(f"深抽超限（max_deep_extracts={self.limits.max_deep_extracts}）：{what}")
        self.deep_extracts += 1

    def keep_candidate(self, what: str) -> None:
        """占用一个候选保留配额；超限抛 BudgetExceeded。"""
        if self.candidates_kept >= self.limits.max_candidates:
            raise BudgetExceeded(f"候选数超限（max_candidates={self.limits.max_candidates}）：{what}")
        self.candidates_kept += 1

    def check_time(self) -> None:
        """检查总时长（公开入口；超限抛 BudgetExceeded）。"""
        self._check_time()

    def _check_time(self) -> None:
        """检查总时长；超了抛 BudgetExceeded。"""
        elapsed = self._clock() - self._started
        if elapsed > self.limits.max_seconds:
            raise BudgetExceeded(f"时长超限（max_seconds={self.limits.max_seconds}s，已用 {elapsed:.1f}s）")

    def elapsed_seconds(self) -> float:
        """已用时长（秒）。"""
        return self._clock() - self._started

    def to_dict(self) -> dict[str, Any]:
        """消耗记录（写进报告，验收时对着看）。"""
        return {
            "limits": self.limits.to_dict(),
            "used": {
                "sources": self.sources_used,
                "api_calls": self.api_calls,
                "deep_extracts": self.deep_extracts,
                "candidates": self.candidates_kept,
                "elapsed_seconds": round(self.elapsed_seconds(), 2),
            },
        }
