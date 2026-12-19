"""
测试：M4.5 的 serving loop / in-flight drain / Busy / 代际 rebind。

所属层：测试（tests_ours）。
为什么用假回合执行器：drain 与并发语义可以完全脱离模型调试验证（不花模型调用、不联网）；
真实回合的端到端证据在 docs/m4-verification.md 的 M4.5 增补里（宿主实跑）。
"""

from __future__ import annotations

import asyncio
import threading
import time


class FakeAgentLoop:
    """最小 AgentLoop 替身：run() 常驻，stop() 退出。"""

    class _Sub:
        def set_submit(self, submit) -> None:  # noqa: ANN001 - 与真实接口同名
            self.submit = submit

    def __init__(self) -> None:
        self.subagents = self._Sub()
        self._running = True

    async def run(self) -> None:
        while self._running:
            await asyncio.sleep(0.05)

    def stop(self) -> None:
        self._running = False


def _runner(delay_s: float, calls: list[str]):
    """构造一个"睡 delay 秒然后返回"的假回合执行器，并记录调用。"""

    async def run(agent_loop, text: str, session_id: str) -> dict:
        calls.append(text)
        await asyncio.sleep(delay_s)
        return {"echo": text}

    return run


def _engine(delay_s: float, calls: list[str]) -> "object":
    """建一个不构造真实 spine 的引擎（测试专用）。"""
    from vivian_agent.serving import ServingEngine

    return ServingEngine(
        FakeAgentLoop(), turn_runner=_runner(delay_s, calls), drain_timeout_s=5.0, build_spine=False
    )


def test_single_turn_runs_and_counts_in_flight() -> None:
    """回合执行期间 in_flight=1，结束后归零（验收 5 的基础）。"""
    calls: list[str] = []
    engine = _engine(0.3, calls)
    engine.start()
    try:
        thread = threading.Thread(target=lambda: engine.run_turn("hi"))
        thread.start()
        time.sleep(0.1)
        assert engine.in_flight == 1
        assert engine.busy is True
        thread.join(timeout=5)
        assert engine.in_flight == 0
        assert calls == ["hi"]
    finally:
        engine.stop()


def test_drain_waits_until_turn_finishes() -> None:
    """drain 会真的等在途回合结束，然后返回 True（A 方案的 drain 语义）。"""
    calls: list[str] = []
    engine = _engine(0.4, calls)
    engine.start()
    try:
        worker = threading.Thread(target=lambda: engine.run_turn("slow"))
        worker.start()
        time.sleep(0.05)
        started = time.monotonic()
        assert engine.drain(5.0) is True
        elapsed = time.monotonic() - started
        assert elapsed >= 0.2, "drain 不应该提前返回"
        assert engine.in_flight == 0
        worker.join(timeout=5)
    finally:
        engine.stop()


def test_drain_timeout_reports_busy() -> None:
    """在途回合超过 drain 超时 ⇒ drain=False / swap_guard=busy（调用方必须重试）。"""
    calls: list[str] = []
    engine = _engine(0.6, calls)
    engine.start()
    worker = threading.Thread(target=lambda: engine.run_turn("very slow", timeout_s=10.0))
    try:
        worker.start()
        time.sleep(0.05)
        assert engine.drain(0.1) is False
        assert engine.swap_guard(0.1) == "busy"
        worker.join(timeout=10)  # 让回合自己跑完，再停引擎（避免停在 future 上）
        assert engine.in_flight == 0
    finally:
        engine.stop()


def test_swap_guard_ok_after_turn_completes() -> None:
    """回合结束后 swap_guard 变回 ok（drain 通过才允许替换）。"""
    calls: list[str] = []
    engine = _engine(0.2, calls)
    engine.start()
    try:
        engine.run_turn("short")
        assert engine.in_flight == 0
        assert engine.swap_guard(1.0) == "ok"
    finally:
        engine.stop()


def test_rebind_makes_next_turn_use_new_generation() -> None:
    """rebind 之后：下一个回合报告的代号是新的（新回合走新代）。"""
    calls: list[str] = []
    engine = _engine(0.05, calls)
    engine.start()
    try:
        first = engine.run_turn("before")
        assert first["generation"] == 1
        engine.rebind(FakeAgentLoop(), 2)
        second = engine.run_turn("after")
        assert second["generation"] == 2
    finally:
        engine.stop()


def test_concurrent_turns_are_all_counted() -> None:
    """两个并发回合 ⇒ in_flight 最多到 2，全部结束后归零。"""
    calls: list[str] = []
    engine = _engine(0.4, calls)
    engine.start()
    try:
        workers = [threading.Thread(target=lambda t=text: engine.run_turn(t)) for text in ("a", "b")]
        for worker in workers:
            worker.start()
        time.sleep(0.15)
        assert engine.in_flight == 2
        for worker in workers:
            worker.join(timeout=5)
        assert engine.in_flight == 0
        assert sorted(calls) == ["a", "b"]
    finally:
        engine.stop()
