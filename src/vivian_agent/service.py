"""
service：M6 内服务统一入口（127.0.0.1 HTTP），把已有内核暴露给桌面外壳。

所属层：应用层（服务）。
上游调用者：vivian_agent/ui/shell.py（桌面外壳）、ui/index.html（浏览器 fetch）、run.cmd。
下游依赖：runtime_host（/health、/turn、/swap 由宿主进程提供）、
          versioning（版本列表 / 激活 / 回滚）、skills（staged/active 审批）、
          evolution（候选 / 发现 / 晋升）。

原则（M6 硬约束）：
  1. 只绑 127.0.0.1：服务永远不会暴露到外网；
  2. 写操作全部复用既有门禁：版本激活走 drain/Busy（M4.5），skill 走 staged 审批（M5），
     晋升走宿主 swap + current 语义（M4）——这里不另造捷径；
  3. 隐私闸门：/chat 必须显式 confirm=true 才把内容发出去（默认拒发，PROMPT-SPEC §3.7）。
"""

from __future__ import annotations

from vivian_agent.shared.failures import failure_payload

import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from vivian_agent import code_fingerprint
from vivian_agent.shared.errors import FusionError
from vivian_agent.workbench.api import WorkbenchService

from vivian_agent.config import HOST_URL as HOST_URL_DEFAULT, APP_ROOT
UI_DIR = Path(__file__).resolve().parent / "ui"


class ServiceError(FusionError):
    """服务层错误（参数缺失 / 依赖不可用）。"""


def _http(method: str, url: str, payload: dict[str, Any] | None = None, timeout: float = 120.0) -> dict[str, Any]:
    """调一次 JSON HTTP（宿主控制口 / 内部）。失败返回 {ok:False,error}，不抛。"""
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method, headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
            parsed.setdefault("http", error.code)
            return parsed
        except ValueError:
            return {"ok": False, "error": f"HTTP {error.code}", "http": error.code}
    except Exception as error:  # noqa: BLE001 - 服务层统一结构化
        return failure_payload("service", error)


