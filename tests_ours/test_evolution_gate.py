"""
测试：评估门禁（>= 亲本）与发现层的降级/限流/深抽路径。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from vivian_agent.evolution import discovery, evaluate
from vivian_agent.evolution.budget import BudgetLimits


# ---------- 门禁：必须是 >=（相等也通过），且不允许回退 ----------

def test_gate_passes_when_candidate_equals_parent() -> None:
    """候选与亲本相等也必须通过（证明判的是 >=，不是 >）。"""
    metrics = {"checks": {"a": True, "b": True}, "passed": 2, "total": 2}
    gate = evaluate.compare(metrics, metrics)
    assert gate["passed"] is True
    assert gate["parent_passed"] == gate["candidate_passed"] == 2


def test_gate_rejects_when_candidate_worse() -> None:
    """候选比亲本差 ⇒ 拒绝。"""
    parent = {"checks": {"a": True, "b": True}, "passed": 2, "total": 2}
    candidate = {"checks": {"a": True, "b": False}, "passed": 1, "total": 2}
    gate = evaluate.compare(parent, candidate)
    assert gate["passed"] is False
    assert "rollback-precise" not in json.dumps(gate)  # 只报真实回退项
    assert gate["candidate_passed"] < gate["parent_passed"]


def test_gate_reports_regressions() -> None:
    """总数达标但个别检查回退时，必须把回退项列出来。"""
    parent = {"checks": {"a": True, "b": False, "c": True}, "passed": 2, "total": 3}
    candidate = {"checks": {"a": False, "b": False, "c": True, "d": True}, "passed": 2, "total": 4}
    gate = evaluate.compare(parent, candidate)
    assert gate["passed"] is True and gate["regressions"] == ["a"]


def test_gate_fails_when_metrics_missing() -> None:
    """一侧没跑起来 ⇒ 不能判通过（fail-closed）。"""
    gate = evaluate.compare(None, {"checks": {}, "passed": 0, "total": 0})
    assert gate["passed"] is False


# ---------- 发现层：限流降级 / token 头 / 深抽走 contents API ----------

class FakeHttp:
    """假 HTTP：记录调用与请求头，按 URL 返回预设响应（测试绝不真的联网）。"""

    def __init__(self, *, remaining: int = 60) -> None:
        self.calls: list[dict[str, Any]] = []
        self.remaining = remaining

    def __call__(self, url: str, tracker: Any, *, headers: dict[str, str] | None = None) -> tuple[int, Any]:
        self.calls.append({"url": url, "headers": dict(headers or {})})
        if url.endswith("/rate_limit"):
            return 200, {"resources": {"core": {"remaining": self.remaining}}}
        if "/search/repositories" in url:
            return 200, {
                "items": [
                    {
                        "full_name": "demo/agent-kit",
                        "html_url": "https://github.com/demo/agent-kit",
                        "stargazers_count": 5000,
                        "license": {"spdx_id": "MIT"},
                        "pushed_at": "2026-10-01T00:00:00Z",
                        "description": "an agent framework runtime with tool plugins",
                    }
                ]
            }
        if "/contents/README.md" in url:
            import base64

            return 200, {"content": base64.b64encode(b"# demo agent framework").decode()}
        if "registry.npmjs.org" in url:
            return 200, {"objects": []}
        return 200, []


def test_github_without_token_degrades_to_shallow(tmp_path: Path) -> None:
    """无 token 且剩余额度低于保留量 ⇒ 自动浅扫：只发 1 个搜索查询（验收 4）。"""
    fake = FakeHttp(remaining=3)
    report = discovery.discover(
        BudgetLimits.from_dict({"max_sources": 1, "max_api_calls": 10, "min_stars": 100}),
        out_dir=tmp_path,
        config={"enabled_sources": ["github"], "github_token": ""},
        http_get=fake,
    )
    assert report["shallow_mode"] is True
    searches = [call for call in fake.calls if "/search/repositories" in call["url"]]
    assert len(searches) == 1  # 只扫 1 个 topic


def test_github_with_token_sends_authorization(tmp_path: Path) -> None:
    """有 token 时必须带 Authorization: Bearer（验收 4 的代码位置实测）。"""
    fake = FakeHttp(remaining=5000)
    discovery.discover(
        BudgetLimits.from_dict({"max_sources": 1, "max_api_calls": 10, "min_stars": 100}),
        out_dir=tmp_path,
        config={"enabled_sources": ["github"], "github_token": "demo-token"},
        http_get=fake,
    )
    search = next(call for call in fake.calls if "/search/repositories" in call["url"])
    assert search["headers"].get("Authorization") == "Bearer demo-token"


def test_deep_extract_uses_contents_api_and_never_raw(tmp_path: Path) -> None:
    """深抽必须走 contents API；全程不得出现 raw.githubusercontent.com（验收 5）。"""
    fake = FakeHttp(remaining=5000)
    report = discovery.discover(
        BudgetLimits.from_dict(
            {"max_sources": 1, "max_api_calls": 10, "min_stars": 100, "max_deep_extracts": 1, "max_candidates": 5}
        ),
        out_dir=tmp_path,
        config={"enabled_sources": ["github"], "github_token": "", "known_urls": []},
        http_get=fake,
    )
    assert report["deep_extracted"], "应该至少深抽一个候选"
    contents = [call["url"] for call in fake.calls if "/contents/" in call["url"]]
    assert contents and all("/repos/" in url for url in contents)
    assert not any("raw.githubusercontent.com" in call["url"] for call in fake.calls)
    written = (tmp_path / "candidates.json").read_text(encoding="utf-8")
    assert "raw.githubusercontent.com" not in written.split("readme_excerpt")[0]
