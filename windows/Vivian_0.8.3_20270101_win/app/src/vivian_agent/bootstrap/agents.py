"""仅装配可信源码中的扩展，不导入工作区内的可执行代码。"""
from dataclasses import dataclass
from functools import partial
import re
from typing import Callable

from vivian_agent.extensions.agents import bridge, fake_agent, streaming
from vivian_agent.infrastructure.chat_provider import ChatProvider
from vivian_agent.infrastructure.profiles import profiles
from vivian_agent.infrastructure.windows_secrets import WindowsSecrets


@dataclass(frozen=True)
class AgentSpec:
    name: str
    label: str
    run: Callable
    cancellable: bool = True

    def __post_init__(self):
        if (not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", self.name) or not self.label.strip()
                or not callable(self.run) or type(self.cancellable) is not bool):
            raise ValueError("invalid agent specification")


# 扩展入口。导入实现后在此添加一项即可。
EXTENSIONS = (AgentSpec("fake", "离线助手 · 审批演练", fake_agent.run),)


def install(service):
    from vivian_agent.extensions.agents.vivian import run
    service.register("vivian", "Vivian · DeepSeek Harness", partial(run, service.wb))
    for spec in EXTENSIONS:
        service.register(spec.name, spec.label, spec.run, spec.cancellable)
    bridge.register_bridges(service)
    for profile in profiles():
        if "stream-" + profile.name in service.registry or "stream-" + profile.name in service.wb.flows.adapters:
            continue
        label = f"流式 · {profile.name} · {profile.model} · {profile.endpoint}"
        factory = partial(make_provider, profile)
        service.register("stream-" + profile.name, label, partial(streaming.run, service.wb, factory))
        service.transports["stream-" + profile.name] = "chat-completions"


def make_provider(profile):
    """仅在已确认的后台任务中访问本应用的凭据。"""
    return ChatProvider(profile, WindowsSecrets())
