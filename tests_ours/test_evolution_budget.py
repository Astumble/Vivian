"""
测试：预算上限（硬约束）——源数 / API 调用 / 深抽 / 候选 / 时长，超限必须抛。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from vivian_agent.evolution.budget import (
    BudgetExceeded,
    BudgetLimits,
    BudgetTracker,
    load_limits,
)


def test_limits_partial_override_keeps_defaults() -> None:
    """只覆盖一个键时，其它键仍用默认值（配置可以从很小的一份开始）。"""
    limits = BudgetLimits.from_dict({"max_api_calls": 3})
    assert limits.max_api_calls == 3
    assert limits.max_sources == 4  # 默认值


def test_load_limits_from_file_and_missing(tmp_path: Path) -> None:
    """配置文件存在则读它；不存在则用默认值（不报错）。"""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"max_seconds": 5}), encoding="utf-8")
    assert load_limits(path).max_seconds == 5.0
    assert load_limits(tmp_path / "nope.json").max_seconds == 120.0


def test_api_call_cap_stops_hard() -> None:
    """API 调用超限必须抛 BudgetExceeded，而不是静默继续（验收 3）。"""
    tracker = BudgetTracker(BudgetLimits.from_dict({"max_api_calls": 2}))
    tracker.consume_api_call("a")
    tracker.consume_api_call("b")
    with pytest.raises(BudgetExceeded):
        tracker.consume_api_call("c")
    assert tracker.api_calls == 2


def test_source_cap_stops_hard() -> None:
    """源数超限必须抛（验收 3）。"""
    tracker = BudgetTracker(BudgetLimits.from_dict({"max_sources": 1}))
    tracker.consume_source("github")
    with pytest.raises(BudgetExceeded):
        tracker.consume_source("npm")


def test_time_cap_uses_injected_clock() -> None:
    """时长超限用注入时钟验证（不真的等 120 秒）。"""
    now = [0.0]
    tracker = BudgetTracker(BudgetLimits.from_dict({"max_seconds": 10}), clock=lambda: now[0])
    now[0] = 11.0
    with pytest.raises(BudgetExceeded):
        tracker.consume_api_call("late")


def test_deep_extract_and_candidate_caps() -> None:
    """深抽与候选数各有独立上限。"""
    tracker = BudgetTracker(BudgetLimits.from_dict({"max_deep_extracts": 1, "max_candidates": 1}))
    tracker.consume_deep_extract("repo")
    with pytest.raises(BudgetExceeded):
        tracker.consume_deep_extract("repo2")
    tracker.keep_candidate("c1")
    with pytest.raises(BudgetExceeded):
        tracker.keep_candidate("c2")