class LocalService:
    """内服务的核心：纯函数式方法 + 一个很薄的路由层（shell 里用 ThreadingHTTPServer 包）。"""

    def __init__(self, workspace: Path, *, host_url: str = HOST_URL_DEFAULT, **workbench_options) -> None:
        """
        参数：
            workspace: 工作区根（版本库 / skill 库 / .m4 都相对它）。
            host_url: 运行时宿主控制口地址。
        """
        self.workspace = Path(workspace)
        self.host_url = host_url
        # P0-C：启动时拍一张代码指纹；health 会同时给磁盘当前值，前端比较后显示旧进程红条。
        # build_id 也必须在这里算一次：每次 health 都跑 git 会反复弹 cmd（2026-12-01 踩过）。
        self.loaded_code_mtime = code_fingerprint.code_mtime(self.workspace)
        self.build_id = code_fingerprint.build_id(self.workspace)
        # M7 工作台：笔记/箭头/方框/数据流全部在 workbench 包里，这里只持有一个门面。
        self.workbench = WorkbenchService(self.workspace, host_url=host_url, **workbench_options)

    # ---------- 读 ----------
    def health(self) -> dict[str, Any]:
        """服务 + 宿主健康（外壳启动时用它判断是否复用已有实例）。"""
        host = _http("GET", f"{self.host_url}/health", timeout=5.0)
        return {
            "ok": True,
            "service": "vivian-agent-m6",
            "host": host,
            "workspace": str(self.workspace),
            "now": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            # P0-C：loaded（进程启动时）vs disk（当前），不一致=后台在跑旧代码。
            "build": self.build_id,
            "loaded_code_mtime": self.loaded_code_mtime,
            "code_mtime": code_fingerprint.code_mtime(self.workspace),
        }

    def usage(self) -> dict[str, Any]:
        """状态栏三段指标：轮次/步数/tok/s、累计 token/缓存命中、上下文占比（全部真实来源）。"""
        from vivian_agent.workbench.usage import usage_snapshot

        return usage_snapshot(self.workspace, self.host_url)

    def providers(self) -> dict[str, Any]:
        """provider/model 目录（GET /api/providers）：白名单字段，**永不回传 apiKey**。"""
        from vivian_agent.workbench.models import provider_catalog

        return provider_catalog(self.workspace)

    def versions(self) -> dict[str, Any]:
        """版本列表 + current + 快照数（版本面板数据）。"""
        from vivian_agent.versioning import snapshots, store, versions as versions_mod

        layout = store.StoreLayout(root=self.workspace / ".fusion-store", managed=(APP_ROOT / "src" / "vivian_agent" if self.workspace.resolve() == APP_ROOT and (APP_ROOT / "src/vivian_agent").exists() else self.workspace / "vivian_agent"))
        current = store.read_current(layout)
        rows = []
        for manifest in versions_mod.list_versions(layout):
            data = manifest.to_dict()
            data["active"] = data.get("id") == current
            rows.append(data)
        return {"ok": True, "current": current, "versions": rows, "snapshots": len(snapshots.list_snapshots(layout))}

    def skills(self) -> dict[str, Any]:
        """staged / active 列表 + 每个 staged 的全文与扫描结果（审批面板数据）。"""
        from vivian_agent.skills.scan import scan_skill
        from vivian_agent.skills.staged import SkillStore

        skill_store = SkillStore(self.workspace / ".fusion-skills")
        staged = []
        for item in skill_store.list_staged():
            text = (Path(item["path"])).read_text(encoding="utf-8")
            staged.append({**item, "skill_md": text, "scan": scan_skill(text).to_dict()})
        return {"ok": True, "staged": staged, "active": skill_store.list_active(), "activeHash": skill_store.active_hash()}

    def evolution_candidates(self) -> dict[str, Any]:
        """最近一轮发现的候选 + 预算消耗（进化面板数据）。"""
        report_file = self.workspace / ".m4" / "candidates.json"
        if not report_file.is_file():
            return {"ok": True, "empty": True, "candidates": [], "budget": None}
        report = json.loads(report_file.read_text(encoding="utf-8"))
        accepted = [item for item in report.get("candidates", []) if item.get("accepted")]
        return {
            "ok": True,
            "started_at": report.get("started_at"),
            "finished_at": report.get("finished_at"),
            "stopped_by_budget": report.get("stopped_by_budget"),
            "budget": report.get("budget"),
            "candidates": accepted,
        }

    def plan(self) -> dict[str, Any]:
        """计划面板：只读图数据（节点 = 候选 + 生效 skill；边 = derived_from / 版本父边）。"""
        from vivian_agent.skills.contract import parse_skill_md
        from vivian_agent.skills.staged import SkillStore

        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, Any]] = []
        try:
            report = json.loads((self.workspace / ".m4" / "candidates.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            report = {"candidates": []}
        for item in [c for c in report.get("candidates", []) if c.get("accepted")]:
            nodes.append({
                "id": item["candidate_id"], "title": item.get("name") or "",
                "source": item.get("source") or "", "score": item.get("score") or 0, "kind": "candidate",
            })
        skill_store = SkillStore(self.workspace / ".fusion-skills")
        for active in skill_store.list_active():
            node_id = f"skill:{active['name']}"
            nodes.append({"id": node_id, "title": active["name"], "source": "active-skill", "score": 0, "kind": "skill"})
            try:
                doc = parse_skill_md(Path(active["path"]).read_text(encoding="utf-8"))
                derived = doc.provenance.derived_from
            except Exception:  # noqa: BLE001 - 图数据不能因单个 skill 坏掉
                derived = ""
            if derived:
                edges.append({"from": derived, "to": node_id, "kind": "derived_from"})
        current = None
        try:
            from vivian_agent.versioning import store as store_mod

            current = store_mod.read_current(
                store_mod.StoreLayout(root=self.workspace / ".fusion-store", managed=(APP_ROOT / "src" / "vivian_agent" if self.workspace.resolve() == APP_ROOT and (APP_ROOT / "src/vivian_agent").exists() else self.workspace / "vivian_agent"))
            )
        except Exception:  # noqa: BLE001
            current = None
        if current:
            nodes.append({"id": f"version:{current}", "title": current, "source": "current", "score": 0, "kind": "version"})
        return {"ok": True, "nodes": nodes, "edges": edges, "current": current}

    # ---------- 写（全部复用既有门禁） ----------
    def chat(self, text: str, *, confirm: bool) -> dict[str, Any]:
        """
        对话：隐私闸门 + 转发宿主 /turn。

        参数：
            text: 用户输入。
            confirm: 用户是否在 UI 上确认了出站（默认 False ⇒ 拒发）。

        返回：
            {ok, needs_confirm}（未确认）或宿主的回合结果。
        """
        if not confirm:
            return {
                "ok": False, "needs_confirm": True,
                "preview": {"provider": "deepseek (RAVEN_HOME 配置)", "chars": len(text), "endpoint": "本机宿主 → provider"},
                "hint": "默认拒发：确认后才会把这段内容发给 provider",
            }
        result = _http("POST", f"{self.host_url}/turn", {"text": text, "timeout_s": 180.0}, timeout=200.0)
        return {"ok": bool(result.get("ok")), "turn": result}

    def activate_version(self, version_id: str, *, approve: bool) -> dict[str, Any]:
        """激活版本：走 M4.5 的 drain/Busy + M3 的 approve/current（不另造捷径）。"""
        from vivian_agent.cli.approval_cli import CliApprovalGate
        from vivian_agent.skills.register import BusyError, HostDrainSwapper, host_health
        from vivian_agent.versioning import activate, store

        if not approve:
            return {"ok": False, "needs_approval": True, "hint": "UI 上确认后才激活"}
        layout = store.StoreLayout(root=self.workspace / ".fusion-store", managed=(APP_ROOT / "src" / "vivian_agent" if self.workspace.resolve() == APP_ROOT and (APP_ROOT / "src/vivian_agent").exists() else self.workspace / "vivian_agent"))
        health = host_health(self.host_url)
        if int(health.get("in_flight") or 0) > 0:
            return {"ok": False, "busy": True, "in_flight": health.get("in_flight"), "hint": "宿主有在途回合，稍后重试"}
        swapper = HostDrainSwapper(host_health, self.host_url)
        try:
            result = activate.activate_version(layout, version_id, gate=CliApprovalGate(assume_yes=True), swapper=swapper)
        except BusyError as error:
            return {"ok": False, "busy": True, "error": str(error)}
        return {"ok": True, "activation": result, "host_ok_at": swapper.host_ok_at, "current": store.read_current(layout)}

    def approve_skill(self, name: str, *, approve: bool) -> dict[str, Any]:
        """skill 审批：approve=True 才 staged→active（拒绝则留 staged）。"""
        from vivian_agent.skills.staged import ApprovalDenied, SkillStore

        skill_store = SkillStore(self.workspace / ".fusion-skills")
        try:
            record = skill_store.approve(name, decider=lambda preview: bool(approve), actor="user")
        except ApprovalDenied as error:
            return {"ok": False, "rejected": True, "error": str(error)}
        except Exception as error:  # noqa: BLE001 - 缺 skill 等
            return failure_payload("service", error)
        return {"ok": True, "approved": record}

    def discover(self) -> dict[str, Any]:
        """跑一轮发现（预算从 .m4/config.json 读，硬上限不变）。"""
        from vivian_agent.evolution import budget, discovery

        config_file = self.workspace / ".m4" / "config.json"
        config = json.loads(config_file.read_text(encoding="utf-8")) if config_file.is_file() else {}
        limits = budget.load_limits(config_file if config_file.is_file() else None)
        report = discovery.discover(limits, out_dir=self.workspace / ".m4", config=config)
        return {
            "ok": True,
            "accepted": [item for item in report["candidates"] if item.get("accepted")],
            "budget": report["budget"],
            "stopped_by_budget": report["stopped_by_budget"],
            "sources": report["sources"],
        }

    def promote(self, version_id: str, *, approve: bool) -> dict[str, Any]:
        """晋升：走 M4 的宿主 swap（Busy 如实返回）。"""
        from vivian_agent.cli.approval_cli import CliApprovalGate
        from vivian_agent.evolution import promote as promote_mod
        from vivian_agent.versioning import store

        if not approve:
            return {"ok": False, "needs_approval": True}
        layout = store.StoreLayout(root=self.workspace / ".fusion-store", managed=(APP_ROOT / "src" / "vivian_agent" if self.workspace.resolve() == APP_ROOT and (APP_ROOT / "src/vivian_agent").exists() else self.workspace / "vivian_agent"))
        try:
            result = promote_mod.promote(layout, version_id, host_url=self.host_url, gate=CliApprovalGate(assume_yes=True))
        except Exception as error:  # noqa: BLE001 - 结构化返回
            return failure_payload("service", error)
        return {"ok": True, "result": result}
