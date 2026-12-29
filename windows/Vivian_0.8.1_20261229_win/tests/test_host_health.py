"""健康检查同时保留切换状态和在途请求数。"""
from types import SimpleNamespace

from vivian_agent.runtime_host import RuntimeHost


def test_status_keeps_both_running_turns_and_swap_flag():
    host = RuntimeHost.__new__(RuntimeHost)
    host.current = {"runtime": SimpleNamespace(loop=object())}
    host.coordinator = SimpleNamespace(generation=2, in_flight=True)
    host.engine = SimpleNamespace(in_flight=0, serving=True, generation=2,
                                  turns_served=8, total_steps=16, last_turn=None)
    host.port = 18793
    host.started_at = "now"
    status = host.health()
    assert status["swap_in_flight"] is True
    assert status["in_flight"] == 0
    host.engine.in_flight = 3
    host.coordinator.in_flight = False
    status = host.health()
    assert status["in_flight"] == 3 and status["swap_in_flight"] is False
