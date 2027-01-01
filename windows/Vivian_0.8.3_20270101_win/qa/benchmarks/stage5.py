"""Two small offline experiments for the fifth milestone."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app/src"))

from contracts.v1 import Scope
from vivian_agent.application.memory import Memory
from vivian_agent.application.memory_lab import build_id
from vivian_agent.application.memory_v7.metric import fit_local


def axes():
    # Keep the coordinates fixed to separate V20's update from V18's projection.
    positives = [([1, 0, 0], 1.), ([-1, 0, 0], 1.), ([0, 1, 0], .5), ([0, -1, 0], .5)]
    before = fit_local([0, 0, 1], positives, [])
    after = fit_local([0, 0, 1], positives, [([1, 0, 0], 1.)])
    return [dict(variance=m.variance.tolist(), weights=m.weights.tolist(),
                 x=m.explain([1, 0, 0]), y=m.explain([0, 1, 0])) for m in (before, after)]


def trials():
    with TemporaryDirectory() as folder:
        m = Memory(Path(folder)/"synthetic.db", "demo")
        scope = Scope(version="1", project_id=m.project, readable=(m.project,), writable=(),
                      purpose="research", privacy=1, policy_version="v1")
        lab = m.replay(scope)
        trial = lab.research(allow_fixed_worker=True, max_attempts=2)
        trial.run("boundary")
        trial.run("cross")
        trial.run("cross")
        return trial.history()


if __name__ == "__main__":
    print(json.dumps(dict(build=build_id(), metric=axes(), trials=trials(), external_cost=0),
                     indent=2, ensure_ascii=False))
