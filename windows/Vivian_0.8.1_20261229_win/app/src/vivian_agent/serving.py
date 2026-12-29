"""
服务引擎：让宿主**真的在服务回合**，并提供 in-flight 计数 + drain（替换前等在途回合归零）。

所属层：领域层（M4.5）。
上游调用者：runtime_host.py（HTTP 层）。
下游依赖：raven.spine（TurnRequest）、raven.cli._one_shot_spine（一次性的调度骨架）、
          shared.errors。

为什么需要它（本轮技术债 #2）：
  M4 只证明了「代际替换」（begin→stage→take→release），没有证明「服务在跑时替换」。
  V5 已实测 SwapCoordinator.track() 只持有引用、**不取消也不等待**在途任务。
  ⇒ 宿主必须自己实现：①在途计数；②替换前 drain（带超时）；③超时则拒绝本次替换（Busy）。
  否则「替换时正在跑的回合」会被新旧两代同时持有，行为未定义。

设计取舍：
  - 回合通过 raven 的 one-shot 调度骨架执行（与 `raven agent -m` 同一条路径），
    这样「真实回合」不是模拟的；
  - 引擎只做**编排与计数**，不碰工具/模型；
  - 测试可注入 turn_runner（假回合），从而不花模型调用也能验证 drain / Busy / rebind。
"""

from __future__ import annotations

from vivian_agent.shared.failures import failure_message

import asyncio
import concurrent.futures
import threading
import time
from typing import Any, Awaitable, Callable

from vivian_agent.shared.async_shutdown import request_stop, serve_loop
from vivian_agent.shared.errors import FusionError


class ServingError(FusionError):
    """服务引擎错误（未启动 / 回合失败 / 引擎已停止）。"""


class BusyError(ServingError):
    """在途回合在超时内没有归零 ⇒ 拒绝本次替换（调用方应让用户重试）。"""


# 回合执行器签名：(agent_loop, text, session_id) -> 异步结果字典
TurnRunner = Callable[[Any, str, str], Awaitable[dict[str, Any]]]


