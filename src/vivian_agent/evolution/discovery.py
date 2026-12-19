"""
发现层：多源并行扫描 + 廉价初筛 + 深抽（走 contents API，不用 raw）。

所属层：领域层（evolution）。
上游调用者：cli「evolution discover」、tests_ours。
下游依赖：budget.py（硬上限）、candidates.py（归一化/初筛）、
          requests（Raven 的依赖里已有），以及网络（api.github.com / registry.npmjs.org 等）。

设计要点（证据与原因都写进 docs/m4-verification.md）：
  1. 每个源先 consume_source；每次 HTTP 先 consume_api_call ⇒ 预算超了就停，绝不做扫到完为止；
  2. GitHub 没 token 时读 /rate_limit，剩余额度低于保留量就**自动降级为浅扫**（少查询、不深抽）；
     有 token 时带 Authorization（5000/h）—— 代码位置见 _github_headers；
  3. 深抽只对通过初筛的少数候选，且**只走 contents API**（/repos/{o}/{r}/contents/README.md，base64），
     代码里不出现 raw.githubusercontent.com（本机实测该域名超时）；
  4. 全程只读数据：不 subprocess、不 eval、不 import 任何第三方代码。
"""

from __future__ import annotations

from vivian_agent.shared.failures import failure_message

import base64
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from vivian_agent.evolution.budget import BudgetExceeded, BudgetLimits, BudgetTracker
from vivian_agent.evolution.candidates import (
    Candidate,
    cheap_screen,
    dedupe,
    make_candidate,
    write_report,
)

from vivian_agent.evolution.discovery_http import (
    ARXIV_API,
    GITHUB_API,
    GITHUB_RESERVE,
    HF_API,
    NPM_API,
    _github_headers,
    _http_get,
    github_rate_remaining,
)


def _utc_now() -> str:
    """当前 UTC 时间串（写进报告的 started/finished，作为"什么时候发现的"证据）。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _adapter_github(token: str | None, tracker: BudgetTracker, limits: BudgetLimits, *, shallow: bool, http_get=_http_get) -> list[dict[str, Any]]:
    """
    GitHub Search 适配器：按 topic 搜仓库，按 star 排序。

    参数：
        token: 可选 token。
        tracker: 预算记账器。
        limits: 预算上限（max_seconds 等）。
        shallow: True = 降级模式（只发 1 个查询、不深抽）。

    返回：
        统一形状的原始条目列表。

    为什么按 topic 而不是按关键词乱搜：
        topic（ai-agent / agent-framework / llm-agent / skill）是仓库自己打的标签，
        噪声比全文搜索小得多；按 star 排序保证优先看到真正在用的项目。
    """
    topics = ["ai-agent", "agent-framework", "llm-agent", "skill"]
    if shallow:
        topics = topics[:1]
    entries: list[dict[str, Any]] = []
    failures: list[str] = []
    for topic in topics:
        tracker.check_time()  # 时长超限直接抛，由 discover 记为 stopped_by_budget
        query = f"topic:{topic}"
        url = f"{GITHUB_API}/search/repositories?q={query}&sort=stars&order=desc&per_page=5"
        status, body = http_get(url, tracker, headers=_github_headers(token))
        if status != 200 or not isinstance(body, dict):
            failures.append(f"{topic}: {body.get('error') if isinstance(body, dict) else status}")
            continue
        for item in body.get("items") or []:
            license_info = (item.get("license") or {}).get("spdx_id") or ""
            entries.append(
                {
                    "name": item.get("full_name") or item.get("name") or "",
                    "url": item.get("html_url") or "",
                    "stars": int(item.get("stargazers_count") or 0),
                    "license": license_info,
                    "updated_at": item.get("pushed_at") or item.get("updated_at") or "",
                    "description": item.get("description") or "",
                    "full_name": item.get("full_name") or "",
                }
            )
    if not entries and failures:
        raise RuntimeError("; ".join(failures[:3]))
    return entries


def _normalize_url(url: str) -> str:
    """把 npm 的 git+https:// 形式规整成 https://（provenance 里要给人点得开的 URL）。"""
    text = str(url or "").strip()
    for prefix in ("git+", "git://", "github:"):
        if text.startswith(prefix):
            text = "https://" + text[len(prefix):] if prefix != "git+" else text[4:]
    return text.replace(".git", "") if text.endswith(".git") else text


