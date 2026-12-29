"""
晋升：把"宿主真实替换成功"作为写 current 的前提（U2 §6 的宿主模式）。

所属层：领域层（evolution）。
上游调用者：cli「evolution promote」。
下游依赖：versioning.activate（M3 的启用编排）、versioning.verify / store、
          runtime_host.py（被调用的宿主进程，通过 HTTP）、urllib（客户端）。

关键不变量（沿用 M3 契约 §7 + U2 §2）：
  current 是**结果**，不是开关。宿主没回 OK，就绝不写 current。
  失败时：宿主 abort、旧代继续服务、current 保持不变。

安全（U2 §3 / D1）：
  版本里的 config.versioned.json **不含任何 apiKey**；启用时由宿主把当前 home 的密钥合并进去。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vivian_agent.shared.errors import FusionError, VersionNotFound
from vivian_agent.shared.hashing import sha256_text
from vivian_agent.versioning import activate, store, verify
from vivian_agent.versioning.approval import ApprovalGate
from vivian_agent.versioning.contract import Manifest
from vivian_agent.versioning.ledger import append_entry

# 配置里这些键一律不进版本（大小写不敏感的子串匹配）。
SECRET_KEY_MARKERS = ("apikey", "api_key", "secret", "token", "password", "credential")


class PromoteError(FusionError):
    """晋升失败（版本没有脱敏配置 / 宿主拒绝 / 门禁没过）。"""


def sanitize_config(config: dict[str, Any]) -> dict[str, Any]:
    """
    把完整配置脱敏成"可以进版本"的形态：去掉所有凭据类键。

    参数：
        config: 当前 home 的 config.json 内容（含 apiKey）。

    返回：
        深拷贝后的脱敏配置（保证不修改入参）。

    为什么用"递归按键名过滤"而不是白名单：
        凭据可能出现在 providers / channels / 插件配置等多处；黑名单更不容易漏。
    """

    def walk(value: Any) -> Any:
        """递归清理：字典里键名命中凭据标记就整条丢掉。"""
        if isinstance(value, dict):
            return {
                key: walk(item)
                for key, item in value.items()
                if not any(marker in str(key).lower() for marker in SECRET_KEY_MARKERS)
            }
        if isinstance(value, list):
            return [walk(item) for item in value]
        return value

    return walk(json.loads(json.dumps(config)))


def write_versioned_config(layout: store.StoreLayout, version_id: str, home_config_path: Path) -> dict[str, Any]:
    """
    为某个版本写 config.versioned.json（脱敏），并记一条账本。

    参数：
        layout: 版本库。
        version_id: 目标版本（必须已存在）。
        home_config_path: 当前 RAVEN_HOME/config.json（密钥来源，只读）。

    返回：
        {path, sha256, stripped: true}。

    异常：
        VersionNotFound: 版本不存在。
    """
    if store.read_manifest(layout, version_id) is None:
        raise VersionNotFound(f"版本不存在: {version_id}")
    full = json.loads(home_config_path.read_text(encoding="utf-8"))
    sanitized = sanitize_config(full)
    target = layout.version_dir(version_id) / "config.versioned.json"
    target.write_text(json.dumps(sanitized, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    digest = sha256_text(target.read_text(encoding="utf-8"))
    append_entry(
        layout.ledger_file,
        action="edit-file",
        actor="agent",
        target_version=version_id,
        files=[{"path": "config.versioned.json", "before_sha256": None, "after_sha256": digest}],
        evidence={"kind": "versioned-config", "sanitized": True, "note": "版本内脱敏配置；apiKey 不进版本"},
    )
    return {"path": str(target), "sha256": digest, "sanitized": True}


class HostClient:
    """宿主 loopback HTTP 的极简客户端（只依赖 stdlib urllib）。"""

    def __init__(self, base_url: str, *, timeout_s: float = 300.0) -> None:
        """
        参数：
            base_url: 例如 http://127.0.0.1:18893
            timeout_s: 单次请求超时（构建一代可能较慢，给足时间）。
        """
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """发一次 JSON 请求并解析响应；HTTP 错误码也当"结构化失败"返回。"""
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}{path}", data=body, method=method,
            headers={"content-type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            raw = error.read().decode("utf-8", errors="replace")
            try:
                return json.loads(raw)
            except ValueError:
                return {"ok": False, "error": f"HTTP {error.code}: {raw[:200]}"}
        except Exception as error:  # noqa: BLE001 - 连接失败也要变成结构化结果
            return {"ok": False, "error": f"{type(error).__name__}: {error}"}

    def health(self) -> dict[str, Any]:
        """GET /health。"""
        return self._request("GET", "/health")

    def swap(self, version_id: str) -> dict[str, Any]:
        """POST /swap：让宿主执行真实替换。"""
        return self._request("POST", "/swap", {"version_id": version_id})

    def shutdown(self) -> dict[str, Any]:
        """POST /shutdown：停宿主（实验结束用）。"""
        return self._request("POST", "/shutdown", {})


@dataclass
class HostSwapper:
    """把宿主 HTTP 调用包装成 M3 的 GenerationSwapper（activate.py 认这个协议）。"""

    client: HostClient
    last_response: dict[str, Any] | None = None

    @property
    def mechanism(self) -> str:
        """机制名（写进账本证据，便于区分"宿主模式"与"测试桩"）。"""
        return "RuntimeHost(http)"

    def swap(self, manifest: Manifest) -> activate.SwapOutcome:
        """请求宿主替换到 manifest.id；只有宿主回 ok 才算成功。"""
        response = self.client.swap(manifest.id)
        self.last_response = response
        if response.get("ok") is True:
            return activate.SwapOutcome(
                ok=True,
                mechanism=self.mechanism,
                detail={"version": manifest.id, "generation": response.get("generation")},
                generation=int(response.get("generation") or 0) or None,
            )
        return activate.SwapOutcome(
            ok=False,
            mechanism=self.mechanism,
            detail={"version": manifest.id, "host_error": response.get("error")},
        )


def promote(
    layout: store.StoreLayout,
    version_id: str,
    *,
    host_url: str,
    gate: ApprovalGate,
    actor: str = "user",
) -> dict[str, Any]:
    """
    晋升一个版本：先校验，再由宿主真实替换，宿主回 OK 后才写 current。

    参数：
        layout: 版本库。
        version_id: 要晋升的版本。
        host_url: 宿主控制口地址（如 http://127.0.0.1:18893）。
        gate: 人工确认门禁（M3 的 ApprovalGate）。
        actor: 谁批准的。

    返回：
        {ok, activation, host, host_ok_before_current, current}。

    异常：
        PromoteError: 版本没有脱敏配置 / 存档校验失败 / 宿主替换失败。
        ApprovalDenied / RollbackPathUnavailable / SwapFailed: 由 M3 的 activate 抛出。
    """
    manifest = store.read_manifest(layout, version_id)
    if manifest is None:
        raise VersionNotFound(f"版本不存在: {version_id}")
    versioned = layout.version_dir(version_id) / "config.versioned.json"
    if not versioned.is_file():
        raise PromoteError(f"版本缺少 config.versioned.json（先跑 write_versioned_config）: {versioned}")
    problems = verify.verify_version(layout, version_id)
    if problems:
        raise PromoteError(f"存档自校验失败: {problems}")
    client = HostClient(host_url)
    before = client.health()
    if before.get("ok") is not True:
        raise PromoteError(f"宿主不可用: {before.get('error')}")
    swapper = HostSwapper(client=client)
    result = activate.activate_version(layout, version_id, gate=gate, swapper=swapper)
    host_ok_at = (swapper.last_response or {}).get("swapped_at")
    return {
        "ok": True,
        "activation": result,
        "host": swapper.last_response,
        "host_before": before,
        "host_ok_before_current": bool(host_ok_at) and host_ok_at <= str(result.get("activatedAt") or ""),
        "current": store.read_current(layout),
    }
