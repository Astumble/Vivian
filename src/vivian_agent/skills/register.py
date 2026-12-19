"""
register：把 skill 集合生效 —— 版本 + 宿主 drain 预检 + current，回滚 = 激活旧版本。

所属层：领域层（skills）。
上游调用者：cli、tests_ours。
下游依赖：versioning（versions / snapshots / store / activate / materialize）、
          skills.staged（active 集合）、shared.errors。

与 M4 的关系：
  晋升/替换的机制完全复用 M4：新 skill 集合 = 新版本；宿主必须**先 drain**，否则 Busy；
  宿主 OK 之后才写 current（M3 契约 §7）。

边界（必须写进报告）：
  本轮「生效」到控制面（版本 + current + active 目录）；**没有**改造 Raven 宿主的 skill 扫描时机，
  所以「已运行进程内热加载新 skill」未验证 —— 宿主侧只做 in_flight 预检。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from vivian_agent.shared.errors import FusionError
from vivian_agent.skills.staged import SkillStore
from vivian_agent.versioning import activate, materialize, snapshots, store, versions


class BusyError(FusionError):
    """宿主有在途回合 ⇒ 拒绝本次 skill 生效（如实返回，不强插）。"""


def skill_layout(workspace: Path) -> store.StoreLayout:
    """
    构造 skill 专用的版本库（与 M4 代码版本库分开）。

    参数：
        workspace: 工作区根。

    返回：
        StoreLayout（root=.fusion-store/skills，managed=.fusion-skills/active）。
    """
    workspace = Path(workspace)
    return store.StoreLayout(root=workspace / ".fusion-store" / "skills", managed=workspace / ".fusion-skills" / "active")


def host_health(host_url: str, *, timeout_s: float = 10.0) -> dict[str, Any]:
    """
    读宿主 /health（拿 in_flight / generation）。

    参数：
        host_url: 如 http://127.0.0.1:18893
        timeout_s: 超时。

    返回：
        health 字典；连不上返回 {ok: False, error: ...}。
    """
    try:
        with urllib.request.urlopen(f"{host_url.rstrip('/')}/health", timeout=timeout_s) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError) as error:
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}


class HostDrainSwapper:
    """M3 activate 认的 swapper：宿主返回 OK 才算替换成功（同时记录宿主时间戳）。"""

    def __init__(self, health_fn: Callable[[str], dict[str, Any]], host_url: str) -> None:
        """
        参数：
            health_fn: 健康检查函数（测试可注入）。
            host_url: 宿主地址。
        """
        self._health_fn = health_fn
        self.host_url = host_url
        self.host_ok_at: str | None = None
        self.last_detail: dict[str, Any] = {}

    @property
    def mechanism(self) -> str:
        """机制名（写进账本）。"""
        return "RuntimeHost-drain"

    def swap(self, manifest: Any) -> activate.SwapOutcome:
        """请求宿主确认已 drain；宿主不可用/在途 ⇒ 失败（activate 会中止，不写 current）。"""
        health = self._health_fn(self.host_url)
        self.last_detail = health
        if health.get("ok") is not True:
            return activate.SwapOutcome(ok=False, mechanism=self.mechanism, detail={"error": health.get("error")})
        in_flight = int(health.get("in_flight") or 0)
        if in_flight > 0:
            return activate.SwapOutcome(
                ok=False, mechanism=self.mechanism,
                detail={"busy": True, "in_flight": in_flight, "hint": "请稍后重试"},
            )
        from vivian_agent.skills.provenance import utc_now

        self.host_ok_at = utc_now()
        return activate.SwapOutcome(
            ok=True, mechanism=self.mechanism,
            detail={"version": getattr(manifest, "id", None), "host_generation": health.get("generation")},
            generation=int(health.get("generation") or 0) or None,
        )


def ensure_version(layout: store.StoreLayout, skill_store: SkillStore) -> dict[str, Any]:
    """
    如果 active 集合变了就归档成新版本（否则复用 current）。

    参数：
        layout: skill 版本库。
        skill_store: skill 库（active 区）。

    返回：
        {created: bool, version: id, activeHash: str}。
    """
    active_hash = skill_store.active_hash()
    current = store.read_current(layout)
    if current is not None:
        manifest = store.read_manifest(layout, current)
        if manifest is not None and manifest.contentHash == active_hash:
            return {"created": False, "version": current, "activeHash": active_hash}
    existing = versions.list_versions(layout)
    version_id = f"{len(existing) + 1:04d}-skills"
    versions.create_version(
        layout, version_id, source="agent-skills", parent=current, note="M5 skill set", actor="agent",
    )
    return {"created": True, "version": version_id, "activeHash": active_hash}


def activate_skill_set(
    layout: store.StoreLayout,
    skill_store: SkillStore,
    *,
    gate: Any,
    host_url: str,
    health_fn: Callable[[str], dict[str, Any]] = host_health,
    actor: str = "user",
) -> dict[str, Any]:
    """
    生效一个 skill 集合：Busy 预检 → 归档版本 → 宿主确认 drain → 写 current。

    参数：
        layout: skill 版本库。
        skill_store: skill 库。
        gate: M3 的审批门禁（activate 内部会调用）。
        host_url: 宿主地址。
        health_fn: 健康检查（测试注入）。
        actor: 谁批准的。

    返回：
        {ok, version, created, host_ok_at, activation, current}。

    异常：
        BusyError: 宿主有在途回合（不创建版本、不写 current）。
        SwapFailed: 宿主未确认（M3 activate 抛出，current 不变）。
    """
    health = health_fn(host_url)
    if health.get("ok") is not True:
        raise FusionError(f"宿主不可用，无法生效: {health.get('error')}")
    if int(health.get("in_flight") or 0) > 0:
        raise BusyError(f"宿主有 {health.get('in_flight')} 个在途回合，请稍后重试")
    version = ensure_version(layout, skill_store)
    current = store.read_current(layout)
    if current is None:
        # 首次生效：版本库需要一张快照才能通过 activate 的回滚路径检查（U2 §6 的同一约定）。
        snapshots.take_snapshot(layout, label="m5-bootstrap", actor=actor)
        store.write_current(layout, str(version["version"]))
        return {"ok": True, "bootstrapped": True, "version": version["version"], "current": str(version["version"])}
    swapper = HostDrainSwapper(health_fn, host_url)
    result = activate.activate_version(layout, str(version["version"]), gate=gate, swapper=swapper)
    return {
        "ok": True,
        "created": version["created"],
        "version": version["version"],
        "host_ok_at": swapper.host_ok_at,
        "activation": result,
        "current": store.read_current(layout),
    }


def rollback_skills(
    layout: store.StoreLayout,
    skill_store: SkillStore,
    version_id: str,
    *,
    gate: Any,
    host_url: str,
    health_fn: Callable[[str], dict[str, Any]] = host_health,
    actor: str = "user",
) -> dict[str, Any]:
    """
    回滚 skill 集合：把旧版本落回 active 区，再激活旧版本（current 指回去）。

    参数：
        layout: skill 版本库。
        skill_store: skill 库。
        version_id: 要回到的版本 id。
        gate / host_url / health_fn / actor: 同 activate_skill_set。

    返回：
        {ok, version, restored, current}。
    """
    health = health_fn(host_url)
    if health.get("ok") is True and int(health.get("in_flight") or 0) > 0:
        raise BusyError(f"宿主有 {health.get('in_flight')} 个在途回合，请稍后重试")
    workspace = skill_layout_root(layout)
    target = workspace / ".m4" / "skills-rollback" / version_id
    materialized = materialize.materialize_version(layout, version_id, target, force=True)
    skill_store.replace_active_from(Path(materialized["target"]))
    swapper = HostDrainSwapper(health_fn, host_url)
    result = activate.activate_version(layout, version_id, gate=gate, swapper=swapper)
    return {
        "ok": True,
        "version": version_id,
        "restored": sorted(item["name"] for item in skill_store.list_active()),
        "activation": result,
        "current": store.read_current(layout),
    }


def skill_layout_root(layout: store.StoreLayout) -> Path:
    """
    从 skill 版本库反推工作区根（root = <workspace>/.fusion-store/skills）。

    参数：
        layout: skill 版本库。

    返回：
        工作区根路径。
    """
    return Path(layout.root).resolve().parent.parent
