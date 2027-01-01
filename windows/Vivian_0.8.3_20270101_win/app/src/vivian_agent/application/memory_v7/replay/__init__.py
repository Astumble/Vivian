"""Host-owned synthetic rehearsal. No live database, model, tools or callbacks."""
from dataclasses import dataclass
from threading import RLock

from contracts.v1 import Scope
from ..privacy import disclose

STAGES = ("E0", "E1", "E2", "E3", "E4")
PURPOSES = {"dense", "projection", "forest"}
SAMPLES = {
    "E0": ("人工例题：首字延迟",),
    "E1": ("合成例题：长会话定位", "合成例题：知识树归属"),
    "E2": ("回放：联系 case@example.invalid", "回放：普通记录", "仅限本地：禁止回放"),
    "E3": ("副本：服务端口", "副本：联系 case@example.invalid", "仅限本地：禁止复制"),
    "E4": ("影子：首字延迟", "影子：检索用时"),
}


@dataclass(frozen=True, slots=True)
class Sample:
    stage: str
    purpose: str
    text: str


class Replay:
    def __init__(self, project, ceiling, scope, maturity):
        if (not isinstance(scope, Scope) or scope.project_id != project or scope.purpose != "research"
                or type(maturity) is not int or maturity not in range(5)):
            raise PermissionError("RESEARCH_DENIED")
        self._stages = STAGES[:maturity + 1]
        self._ceiling = min(2, ceiling, scope.privacy)
        self._grants = {}
        self._audit = []
        self._lock = RLock()

    def _check(self, stage, purpose):
        if stage not in self._stages or purpose not in PURPOSES:
            raise PermissionError("REQUEST_DENIED")

    def grant(self, stage, purpose):
        with self._lock:
            self._check(stage, purpose)
            self._grants[stage, purpose] = object()
            self._audit.append(("grant", stage, purpose))

    def revoke(self, stage, purpose):
        with self._lock:
            self._check(stage, purpose)
            self._grants.pop((stage, purpose), None)
            self._audit.append(("revoke", stage, purpose))

    def audit(self):
        with self._lock:
            return tuple(self._audit)

    def research(self, *, allow_fixed_worker=False, max_attempts=3, timeout_ms=3000):
        from ..research import Study
        return Study(self, allow_fixed_worker, max_attempts, timeout_ms)

    def routing_case(self, name):
        """E1 synthetic leaf coordinates only. No prompts, project paths or private sources."""
        if not any(self.read("E1", "forest")):
            raise PermissionError("NO_SYNTHETIC_INPUT")
        cases = {"boundary": ((-5., -1.), (.1, 9.)),
                 "cross": ((-5., -1.), (2., 6.), (.1, 10.))}
        if name not in cases:
            raise ValueError("UNKNOWN_CASE")
        return cases[name]

    def read(self, stage, purpose):
        if stage == "E4":
            raise PermissionError("SHADOW_ONLY")
        yield from self._stream(stage, purpose)

    def _stream(self, stage, purpose):
        with self._lock:
            self._check(stage, purpose)
            token = self._grants.get((stage, purpose))
            if stage not in ("E0", "E1") and token is None:
                raise PermissionError("GRANT_REQUIRED")
        for text in SAMPLES[stage]:
            with self._lock:
                if self._grants.get((stage, purpose)) is not token:
                    raise PermissionError("REVOKED")
                clean = disclose(text, level=1, ceiling=self._ceiling)
                self._audit.append(("read" if clean else "skip", stage, purpose))
            if clean:
                yield Sample(stage, purpose, clean)

    def shadow(self, purpose):
        """Closed-loop synthetic self-retrieval. No external evaluator or host capabilities."""
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from ...memory import Memory
        from .. import Context
        from ..encoder import hash_encoder

        with TemporaryDirectory() as directory:
            m = Memory(Path(directory) / "shadow.db", "synthetic")
            scope = Scope(version="1", project_id=m.project, readable=(m.project,), writable=(m.project,),
                          purpose="learn", privacy=1, policy_version="shadow-v1")
            encoder = hash_encoder(Context(m.path, scope, {}))
            samples = {}
            for i, sample in enumerate(self._stream("E4", purpose)):
                key = str(i)
                m.record(key, sample.text, sample.text)
                samples[key] = sample.text
            if not samples:
                return dict(count=0, matched=0)
            snapshot = m.vectors.rebuild(encoder)
            if purpose == "dense":
                matched = sum(any(hit["id"] == key and "dense" in hit["routes"]
                                  for hit in m.dense.search(text, encoder)["hits"])
                              for key, text in samples.items())
            elif purpose == "projection":
                vectors = m.projection.train(snapshot)["vectors"]
                matched = sum(any(vectors[k]) for k in samples)
            else:
                members = m.forest.grow(snapshot, roots=samples)["members"]
                matched = sum(k in members[k] for k in samples)
            return dict(count=len(samples), matched=matched)
