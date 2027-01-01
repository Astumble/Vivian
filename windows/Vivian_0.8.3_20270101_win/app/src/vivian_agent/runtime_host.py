"""
运行时宿主：持有活 RavenRuntime + SwapCoordinator，通过 **loopback HTTP** 接受替换指令。

所属层：领域层（runtime_host 是 M4 的执行位置，U2 §D3）。
上游调用者：`python -m vivian_agent.runtime_host`（独立进程）、promote.py（HTTP 客户端）。
下游依赖：raven.core.runtime（build_runtime / SwapCandidate / SwapCoordinator）、
          raven.core.config_stack / raven.config.raven / providers.factory / provider_stack。

为什么必须是独立进程（U2 §1 D3）：
  SwapCoordinator 只能换**活着的** RavenRuntime；CLI 是另一个进程，不能直接换。
  所以由本进程持有运行时，CLI 通过 loopback HTTP 发指令，成功才由 CLI 写 current。

为什么用 loopback HTTP 而不是命名管道：
  本机沙箱禁止子进程开命名管道（M2 实测 spawn EPERM）；HTTP 走 TCP，实测可用。
"""

from __future__ import annotations

from vivian_agent.shared.failures import failure_message

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from vivian_agent.serving import ServingEngine, ServingError

DEFAULT_PORT_BASE = 18793 + 100  # U2 §7：端口从 18793+100 起，避开 everos 的 18793


# 装配一代 / 会话级模型绑定 / 宿主错误类型都拆到 generation.py（单文件行数守 CODE-STANDARD R1）；
# 这里 re-export，保持既有调用方（evolution_cli 等）的 import 路径不变。
from vivian_agent.generation import (  # noqa: E402
    HostBusy,
    HostError,
    bind_session_model,
    build_generation,
    merge_config,
)


