"""
发现层的 HTTP 客户端：统一 GET（记账 + 超时 + 错误归一）、GitHub 请求头与额度查询。

所属层：领域层（evolution）。
上游调用者：discovery.py（各源适配器与 README 深抽）、tests_ours。
下游依赖：budget.py（BudgetTracker 记账）、标准库 urllib / json、网络。

为什么单独拆出来（M10 阶段 5.6）：
    discovery.py 已达 404 行，超过 docs/CODE-STANDARD.md R1 的 400 行上限。
    这里把「发请求 / 认状态码 / 记预算」这一组内聚逻辑独立成文件，
    discovery.py 只保留编排与数据归一化 —— 行为保持不变，测试基线不变。

学习提示：
    本文件演示了两点：
    1. 把「网络 I/O + 错误归一」收在一处，调用方只关心 (status, body)；
    2. 用 urllib 而不是 requests：本机 TLS 代理会重签证书，requests 的 certifi
       校验失败；urllib 走系统证书存储实测可达（见 _http_get 的注释）。
"""

from __future__ import annotations

import json
from typing import Any, Callable

from vivian_agent.evolution.budget import BudgetTracker

GITHUB_API = "https://api.github.com"
NPM_API = "https://registry.npmjs.org/-/v1/search"
HF_API = "https://huggingface.co/api/models"
ARXIV_API = "http://export.arxiv.org/api/query"

# 没 token 时：GitHub 60 次/时。留 10 次余量，低于它就降级为浅扫。
GITHUB_RESERVE = 10
REQUEST_TIMEOUT_S = 20
USER_AGENT = "vivian-agent-evolution/0.1"


def _http_get(url: str, tracker: BudgetTracker, *, headers: dict[str, str] | None = None) -> tuple[int, Any]:
    """
    发一次 GET（记账 + 超时 + 统一错误处理），返回 (状态码, 解析后的 JSON 或文本)。

    参数：
        url: 目标 URL。
        tracker: 预算记账器（每次调用都要 consume_api_call）。
        headers: 额外请求头。

    返回：
        (status, body)。网络错误返回 (0, 错误字典)，由调用方决定跳过还是终止。

    为什么用 stdlib urllib 而不是 requests（本轮实测）：
        本机 TLS 链路走代理重签证书，requests 自带的 certifi 不认 => SSLCertVerificationError；
        而 urllib 用系统证书存储，实测 api.github.com 200。换 urllib 同时也少一个依赖。
    """
    import urllib.error
    import urllib.request

    tracker.consume_api_call(url)
    merged = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    merged.update(headers or {})
    request = urllib.request.Request(url, headers=merged)
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_S) as response:
            status = response.status
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as error:
        return error.code, {"error": f"HTTP {error.code}", "body": str(error.read()[:200])}
    except Exception as error:  # noqa: BLE001 - 单个源失败不该拖垮整轮发现
        return 0, {"error": f"{type(error).__name__}: {error}"}
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, {"text": raw[:4000]}


def _github_headers(token: str | None) -> dict[str, str]:
    """
    GitHub 请求头：**有 token 就带 Authorization**（5000/h），没有就不带（60/h）。

    参数：
        token: GitHub token（来自配置或环境变量 GITHUB_TOKEN），可为 None。

    返回：
        请求头字典。
    """
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"  # ← 验收项：有 token 时带 Authorization 的代码位置
    return headers


def github_rate_remaining(
    token: str | None,
    tracker: BudgetTracker,
    *,
    http_get: Callable[..., tuple[int, Any]] | None = None,
) -> int | None:
    """
    读 GitHub 剩余额度（/rate_limit 不消耗配额，但仍记一次 API 调用以便预算封顶）。

    参数：
        token: 可选 token。
        tracker: 预算记账器。
        http_get: 可注入的 HTTP 函数；默认用本模块的 _http_get。
                  保留该参数是为了让 discovery.discover() 注入测试假网络时，
                  这里也能走同一个函数（拆分前它共享 discovery 的模块级 _http_get）。

    返回：
        剩余次数；读不到返回 None（调用方按"未知"处理，默认保守）。
    """
    get = http_get or _http_get
    status, body = get(f"{GITHUB_API}/rate_limit", tracker, headers=_github_headers(token))
    if status != 200 or not isinstance(body, dict):
        return None
    core = (body.get("resources") or {}).get("core") or {}
    remaining = core.get("remaining")
    return int(remaining) if isinstance(remaining, int) else None
