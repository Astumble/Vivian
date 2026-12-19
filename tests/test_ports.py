"""无宿主模式下的端口共享行为。"""
from vivian_agent.infrastructure.memory import MemoryConfig, MemoryTelemetry
from vivian_agent.extensions.agents.fake_agent import EchoProvider
from vivian_agent.ports.agents import ConfigProvider, Telemetry, LLMProvider


def exercise(config: ConfigProvider, telemetry: Telemetry, provider: LLMProvider):
    """两种调用方式必须给出相同的文本。"""
    assert config.get("unknown") is None
    text = config.get("greeting") or "hi"
    assert provider.chat(text) == "".join(provider.stream(text))
    telemetry.record("characters", len(text))


def test_ports():
    """只使用隔离替身。"""
    telemetry = MemoryTelemetry()
    exercise(MemoryConfig({"greeting": "你好"}), telemetry, EchoProvider())
    assert telemetry.counters == {"characters": 2}
