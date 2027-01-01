"""Host-owned composition. No discovery from user files, prompts or model output."""
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from contracts.v1 import Scope
from .ports import MEMORY, ENCODER, Port, MemoryService


@dataclass(frozen=True)
class Context:
    database: Path
    scope: Scope
    dependencies: Mapping[Port, object]
    turns: object | None = None


@dataclass(frozen=True)
class Provider:
    build: Callable
    requires: tuple[Port, ...]


class Registry:
    """One factory per versioned port. Services live only for this open() call."""
    def __init__(self):
        self._entries = {}
        self._frozen = False

    def register[T](self, port: Port[T], build: Callable[[Context], T], *, requires=()):
        if self._frozen:
            raise RuntimeError("FROZEN_REGISTRY")
        if any(p.name == port.name for p in self._entries) or port in requires:
            raise ValueError("DUPLICATE_OR_SELF_DEPENDENCY")
        if not callable(build):
            raise TypeError("INVALID_PROVIDER")
        self._entries[port] = Provider(build, tuple(requires))
        return self

    def freeze(self):
        done, active = set(), set()

        def visit(port):
            if port in active:
                raise ValueError("DEPENDENCY_CYCLE")
            if port not in self._entries:
                raise ValueError("MISSING_PROVIDER")
            if port not in done:
                active.add(port)
                for dependency in self._entries[port].requires:
                    visit(dependency)
                active.remove(port)
                done.add(port)

        visit(MEMORY)
        for port in self._entries:
            visit(port)
        self._frozen = True
        return self

    @property
    def names(self):
        return tuple(sorted(port.name for port in self._entries))

    def open(self, database: Path, scope: Scope, *, turns=None) -> MemoryService:
        if not self._frozen:
            raise RuntimeError("UNSEALED_REGISTRY")
        instances = {}

        def resolve(port):
            if port not in instances:
                entry = self._entries[port]
                deps = {key: resolve(key) for key in entry.requires}
                obj = entry.build(Context(database, scope, MappingProxyType(deps), turns))
                if not isinstance(obj, port.interface):
                    raise TypeError("INVALID_PROVIDER_RESULT")
                instances[port] = obj
            return instances[port]

        memory = resolve(MEMORY)
        if (memory.project != scope.project_id or set(memory.projects) != set(scope.readable)
                or set(memory.writable) != set(scope.writable)):
            raise PermissionError("PROVIDER_SCOPE_MISMATCH")
        return memory


def sqlite_memory(ctx: Context):
    from ..memory import Memory
    if ctx.turns is not None:
        from .journal import JournalMemory
        memory = JournalMemory(ctx, ctx.turns)
        memory.recover()
        return memory
    return Memory(ctx.database, ctx.scope.project_id, shared=ctx.scope.readable,
                  writable=ctx.scope.writable, ceiling=ctx.scope.privacy)


DEFAULT_REGISTRY = Registry().register(MEMORY, sqlite_memory).freeze()
