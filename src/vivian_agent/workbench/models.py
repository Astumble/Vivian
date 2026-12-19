"""
模型目录：读出"有哪些 provider / 每个 provider 配了哪些模型"，并校验"每笔记切模型"的选择。

所属层：领域层（workbench）。
上游调用者：workbench/api.py（GET /api/providers）、workbench/note_actions.py（切模型校验）。
下游依赖：RAVEN_HOME/config.json（**只读**）、shared.errors。

为什么单独一个文件：
  "provider/model 目录"是跨笔记共用的**只读查询**，和笔记存储/数据流不是一回事；
  同时它是唯一接触 raven 配置的入口，把"什么字段能出站"收敛到一处（CODE-STANDARD R3）。

安全边界（PROMPT-SPEC §3.7，隐私/凭据）：
  - 本文件构造的返回体走**字段白名单**：slug / name / models / has_credential；
  - apiKey / apiKeyList / apiBase / extraHeaders **一律不出现**在返回值里；
  - 测试里有一条断言：整个返回体序列化后不许出现 "apiKey" 或 "sk-"。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

CONFIG_RELATIVE = (".raven-home", "config.json")


def raven_config_path(workspace: Path) -> Path:
    """
    找 raven 的 config.json：优先环境变量 RAVEN_HOME，其次 <workspace>/raven/.raven-home。

    参数：
        workspace: 工作区根（本机是 D:/WarehouseProject/VivianAgent）。

    返回：
        config.json 的路径（**不保证存在**，由调用方检查并给清晰错误）。
    """
    home = os.environ.get("RAVEN_HOME") or ""
    if home:
        return Path(home) / "config.json"
    return Path(workspace) / "raven" / CONFIG_RELATIVE[0] / CONFIG_RELATIVE[1]


def section_has_credential(section: Any) -> bool:
    """
    这个 provider 段里有没有可用凭据（只做结构性判断，不联网、不打印值）。

    为什么不用 raven 的 credential_status：那会引入一条较重的导入链，且本项目的
    主用 provider 都是"config.json 里有 apiKey"这一种形态；OAuth token 文件形态
    只按"没有凭据"处理（已知限制写进 m9-verification.md），比"猜成可用"更安全（fail-closed）。
    """
    if not isinstance(section, dict):
        return False
    if str(section.get("apiKey") or "").strip():
        return True
    keys = section.get("apiKeyList")
    return isinstance(keys, list) and any(str(item).strip() for item in keys)


def provider_catalog(workspace: Path) -> dict[str, Any]:
    """
    读 raven 配置，返回**不含密钥**的 provider/model 目录。

    参数：
        workspace: 工作区根。

    返回：
        {ok, providers:[{slug,name,has_credential,models}], default:{provider,model}, source}
        失败时 {ok:False, error}（前端照常渲染错误态，不白屏）。
    """
    path = raven_config_path(workspace)
    empty = {"providers": [], "default": {"provider": "", "model": ""}}
    if not path.is_file():
        return {"ok": False, "error": f"找不到 raven 配置: {path}", **empty}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return {"ok": False, "error": f"raven 配置读不出来: {type(error).__name__}: {error}", **empty}
    if not isinstance(raw, dict):
        return {"ok": False, "error": "raven 配置顶层必须是对象", **empty}
    providers_raw = raw.get("providers") if isinstance(raw.get("providers"), dict) else {}
    agents = raw.get("agents") if isinstance(raw.get("agents"), dict) else {}
    defaults = agents.get("defaults") if isinstance(agents.get("defaults"), dict) else {}
    providers: list[dict[str, Any]] = []
    for slug, section in providers_raw.items():
        if not isinstance(section, dict):
            continue
        models = [str(item) for item in section.get("models") or [] if str(item).strip()]
        providers.append(
            {
                "slug": str(slug),
                "name": str(section.get("name") or slug),
                "has_credential": section_has_credential(section),
                "models": models,
            }
        )
    providers.sort(key=lambda item: item["slug"])
    return {
        "ok": True,
        "providers": providers,
        "default": {
            "provider": str(defaults.get("provider") or ""),
            "model": str(defaults.get("model") or ""),
        },
        "source": str(path),
    }


def resolve_selection(catalog: dict[str, Any], provider: Any, model: Any) -> dict[str, Any]:
    """
    校验一次"每笔记模型"选择。

    参数：
        catalog: provider_catalog() 的返回值。
        provider: 用户选的 provider slug（空串 = 跟随默认）。
        model: 用户选的模型 id（空串 = 跟随默认）。

    返回：
        {ok:True, provider, model}（空=跟随默认）或 {ok:False, error}。

    规则（fail-closed）：
        1. 两个都空 = 跟随默认，合法；
        2. 只给一个 = 非法（记不清是哪家的模型时宁可不切）；
        3. provider 必须在目录里、model 必须在它的 models 列表里、且该 provider 有凭据。
    """
    provider_text = str(provider or "").strip()
    model_text = str(model or "").strip()
    if not provider_text and not model_text:
        return {"ok": True, "provider": "", "model": ""}
    if not provider_text or not model_text:
        return {"ok": False, "error": "provider 和 model 必须同时给出（或都留空 = 跟随默认）"}
    if not catalog.get("ok"):
        return {"ok": False, "error": "模型目录不可用：" + str(catalog.get("error") or "")}
    row = next((item for item in catalog.get("providers") or [] if item["slug"] == provider_text), None)
    if row is None:
        return {"ok": False, "error": f"没有这个 provider: {provider_text}"}
    if model_text not in (row.get("models") or []):
        available = "、".join(row.get("models") or []) or "（空）"
        return {"ok": False, "error": f"{provider_text} 没有配置模型 {model_text}；可选：{available}"}
    if not row.get("has_credential"):
        return {"ok": False, "error": f"{provider_text} 没有可用凭据（config.json 里没有 apiKey）"}
    return {"ok": True, "provider": provider_text, "model": model_text}


def label_of(provider: Any, model: Any) -> str:
    """把 provider/model 组合成给人看的短标签（空值显示"默认"）。"""
    provider_text = str(provider or "").strip() or "默认"
    model_text = str(model or "").strip() or "默认"
    return f"{provider_text}/{model_text}"