def _adapter_npm(tracker: BudgetTracker, http_get=_http_get) -> list[dict[str, Any]]:
    """npm registry search 适配器：用 score.final 折算 heat（npm 没有 star）。"""
    url = f"{NPM_API}?text=agent%20framework&size=8"
    status, body = http_get(url, tracker)
    if status != 200 or not isinstance(body, dict):
        return []
    entries = []
    for obj in body.get("objects") or []:
        package = obj.get("package") or {}
        score = obj.get("score") or {}
        entries.append(
            {
                "name": package.get("name") or "",
                "url": _normalize_url((package.get("links") or {}).get("repository") or (package.get("links") or {}).get("npm") or ""),
                "heat": int(float(score.get("final") or 0) * 100),
                "license": package.get("license") or "",
                "updated_at": package.get("date") or "",
                "description": package.get("description") or "",
            }
        )
    return entries


def _adapter_huggingface(tracker: BudgetTracker, http_get=_http_get) -> list[dict[str, Any]]:
    """HuggingFace 模型/项目适配器：用 downloads 折算 heat。"""
    url = f"{HF_API}?search=agent&sort=downloads&direction=-1&limit=8"
    status, body = http_get(url, tracker)
    if status != 200 or not isinstance(body, list):
        return []
    entries = []
    for item in body:
        model_id = str(item.get("modelId") or item.get("id") or "")
        entries.append(
            {
                "name": model_id,
                "url": f"https://huggingface.co/{model_id}" if model_id else "",
                "heat": int(item.get("downloads") or 0) // 100,
                "license": str(item.get("license") or ""),
                "updated_at": str(item.get("lastModified") or ""),
                "description": str(item.get("pipeline_tag") or ""),
            }
        )
    return entries


def _adapter_arxiv(tracker: BudgetTracker, http_get=_http_get) -> list[dict[str, Any]]:
    """arxiv 适配器：只取标题/摘要做线索（没有仓库，通常会在初筛被判"不可执行"）。"""
    url = f"{ARXIV_API}?search_query=all:%22agent%20framework%22&start=0&max_results=5"
    status, body = http_get(url, tracker)
    if status != 200 or not isinstance(body, dict):
        return []
    text = str(body.get("text") or "")
    entries = []
    for block in text.split("<entry>")[1:]:
        start = block.find("<id>")
        end = block.find("</id>")
        url_value = block[start + 4:end].strip() if start >= 0 and end > start else ""
        title_start = block.find("<title>")
        title_end = block.find("</title>")
        title = block[title_start + 7:title_end].strip() if title_start >= 0 and title_end > title_start else ""
        entries.append({"name": title[:120], "url": url_value, "description": "arxiv paper"})
    return entries


def deep_extract_github_readme(
    full_name: str,
    token: str | None,
    tracker: BudgetTracker,
    *, http_get=_http_get,
) -> str:
    """
    深抽一个仓库的 README：**只走 contents API**（base64 解码），不碰 raw.githubusercontent.com。

    参数：
        full_name: owner/repo。
        token: 可选 token。
        tracker: 预算记账器（深抽要单独 consume_deep_extract）。

    返回：
        README 文本片段（最多 4000 字符）；失败返回空串。

    为什么不用 raw：
        本机实测 raw.githubusercontent.com 超时（05 §8.2），而 contents API 可达且自带 base64。
    """
    if not full_name:
        return ""
    tracker.consume_deep_extract(full_name)
    url = f"{GITHUB_API}/repos/{full_name}/contents/README.md"  # ← contents API（验收项）
    status, body = http_get(url, tracker, headers=_github_headers(token))
    if status != 200 or not isinstance(body, dict):
        return ""
    content = body.get("content")
    if not isinstance(content, str):
        return ""
    try:
        decoded = base64.b64decode(content).decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - 解码失败当没抽到
        return ""
    return decoded[:4000]


