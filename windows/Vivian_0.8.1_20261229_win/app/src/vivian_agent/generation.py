"""
"一代运行时"的构造与会话级模型绑定：宿主进程里唯一碰 raven 配置/装配的地方。

所属层：领域层（宿主执行位置，U2 §D3）。
上游调用者：runtime_host.py（启动时构造第一代、/swap 时构造新一代、/turn 前绑会话模型）。
下游依赖：raven.core.config_stack / providers.factory / provider_stack / runtime；
          shared.errors.FusionError。

为什么从 runtime_host.py 拆出来（CODE-STANDARD R1，单文件 <= 400 行）：
  runtime_host 的职责是"活进程 + 控制口 HTTP + 替换语义"；"怎么装配一代"是另一件事。
  拆开后两边都能一眼读完，且模型绑定逻辑可以脱离 HTTP 单独测试。

安全边界（U2 §3）：
  版本配置（脱敏）与 home 密钥（apiKey）在这里合并；合并结果只落临时文件，用完立刻删，
  绝不外传、绝不写进版本库（换版本不能换掉用户的 key）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from vivian_agent.shared.errors import FusionError


class HostError(FusionError):
    """宿主侧错误（构建失败 / 端口被占 / 版本配置不可用）。"""


class HostBusy(HostError):
    """在途回合在超时内没有归零 ⇒ 拒绝本次替换（M4.5 drain 语义，调用方应重试）。"""


def merge_config(versioned: dict[str, Any], secrets: dict[str, Any]) -> dict[str, Any]:
    """
    合并"版本身份"与"当前 home 的密钥"：脱敏配置 ← 版本，apiKey ← home。

    参数：
        versioned: 版本里的 config.versioned.json（**不含 apiKey**）。
        secrets: 当前 RAVEN_HOME/config.json（含明文 apiKey）。

    返回：
        完整配置字典（可直接落成临时配置文件给 load_runtime_config 读）。

    为什么这样合并（U2 §3）：
        换版本不能换掉用户的 key；版本库被泄露也不能含凭据。
    """
    merged = json.loads(json.dumps(versioned))  # 深拷贝，别改调用方的对象
    providers = merged.setdefault("providers", {})
    for name, secret in (secrets.get("providers") or {}).items():
        target = providers.setdefault(name, {})
        if secret.get("apiKey"):
            target.setdefault("apiKey", secret["apiKey"])
    merged.setdefault("agents", secrets.get("agents") or {})
    return merged


def build_generation(config_path: Path, ec_config: Any, *, provider_config_path: Path) -> dict[str, Any]:
    """
    从一份合并后的配置构造"一代"（provider → router → build_runtime）。

    参数：
        config_path: 合并后的完整配置路径（含 apiKey，只在宿主进程内用，别外传）。
        ec_config: Raven 的额外配置树（load_raven_config 的产物）。
        provider_config_path: 供 make_resolving_provider 的配置来源（同一份路径）。

    返回：
        {config, provider, router, runtime}。

    异常：
        HostError: 构造失败（由 /swap 捕获并 abort）。
    """
    from raven.config.paths import get_config_path
    from raven.core.config_stack import load_runtime_config
    from raven.core.provider_stack import build_model_routing
    from raven.core.runtime import build_runtime
    from raven.providers.factory import make_resolving_provider

    try:
        config = load_runtime_config(str(config_path), home=get_config_path().parent)
        provider = make_resolving_provider(
            config,
            config_supplier=lambda: load_runtime_config(str(provider_config_path), home=get_config_path().parent),
            allow_unconfigured=True,
        )
        router, provider = build_model_routing(config, provider)
        runtime = build_runtime(config, ec_config, provider=provider, router=router)
    except Exception as error:  # noqa: BLE001 - 统一转成宿主错误，交给调用方 abort
        raise HostError(f"{type(error).__name__}: {error}") from error
    return {"config": config, "provider": provider, "router": router, "runtime": runtime}


def bind_session_model(agent_loop: Any, session_id: str, model: str, provider: str = "") -> dict[str, Any]:
    """
    把一个会话切到指定 provider/model（Raven 自己的 session binding，不改全局默认）。

    参数：
        agent_loop: 当前代的 AgentLoop（有 provider_pool / set_session_binding / session_model）。
        session_id: 会话 id（M9 里一个笔记一个会话：wb:<note_id> 或 note:<note_id>）。
        model: 模型 id（空串 = 跟随宿主默认，直接跳过）。
        provider: provider slug（与 model 成对；Raven 要求它来定位用哪家的凭据）。

    返回：
        {ok, session_id, model, provider, previous}；失败 {ok:false, error}。

    为什么在宿主里做（而不是在 18700 服务里拼配置）：
        活着的 AgentLoop 只有宿主进程持有（U2 §1 D3）；换模型必须落到那个 loop 上，
        否则下一个回合仍旧用旧 binding。这里只动"会话绑定"，不动 agents.defaults，
        所以一个笔记切模型不会影响别的笔记，也不需要重启宿主。
    """
    if not model:
        return {"ok": True, "session_id": session_id, "skipped": True, "reason": "model 为空（跟随宿主默认）"}
    pool = getattr(agent_loop, "provider_pool", None)
    if pool is None:
        return {"ok": False, "error": "当前 runtime 没有 provider_pool，无法按会话切模型"}
    try:
        binding = pool.bind(model, provider or None)
    except Exception as error:  # noqa: BLE001 - 凭据/配置问题统一结构化返回
        return {"ok": False, "error": f"构建 provider 失败: {type(error).__name__}: {error}"}
    try:
        previous = agent_loop.session_model(session_id)
    except Exception:  # noqa: BLE001 - 读不到旧值不影响切换
        previous = ""
    try:
        agent_loop.set_session_binding(session_id, binding)
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "error": f"绑定会话失败: {type(error).__name__}: {error}"}
    return {"ok": True, "session_id": session_id, "model": model, "provider": provider, "previous": previous}