def _utc_now() -> str:
    """当前 UTC 时间串（响应里带时间戳，用于和 CLI 侧写 current 的时刻做顺序比对）。"""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class RuntimeHost:
    """持有当前代 + 协调器；提供 swap() 供 HTTP 层调用（也可被测试直接调用）。"""

    def __init__(
        self,
        *,
        port: int = DEFAULT_PORT_BASE,
        version_store: Path | None = None,
        serve: bool = True,
        drain_timeout_s: float = 30.0,
    ) -> None:
        """
        参数：
            port: HTTP 监听端口（必须在 18793+100 起，避开 everos）。
            version_store: 版本库根（缺 = 工作区根/.fusion-store）；用于 locate 版本文件。
            serve: 是否启动 serving loop（agent.run() + 真实回合）。false = 仅控制口（测试用）。
            drain_timeout_s: 替换前等在途回合归零的超时（超时 ⇒ Busy）。
        """
        from raven.config.raven import load_raven_config

        self.port = port
        from vivian_agent.config import workspace
        self.workspace = workspace()
        self.version_store = version_store or (self.workspace / ".fusion-store")
        self.merged_dir = self.workspace / ".m4" / "merged"
        self.merged_dir.mkdir(parents=True, exist_ok=True)
        self.ec_config = load_raven_config()
        self.home_config = self.version_store.parent / "raven" / ".raven-home" / "config.json"
        home = Path(os.environ.get("RAVEN_HOME", "")) if os.environ.get("RAVEN_HOME") else self.home_config
        self.home_config = home / "config.json" if home.is_dir() else home
        bootstrap = self.workspace / ".m4" / "bootstrap-config.json"
        if not bootstrap.is_file():
            bootstrap.write_text(self.home_config.read_text(encoding="utf-8"), encoding="utf-8")
        self.generation_one = build_generation(
            bootstrap, self.ec_config, provider_config_path=bootstrap
        )
        from raven.core.runtime import SwapCoordinator

        self.coordinator = SwapCoordinator(min_interval_s=0.0)
        self.coordinator.release()  # 第一代就位：清掉 booting 槽
        self.current = self.generation_one
        self.started_at = _utc_now()
        self._lock = threading.Lock()
        # M4.5：服务引擎绑定当前代；替换成功后 rebind 到新代。
        self.drain_timeout_s = drain_timeout_s
        self.engine = ServingEngine(self.current["runtime"].loop, drain_timeout_s=drain_timeout_s)
        if serve:
            self.engine.start()

    def health(self) -> dict[str, Any]:
        """健康检查：报告代数、当前 runtime 类型、进程号（并存证据也靠它）。"""
        return {
            "ok": self.current["runtime"] is not None,
            "generation": self.coordinator.generation,
            "swap_in_flight": self.coordinator.in_flight,
            "pid": os.getpid(),
            "port": self.port,
            "started_at": self.started_at,
            "runtime_type": type(self.current["runtime"]).__name__,
            "loop_type": type(self.current["runtime"].loop).__name__,
            "serving": self.engine.serving,
            "in_flight": self.engine.in_flight,
            "engine_generation": self.engine.generation,
            # M7 状态栏：轮次 / 步数 / 上一回合真实 token（由 serving.py 采集）。
            "turns_served": self.engine.turns_served,
            "total_steps": self.engine.total_steps,
            "last_turn": self.engine.last_turn,
            # M9 阶段 3：宿主默认模型（每笔记没选模型时走它），验证时可直接读。
            "default_model": self.default_model(),
            "now": _utc_now(),
        }

    def default_model(self) -> str:
        """当前代的默认模型 id（读不到就返回空串，不让 health 失败）。"""
        try:
            return str(self.current["config"].agents.defaults.model or "")
        except Exception:  # noqa: BLE001
            return ""

    def apply_session_model(self, session_id: str, model: str, provider: str = "") -> dict[str, Any]:
        """给一个会话切模型（不换全局默认；失败返回 ok:false，调用方应拒绝该回合）。"""
        return bind_session_model(self.current["runtime"].loop, session_id, model, provider)

    def inspect_session_model(self, session_id: str) -> dict[str, Any]:
        """读一个会话当前的模型绑定（验证用：不发起模型调用、不花钱）。"""
        loop = self.current["runtime"].loop
        try:
            model = loop.session_model(session_id)
        except Exception as error:  # noqa: BLE001
            return {"ok": False, "session_id": session_id, "error": failure_message("model", error)}
        try:
            has_binding = bool(loop.has_session_binding(session_id))
        except Exception:  # noqa: BLE001
            has_binding = False
        return {
            "ok": True,
            "session_id": session_id,
            "model": model,
            "has_session_binding": has_binding,
            "default_model": self.default_model(),
        }


    def _build_candidate(self, version_id, versioned_file):
        versioned = json.loads(versioned_file.read_text(encoding="utf-8"))
        secrets = json.loads(self.home_config.read_text(encoding="utf-8"))
        merged = merge_config(versioned, secrets)
        merged_path = self.merged_dir / f"merged-{version_id}.json"
        try:
            merged_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            generation = build_generation(merged_path, self.ec_config, provider_config_path=merged_path)
        finally:
            # 合并配置里含 apiKey：它只是构造过程中的临时文件，用完立刻删（不留第 4 份明文密钥）。
            merged_path.unlink(missing_ok=True)
        return generation

    def swap(self, version_id: str) -> dict[str, Any]:
        """
        用某个版本的 config.versioned.json 构造新一代并执行真实替换。

        参数：
            version_id: 版本 id（在 self.version_store/versions/<id> 下找 config.versioned.json）。

        返回：
            {ok, generation, built_at, swapped_at, reason}。

        异常：
            HostError: 版本配置缺失 / 构建失败（异常前已 abort，旧代继续）。
        """
        version_dir = self.version_store / "versions" / version_id
        versioned_file = version_dir / "config.versioned.json"
        if not versioned_file.is_file():
            raise HostError(f"版本里没有 config.versioned.json: {versioned_file}")
        # M4.5：替换前必须等在途回合归零（超时 ⇒ Busy，且**不**碰协调器槽位）。
        if self.engine.swap_guard(self.drain_timeout_s) != "ok":
            raise HostBusy(f"Busy：{self.engine.in_flight} 个在途回合在 {self.drain_timeout_s}s 内未结束，请重试")
        with self._lock:
            claimed = self.coordinator.begin()
            if claimed is not None:
                raise HostError(f"协调器拒绝替换: {claimed}")
            built_at = _utc_now()
            try:
                generation = self._build_candidate(version_id, versioned_file)
                from raven.core.runtime import SwapCandidate

                self.coordinator.stage(
                    SwapCandidate(
                        generation["config"], self.ec_config, generation["provider"],
                        generation["router"], generation["runtime"],
                    )
                )
            except Exception as error:  # noqa: BLE001 - 构建失败：还槽，旧代继续服务
                self.coordinator.abort()
                raise HostError(failure_message("swap", error)) from error
            took = self.coordinator.take()
            if took is None:
                self.coordinator.abort()
                raise HostError("take() 返回 None：候选代没有交接成功")
            self.current = generation
            self.coordinator.release()
            # 让服务引擎指向新一代：下一个回合开始就走新代。
            self.engine.rebind(self.current["runtime"].loop, self.coordinator.generation)
            return {
                "ok": True,
                "version_id": version_id,
                "generation": self.coordinator.generation,
                "built_at": built_at,
                "swapped_at": _utc_now(),
                "runtime_type": type(self.current["runtime"]).__name__,
            }