def discover(
    limits: BudgetLimits,
    *,
    out_dir: Path,
    config: dict[str, Any] | None = None,
    http_get: Callable[..., tuple[int, Any]] = _http_get,
) -> dict[str, Any]:
    """
    跑一轮完整发现：多源扫描 → 归一化/去重 → 廉价初筛 → 深抽 → 写 candidates.json。

    参数：
        limits: 预算上限（硬约束）。
        out_dir: 输出目录（写 candidates.json）。
        config: 可选配置（enabled_sources / github_token / known_urls）。
        http_get: 可注入的 HTTP 函数（测试用假网络，不真的联网）。

    返回：
        报告字典（含 started/finished、预算消耗、候选、错误、是否被预算截停）。

    异常：
        不向外抛预算异常：被预算截停时记 stopped_by_budget=true 并正常返回。
    """
    cfg = config or {}
    token = str(cfg.get("github_token") or os.environ.get("GITHUB_TOKEN") or "") or None
    enabled = list(cfg.get("enabled_sources") or ["github", "npm", "huggingface", "arxiv"])
    known = {str(url) for url in (cfg.get("known_urls") or [])}

    started = _utc_now()
    tracker = BudgetTracker(limits)
    errors: list[dict[str, Any]] = []
    raw_by_source, stopped_by_budget, shallow = _collect_sources(
        enabled, token, tracker, limits, errors, http_get
    )

    # 归一化 + 去重 + 廉价初筛
    candidates, deep_done, kept, exhausted = _screen_candidates(
        raw_by_source, known, limits, token, tracker, errors, http_get
    )
    stopped_by_budget = stopped_by_budget or exhausted

    report = {
        "summary": "M4 discovery run",
        "started_at": started,
        "finished_at": _utc_now(),
        "shallow_mode": shallow,
        "github_token_used": bool(token),
        "stopped_by_budget": stopped_by_budget,
        "budget": tracker.to_dict(),
        "sources": {name: len(entries) for name, entries in raw_by_source.items()},
        "sources_skipped": [name for name in enabled if name not in raw_by_source],
        "deep_extracted": deep_done,
        "errors": errors,
        "candidates": [c.to_dict() for c in candidates],
        "accepted_count": len(kept),
    }
    write_report(out_dir / "candidates.json", report)
    return report


def _collect_sources(enabled, token, tracker, limits, errors, http_get):
    raw_by_source: dict[str, list[dict[str, Any]]] = {}
    stopped_by_budget = False
    shallow = False

    # GitHub：先看剩余额度，没 token 且余额低 ⇒ 浅扫（宁可少扫，不许超限）
    if "github" in enabled:
        try:
            remaining = github_rate_remaining(token, tracker, http_get=http_get)
            shallow = token is None and remaining is not None and remaining <= GITHUB_RESERVE
        except BudgetExceeded:
            stopped_by_budget = True
            shallow = True

    adapters: list[tuple[str, Callable[[], list[dict[str, Any]]]]] = []
    if "github" in enabled:
        adapters.append(("github", lambda: _adapter_github(token, tracker, limits, shallow=shallow, http_get=http_get)))
    if "npm" in enabled:
        adapters.append(("npm", lambda: _adapter_npm(tracker, http_get=http_get)))
    if "huggingface" in enabled:
        adapters.append(("huggingface", lambda: _adapter_huggingface(tracker, http_get=http_get)))
    if "arxiv" in enabled:
        adapters.append(("arxiv", lambda: _adapter_arxiv(tracker, http_get=http_get)))

    for name, adapter in adapters:
        if stopped_by_budget:
            break
        try:
            tracker.consume_source(name)
        except BudgetExceeded as error:
            errors.append({"source": name, "error": str(error)})
            stopped_by_budget = True
            break
        try:
            raw_by_source[name] = adapter()
        except BudgetExceeded as error:
            errors.append({"source": name, "error": str(error)})
            stopped_by_budget = True
        except Exception as error:  # noqa: BLE001 - 单源失败降级，不拖垮整轮
            errors.append({"source": name, "error": failure_message("discovery", error)})
    return raw_by_source, stopped_by_budget, shallow


def _screen_candidates(raw_by_source, known, limits, token, tracker, errors, http_get):
    stopped_by_budget = False
    candidates: list[Candidate] = []
    for source, entries in raw_by_source.items():
        for raw in entries:
            candidates.append(make_candidate(source, raw))
    candidates = dedupe(candidates)
    for item in candidates:
        cheap_screen(item, limits=limits, known_urls=known)

    # 深抽：只对通过初筛、按 score 排序的前 N 个，且只走 contents API
    accepted = sorted([c for c in candidates if c.accepted], key=lambda c: c.score, reverse=True)
    deep_done: list[str] = []
    for item in accepted:
        if item.source != "github":
            continue
        try:
            readme = deep_extract_github_readme(str(item.provenance.get("full_name") or ""), token, tracker, http_get=http_get)
        except BudgetExceeded as error:
            errors.append({"source": "github.deep", "error": str(error)})
            stopped_by_budget = True
            break
        if readme:
            item.readme_excerpt = readme[:600].replace("\n", " ")
            deep_done.append(item.candidate_id)

    kept = [c for c in candidates if c.accepted]
    for item in kept:
        try:
            tracker.keep_candidate(item.name)
        except BudgetExceeded as error:
            errors.append({"source": "candidates", "error": str(error)})
            stopped_by_budget = True
            break
    return candidates, deep_done, kept, stopped_by_budget