class ServingEngine:
    """持有一个 asyncio 事件循环线程，按需执行回合，并维护 in-flight 计数。"""

    def __init__(
        self,
        agent_loop: Any,
        *,
        turn_runner: TurnRunner | None = None,
        drain_timeout_s: float = 30.0,
        build_spine: bool = True,
    ) -> None:
        """
        参数：
            agent_loop: 当前代的 AgentLoop（替换后通过 rebind 更新）。
            turn_runner: 回合执行器（缺省用真实 one-shot 骨架；测试可注入假实现）。
            drain_timeout_s: drain 的默认超时（秒）。
            build_spine: 是否在本线程构造真实调度骨架（测试用假 loop 时传 False）。
        """
        self.agent_loop = agent_loop
        self._turn_runner = turn_runner or _real_turn_runner
        self.drain_timeout_s = drain_timeout_s
        self._build_spine_enabled = build_spine
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._in_flight = 0
        self._lock = threading.Condition()
        self._generation = 1
        self._started = False
        self._spine: tuple[Any, Any, Any] | None = None
        self._pending: set[concurrent.futures.Future] = set()
        self.last_turn: dict[str, Any] | None = None
        # M7 状态栏指标：轮次 / 步数 / 每回合 token（真实值来自 raven 的 UsageTracker）。
        self.turns_served = 0
        self.total_steps = 0
        self._usage_tracker: Any = None
        self._usage_attached_loop: Any = None

    # ---------------- 生命周期 ----------------
    def start(self) -> None:
        """启动事件循环线程与 serving loop（幂等）。"""
        if self._started:
            return
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=serve_loop, args=(self._loop, self.agent_loop), name="serving-loop", daemon=True)
        self._thread.start()
        self._started = True

    def stop(self) -> None:
        """停止循环线程（尽力而为）：先取消在途回合，再停循环。"""
        if not self._started or self._loop is None:
            return
        try:
            self.agent_loop.stop()
        except Exception:  # noqa: BLE001 - 停止路径不抛
            pass
        for future in list(self._pending):
            future.cancel()
        self._pending.clear()
        self._started = False
        request_stop(self._loop, self._thread)

    # ---------------- 在途计数 / drain ----------------
    @property
    def in_flight(self) -> int:
        """当前在途回合数（线程安全读）。"""
        with self._lock:
            return self._in_flight

    @property
    def busy(self) -> bool:
        """是否有在途回合。"""
        return self.in_flight > 0

    def drain(self, timeout_s: float | None = None) -> bool:
        """
        等在途回合归零（带超时）。

        参数：
            timeout_s: 超时秒数；缺省用构造时的 drain_timeout_s。

        返回：
            True = 已归零；False = 超时仍有在途回合（调用方应返回 Busy）。
        """
        deadline = time.monotonic() + (self.drain_timeout_s if timeout_s is None else timeout_s)
        with self._lock:
            while self._in_flight > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._lock.wait(remaining)
            return True

    def swap_guard(self, timeout_s: float | None = None) -> str:
        """
        替换前的唯一门：drain 通过返回 'ok'，否则 'busy'。

        参数：
            timeout_s: drain 超时。

        返回：
            'ok' 或 'busy'（Busy 时调用方**不得**开始替换）。
        """
        return "ok" if self.drain(timeout_s) else "busy"



    def _record_success(self, generation, elapsed_ms, result, usage):
        steps = int((result or {}).get("tool_steps") or 0) if isinstance(result, dict) else 0
        tokens = int((usage or {}).get("total_tokens") or 0)
        tok_per_s = round(tokens / (elapsed_ms / 1000), 1) if tokens and elapsed_ms > 0 else None
        self.turns_served += 1
        self.total_steps += steps
        self.last_turn = {
            "generation": generation,
            "elapsed_ms": elapsed_ms,
            "ok": True,
            "steps": steps,
            "usage": usage,
            "tok_per_s": tok_per_s,
            "text_chars": len(str((result or {}).get("text") or "")) if isinstance(result, dict) else 0,
        }
        return {
            "ok": True,
            "generation": generation,
            "elapsed_ms": elapsed_ms,
            "result": result,
            "usage": usage,
            "steps": steps,
            "tok_per_s": tok_per_s,
        }
    def run_turn(self, text: str, *, session_id: str = "host-direct", timeout_s: float = 180.0) -> dict[str, Any]:
        """
        同步执行一个真实回合（供 HTTP 线程调用），并在执行期间占用 in-flight 计数。

        参数：
            text: 用户输入。
            session_id: 会话 id（同一 id 的回合共享上下文）。
            timeout_s: 回合超时。

        返回：
            {ok, generation, elapsed_ms, result}。

        异常：
            ServingError: 引擎未启动 / 回合超时或失败。
        """
        if not self._started or self._loop is None:
            raise ServingError("服务引擎未启动")
        with self._lock:
            self._in_flight += 1  # 先占位：哪怕调度失败也要配对减一
        started = time.monotonic()
        generation = self._generation
        try:
            tracker = self._ensure_usage_tracker()
            usage_before = self._usage_total() if tracker is not None else None
            future = asyncio.run_coroutine_threadsafe(
                self._turn_runner(self.agent_loop, text, session_id), self._loop
            )
            self._pending.add(future)
            try:
                result = future.result(timeout=timeout_s)
            finally:
                self._pending.discard(future)
            elapsed_ms = int((time.monotonic() - started) * 1000)
            usage = self._usage_delta(usage_before) if tracker is not None else None
            return self._record_success(generation, elapsed_ms, result, usage)
        except concurrent.futures.TimeoutError as error:
            self.last_turn = {"generation": generation, "ok": False, "error": "timeout"}
            raise ServingError(f"回合超时（{timeout_s}s）") from error
        except Exception as error:  # noqa: BLE001 - 统一转成引擎错误
            self.last_turn = {"generation": generation, "ok": False, "error": failure_message("turn", error)}
            raise ServingError(failure_message("turn", error)) from error
        finally:
            with self._lock:
                self._in_flight -= 1
                self._lock.notify_all()

    # ---------------- 指标（M7 状态栏） ----------------
    def _ensure_usage_tracker(self) -> Any:
        """在当前 AgentLoop 的 TokenStrategy 注册表上挂一个内存 UsageTracker（每代只挂一次）。

        为什么 persist=False：状态栏只需要进程内累计；落盘账本由 raven 自己的 tracker 负责，
        我们不该再写第二份（R3.3）。
        """
        loop = self.agent_loop
        if self._usage_attached_loop is loop and self._usage_tracker is not None:
            return self._usage_tracker
        strategies = getattr(loop, "strategies", None)
        if strategies is None or not hasattr(strategies, "register"):
            return None
        try:
            from raven.token_wise.usage_tracker import UsageTracker

            tracker = UsageTracker(persist=False)
            strategies.register(tracker)
        except Exception:  # noqa: BLE001 - 指标失败不许影响回合
            return None
        self._usage_tracker = tracker
        self._usage_attached_loop = loop
        return tracker

    def _usage_total(self) -> dict[str, Any] | None:
        """当前 tracker 的累计快照（没有 tracker 返回 None）。"""
        tracker = self._usage_tracker
        if tracker is None:
            return None
        try:
            snapshot = tracker.snapshot()
        except Exception:  # noqa: BLE001
            return None
        return {
            "input_tokens": snapshot.input_tokens,
            "output_tokens": snapshot.output_tokens,
            "cache_read_tokens": snapshot.cache_read_tokens,
            "cache_write_tokens": snapshot.cache_write_tokens,
            "cost_usd": snapshot.cost_usd,
            "calls": snapshot.calls,
        }

    def _usage_delta(self, before: dict[str, Any] | None) -> dict[str, Any] | None:
        """两个快照的差 = 本回合真实花费（token 逐项相减；金额缺一边就标 None）。"""
        after = self._usage_total()
        if after is None or before is None:
            return None
        delta: dict[str, Any] = {}
        for key in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"):
            value_after = after.get(key)
            value_before = before.get(key) or 0
            delta[key] = (value_after - value_before) if value_after is not None else None
        delta["calls"] = int(after.get("calls") or 0) - int(before.get("calls") or 0)
        cost_after, cost_before = after.get("cost_usd"), before.get("cost_usd")
        delta["cost_usd"] = (cost_after - cost_before) if cost_after is not None and cost_before is not None else None
        delta["total_tokens"] = sum(int(delta.get(key) or 0) for key in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"))
        return delta

    # ---------------- 代际 ----------------
    def rebind(self, agent_loop: Any, generation: int) -> None:
        """
        替换成功后把引擎指向新一代（下一个回合开始走新代）。

        参数：
            agent_loop: 新一代的 AgentLoop。
            generation: 新代号（与 SwapCoordinator 的 generation 对齐）。

        为什么重建 spine：调度骨架绑定在旧的 AgentLoop 上，不重建就会把回合派给旧代。
        """
        self.agent_loop = agent_loop
        self._generation = generation
        # 新一代的 loop 是另一个对象：旧 UsageTracker 挂不到它上面，下一回合重新挂。
        self._usage_tracker = None
        self._usage_attached_loop = None

    @property
    def generation(self) -> int:
        """当前服务的代号。"""
        return self._generation

    @property
    def serving(self) -> bool:
        """serving loop 是否在跑。"""
        return self._started


def _build_spine(
    agent_loop: Any,
    *,
    render: Callable[[str], None] | None = None,
    render_notice: Callable[[str], None] | None = None,
) -> tuple[Any, Any, Any]:
    """
    构造 one-shot 调度骨架（与 CLI 的一次性回合同一条路径）。

    参数：
        agent_loop: 当前代 AgentLoop。
        render: 回合正文的接收者（M7 数据流靠它拿到"上游输出"，R5.3）。
        render_notice: 工具提示接收者（M7 用它数"步数"）。

    返回：
        (scheduler, hub, teardown)。

    为什么必须在事件循环内构造：Scheduler 在 __init__ 里绑定当前 loop。
    """
    from raven.cli._one_shot_spine import build_one_shot_spine

    return build_one_shot_spine(
        agent_loop,
        "host",
        render or (lambda text: None),
        render_notice=render_notice or (lambda notice: None),
        render_error=lambda failure: None,
        send_progress=False,
        send_tool_hints=True,
        on_refusals=lambda refusals: None,
        on_unanswered=lambda unanswered: None,
    )


async def _real_turn_runner(agent_loop: Any, text: str, session_id: str) -> dict[str, Any]:
    """
    真实回合执行器：复用 raven 的 spine（submit → lane → run_turn）。

    参数：
        agent_loop: 当前代 AgentLoop。
        text: 输入。
        session_id: 会话 id。

    返回：
        {submitted: True, session_id, text, tool_steps}
        —— text 是回合正文（数据流要拿它喂下游）；tool_steps 是工具提示数（状态栏"步数"）。
    """
    from raven.spine import ChatType, Origin, Source, TurnRequest

    collected: list[str] = []
    steps = {"tools": 0}

    def _render_notice(detail: str) -> None:
        steps["tools"] += 1

    spine = _build_spine(agent_loop, render=collected.append, render_notice=_render_notice)
    scheduler, hub, teardown = spine
    try:
        agent_loop.subagents.set_submit(scheduler.submit)
        handle = scheduler.submit(
            TurnRequest(
                origin=Origin.USER,
                source=Source(channel="host", chat_id="direct", sender_id="user", chat_type=ChatType.DM),
                text=text,
                conversation=session_id,
            )
        )
        await handle.result()
        await hub.wait_idle("host")
        return {
            "submitted": True,
            "session_id": session_id,
            "text": "\n".join(part for part in collected if part).strip(),
            "tool_steps": steps["tools"],
        }
    finally:
        try:
            await teardown()
        except Exception:  # noqa: BLE001 - 收尾不抛
            pass