class _Handler(BaseHTTPRequestHandler):
    """最小 HTTP 控制口：GET /health、POST /swap、POST /shutdown。"""

    host: RuntimeHost  # 由 serve() 注入

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401 - 静默默认访问日志
        """安静：宿主日志走文件，不在 stderr 刷屏。"""
        return

    def _send(self, payload: dict[str, Any], status: int = 200) -> None:
        """统一回 JSON。"""
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 的接口
        """路由 GET（/health、/session-model?session_id=...）。"""
        if self.path == "/health":
            self._send(self.host.health())
            return
        if self.path.startswith("/session-model"):
            from urllib.parse import parse_qs, urlparse

            query = parse_qs(urlparse(self.path).query)
            session_id = str((query.get("session_id") or ["host-direct"])[0])
            self._send(self.host.inspect_session_model(session_id))
            return
        self._send({"ok": False, "error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 的接口
        """路由 POST（/swap、/shutdown）。"""
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except ValueError:
            self._send({"ok": False, "error": "invalid json"}, 400)
            return
        if self.path == "/swap":
            try:
                self._send(self.host.swap(str(payload.get("version_id") or "")))
            except HostBusy as error:
                # M4.5：在途回合没归零 ⇒ 明确回 Busy，让调用方重试（不碰协调器）。
                self._send({"ok": False, "busy": True, "error": str(error), "in_flight": self.host.engine.in_flight}, 409)
            except HostError as error:
                self._send({"ok": False, "error": str(error), "today_generation": self.host.coordinator.generation}, 409)
            return
        if self.path == "/turn":
            return self._serve_turn(payload)
        if self.path == "/session-model":
            applied = self.host.apply_session_model(
                str(payload.get("session_id") or "host-direct"),
                str(payload.get("model") or ""),
                str(payload.get("provider") or ""),
            )
            self._send(applied, 200 if applied.get("ok") else 409)
            return
        if self.path == "/shutdown":
            self._send({"ok": True})
            try:
                self.host.engine.stop()
            except Exception:  # noqa: BLE001 - 停止路径不抛
                pass
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        self._send({"ok": False, "error": "not found"}, 404)


    def _serve_turn(self, payload):
        session_id = str(payload.get("session_id") or "host-direct")
        model = str(payload.get("model") or "")
        provider = str(payload.get("provider") or "")
        applied = None
        if model:
            # M9 阶段 3：这个笔记选了自己的模型 → 先把该会话绑到它上面，再跑回合。
            applied = self.host.apply_session_model(session_id, model, provider)
            if not applied.get("ok"):
                # 切模型失败就不跑：宁可明确报错，也不能悄悄用旧模型回答（会花错的钱）。
                self._send(
                    {"ok": False, "error": f"按笔记切模型失败: {applied.get('error')}", "model": model, "provider": provider},
                    409,
                )
                return
        try:
            result = self.host.engine.run_turn(
                str(payload.get("text") or ""),
                session_id=session_id,
                timeout_s=float(payload.get("timeout_s") or 180.0),
            )
        except ServingError as error:
            self._send({"ok": False, "error": str(error)}, 500)
            return
        if applied is not None:
            result["session_model"] = applied
        self._send(result)
        return

def serve(
    port: int = DEFAULT_PORT_BASE,
    *,
    version_store: Path | None = None,
    serve_enabled: bool = True,
    drain_timeout_s: float = 30.0,
) -> None:
    """
    启动宿主：构造第一代 → 监听 loopback HTTP（只绑 127.0.0.1）→ 阻塞直到 /shutdown。

    参数：
        port: 监听端口。
        version_store: 版本库根。
    """
    host_instance = RuntimeHost(
        port=port, version_store=version_store, serve=serve_enabled, drain_timeout_s=drain_timeout_s
    )
    handler = type("BoundHandler", (_Handler,), {"host": host_instance})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    print(
        json.dumps(
            {
                "event": "host-ready",
                "pid": os.getpid(),
                "port": port,
                "generation": host_instance.coordinator.generation,
                "serving": host_instance.engine.serving,
                "drain_timeout_s": drain_timeout_s,
            }
        )
    )
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        print(json.dumps({"event": "host-stopped", "pid": os.getpid()}))


def main(argv: list[str] | None = None) -> int:
    """入口：--port 指定端口（默认 18893）。"""
    import argparse

    parser = argparse.ArgumentParser(prog="python -m vivian_agent.runtime_host")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT_BASE)
    parser.add_argument("--version-store", default=None)
    parser.add_argument("--no-serve", action="store_true", help="只开控制口，不跑 serving loop（测试用）")
    parser.add_argument("--drain-timeout", type=float, default=30.0, help="替换前等在途回合归零的超时秒数")
    args = parser.parse_args(list(argv) if argv is not None else None)
    serve(
        args.port,
        version_store=Path(args.version_store) if args.version_store else None,
        serve_enabled=not args.no_serve,
        drain_timeout_s=args.drain_timeout,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
