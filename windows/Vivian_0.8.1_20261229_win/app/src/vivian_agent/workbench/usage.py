"""
状态栏真实指标：读 RAVEN_HOME/telemetry 的 usage-*.jsonl + 宿主 /health。

所属层：应用层（workbench.usage，只被 service.py 调）。
上游调用者：vivian_agent/service.py 的 usage()。
下游依赖：标准库（不依赖 raven 的运行时对象，读的是它**已经写下的真实账本**）。

为什么读 telemetry 而不是自己造计数器：
  raven 的 UsageTracker 每次 LLM 调用都会追加一行 JSONL（含 token / 缓存 token / 模型）。
  这是现成的、可核对的真实数据；自己再记一份就会变成"第二真相"（R3.3 的同类问题）。
"""

from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_CONTEXT_WINDOW = 131072


def _raven_home(workspace: Path) -> Path:
    """找 RAVEN_HOME：环境变量优先，否则用工作副本自己的 .raven-home。"""
    env = os.environ.get("RAVEN_HOME")
    if env and Path(env).is_dir():
        return Path(env)
    return Path(workspace) / "raven" / ".raven-home"


def _read_rows(directory: Path) -> list[dict[str, Any]]:
    """读最近两天的 usage-*.jsonl（今天为主，跨零点也能接上）。"""
    rows: list[dict[str, Any]] = []
    today = datetime.now(timezone.utc).date()
    for delta in (0, -1):
        file = directory / f"usage-{(today + timedelta(days=delta)).isoformat()}.jsonl"
        if not file.is_file():
            continue
        for line in file.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict) and item.get("ts"):
                rows.append(item)
    rows.sort(key=lambda item: str(item.get("ts")))
    return rows


def _token(value: Any) -> int:
    """把 token 字段转成 int（None / 非法都算 0，但不把 0 当"未知"来误导图表）。"""
    try:
        return int(value) if value is not None else 0
    except (TypeError, ValueError):
        return 0


def _context_window(model: str) -> int:
    """模型上下文窗口：优先问 raven 的 rates 表，问不到用 128k 兜底并标注 approx。"""
    try:
        from raven.providers.rates import DEFAULT_CONTEXT_WINDOW_TOKENS, resolve_context_window

        if model:
            value = resolve_context_window(model)
            if value:
                return int(value)
        return int(DEFAULT_CONTEXT_WINDOW_TOKENS)
    except Exception:  # noqa: BLE001 - 指标面板不许因为查表失败而崩
        return DEFAULT_CONTEXT_WINDOW


def _host_health(host_url: str) -> dict[str, Any]:
    """读宿主 /health（失败返回 ok:false，不抛）。"""
    try:
        with urllib.request.urlopen(f"{host_url}/health", timeout=3) as response:
            data = json.loads(response.read().decode("utf-8"))
            return data if isinstance(data, dict) else {"ok": False}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}


def usage_snapshot(workspace: Path, host_url: str) -> dict[str, Any]:
    """
    组装状态栏三段所需的真实指标。

    返回：
        {ok, turns, steps, tok_per_s, cumulative_tokens, cache_hit_rate,
         context_ratio, context_window, sources:{...}, host_ok}
    """
    workspace = Path(workspace)
    directory = _raven_home(workspace) / "telemetry"
    rows = _read_rows(directory)
    llm_rows = [row for row in rows if row.get("_type") != "tool_call"]
    tool_rows = [row for row in rows if row.get("_type") == "tool_call"]
    input_tokens = sum(_token(row.get("input_tokens")) for row in llm_rows)
    output_tokens = sum(_token(row.get("output_tokens")) for row in llm_rows)
    cache_read = sum(_token(row.get("cache_read_tokens")) for row in llm_rows)
    cache_write = sum(_token(row.get("cache_write_tokens")) for row in llm_rows)
    cache_base = input_tokens + cache_read + cache_write
    last = llm_rows[-1] if llm_rows else {}
    context_tokens = _token(last.get("input_tokens")) + _token(last.get("cache_read_tokens")) + _token(last.get("cache_write_tokens"))
    window = _context_window(str(last.get("model") or ""))
    host = _host_health(host_url)
    last_turn = host.get("last_turn") or {}
    return {
        "ok": True,
        "turns": int(host.get("turns_served") or 0),
        "steps": int(host.get("total_steps") or len(tool_rows)),
        "tok_per_s": last_turn.get("tok_per_s"),
        "cumulative_tokens": input_tokens + output_tokens + cache_read + cache_write,
        "cache_hit_rate": round(100 * cache_read / cache_base, 1) if cache_base else None,
        "context_ratio": round(100 * context_tokens / window, 1) if window else None,
        "context_window": window,
        "context_tokens": context_tokens,
        "last_turn": last_turn,
        "telemetry_rows": len(llm_rows),
        "tool_rows": len(tool_rows),
        "sources": {
            "tokens": f"RAVEN_HOME/telemetry ({len(llm_rows)} 行真实调用)",
            "turns": "host /health turns_served",
            "tok_per_s": "host /health last_turn",
            "context": f"最后一行 token / context_window {window}",
        },
        "host_ok": bool(host.get("ok")),
        "host_error": host.get("error") or "",
        "now": datetime.now(timezone.utc).isoformat(),
    }
