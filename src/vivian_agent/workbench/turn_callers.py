"""
对宿主 /turn 的两种调用器：真实宿主（生产）与离线演练桩（不花钱的证据用）。

所属层：领域层（workbench）。
上游调用者：flows.py（串行链路）、note_runs.py（单笔记回合）。
下游依赖：runtime_host 的 /turn 契约（R5.3）；标准库 urllib。

为什么把「调用器」单独成文件：
  flows.py 已经负责"规划/预算/记账/急停"；把 HTTP 细节挪出来，
  既守住单文件 <=400 行（CODE-STANDARD R1），也让测试可以注入假宿主。
"""

from __future__ import annotations

import json
import time
import urllib.request
from typing import Any, Callable

# 调用器签名：(输入文本, 会话 id, 模型 id, provider)。后两个空串 = 跟随宿主默认模型。
# M9 阶段 3 起每个笔记可以有自己的模型，所以模型随每次调用传下去，而不是塞进全局配置。
TurnCaller = Callable[[str, str, str, str], dict[str, Any]]


def _host_turn(host_url: str, text: str, session_id: str, model: str = "", provider: str = "") -> dict[str, Any]:
    """
    通过宿主 /turn 执行一次真实回合（R5.3）；失败返回 ok:false 而不抛。

    参数：
        host_url: 宿主控制口地址（默认 18893）。
        text: 本次输入。
        session_id: 会话 id（宿主的"每会话模型绑定"就绑在它上面）。
        model/provider: 这个笔记选的模型；空串表示用宿主默认（不覆盖）。
    """
    payload: dict[str, Any] = {"text": text, "session_id": session_id, "timeout_s": 180}
    if model:
        payload["model"] = model
        payload["provider"] = provider
    request = urllib.request.Request(
        f"{host_url}/turn",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=200) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as error:  # noqa: BLE001 - 统一转成结构化失败
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}
    result = data.get("result") or {}
    return {
        "ok": bool(data.get("ok")),
        "error": data.get("error") or "",
        "text": str(result.get("text") or data.get("text") or ""),
        "usage": result.get("usage") or data.get("usage") or {},
        "elapsed_ms": int(result.get("elapsed_ms") or data.get("elapsed_ms") or 0),
        "generation": data.get("generation") or result.get("generation"),
    }


def _stub_turn(text: str, session_id: str, model: str = "", provider: str = "") -> dict[str, Any]:
    """离线演练桩：不调用模型、不花钱，只验证"串行链路/记账/急停"的编排逻辑。

    为什么允许它存在：M7 验收需要一条不需要真实花费的端到端证据；
    运行记录会打上 simulated=true，报告里也明确标注（不冒充真实模型输出）。
    """
    started = time.monotonic()
    label = f"{provider}/{model}" if (provider or model) else "宿主默认"
    output = (
        f"[离线演练 · 模型 {label}] 已收到上游输入 {len(text)} 字；"
        f"本跳摘要：{text.strip().splitlines()[0][:80] if text.strip() else '(空)'}"
    )
    elapsed = int((time.monotonic() - started) * 1000) + 5
    input_tokens = max(1, len(text) // 4)
    return {
        "ok": True,
        "text": output,
        "usage": {"input_tokens": input_tokens, "output_tokens": 64, "cache_read_tokens": 0, "cache_write_tokens": 0, "cost_usd": None},
        "elapsed_ms": elapsed,
        "generation": 0,
    }
