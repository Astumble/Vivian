"""Host wiring for an explicitly selected, existing V27 disposable database."""
from pydantic_core import to_jsonable_python

from . import MEMORY, Registry
from .journal import JournalMemory
from .release import ReleaseLab


class RehearsalMemory(JournalMemory):
    def __init__(self, ctx):
        if set(ctx.scope.readable) != {ctx.scope.project_id} or ctx.scope.privacy != 2:
            raise PermissionError("INVALID_LAB_SCOPE")
        self.lab = ReleaseLab.open(ctx.database, ctx.scope.project_id)
        super().__init__(ctx, ctx.turns)
        self.recover()

    @property
    def engine(self):
        return self.lab.status()["mode"]

    def activate(self, *args, **kwargs):
        raise PermissionError("HOST_APPROVAL_ONLY")

    def rollback(self, *, confirm=False, revision=None):
        self.lab.rollback(expected_revision=revision, confirm=confirm)
        return self.engine

    def search(self, query, limit=5, *, as_of=None, sparse_only=False):
        if sparse_only:
            return super().search(query, limit, sparse_only=True)
        before = self.lab.status()
        result = self.lab.search(query)
        after = self.lab.status()
        if before["revision"] != after["revision"] or before["pending"] or after["pending"]:
            result = dict(mode="sparse", fallback="SWITCH_IN_PROGRESS",
                          hits=self.lab.memory.recall(query, "")[0])
        mode = result["mode"]
        algorithm = {"plugin": "dense-v17", "bundle": "fusion-v22",
                     "engine": "personal-v1", "sparse": "sparse"}[mode]
        index = before["index"] if mode in ("plugin", "bundle") else None
        self.trace = dict(engine=mode, revision=after["revision"], algorithm=algorithm,
                          index_generation=index["index_generation"] if index else None,
                          simulated=True, fallback=result["fallback"])
        return to_jsonable_python(result["hits"][:max(0, limit)])


def rehearsal_registry(database, project):
    ReleaseLab.open(database, project)
    return Registry().register(MEMORY, RehearsalMemory).freeze()


def retrieve(memory, query, note):
    """Keep source filtering and thread continuity in the normal Memory.recall path."""
    engine = memory.engine
    hits, previous = memory.recall(query, note)
    trace = getattr(memory, "trace", dict(engine=engine))
    return hits, previous, trace


def advance_background(memory, turns, run, **resources):
    """Host passes current snapshots from either entry and a trusted, single-step handler."""
    states = {turn.get("status") for turn in turns}
    if "cancelling" in states:
        foreground = "cancel"
    elif "waiting" in states:
        foreground = "approval"
    elif states - {"completed", "cancelled", "failed", "interrupted"}:
        foreground = "busy"
    else:
        foreground = "idle"
    return memory.scheduler.tick(run, foreground=foreground, **resources)
