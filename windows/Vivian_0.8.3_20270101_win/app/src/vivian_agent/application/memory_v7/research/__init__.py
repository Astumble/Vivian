"""Host-only bounded experiments with declarative candidates."""
from collections import deque
from copy import deepcopy
from threading import Lock
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .worker import nearest


class Study:
    def __init__(self, lab, allow_fixed_worker, max_attempts, timeout_ms):
        if type(timeout_ms) is not int or not 1 <= timeout_ms <= 5000:
            raise ValueError("INVALID_TIMEOUT")
        self._timeout = timeout_ms / 1000
        if type(allow_fixed_worker) is not bool or type(max_attempts) is not int or not 1 <= max_attempts <= 8:
            raise ValueError("INVALID_LIMITS")
        self._enabled = allow_fixed_worker
        self._remaining = max_attempts
        self._lab = lab
        self._records = deque(maxlen=32)
        self._lock = Lock()

    def history(self, reason=None):
        with self._lock:
            return [deepcopy(r) for r in self._records if reason is None or r["reason"] == reason]

    def run(self, name):
        with self._lock:
            leaves = self._lab.routing_case(name)
            truth = min((abs(x), i, j) for i, leaf in enumerate(leaves) for j, x in enumerate(leaf))[1:]
            baseline = nearest(leaves, 1)
            if baseline == truth:
                raise ValueError("NO_FAILURE")
            order = sorted(range(len(leaves)), key=lambda i: abs(sum(leaves[i])/len(leaves[i])))
            needed = order.index(truth[0]) + 1
            record = dict(case=name, baseline=0, state="proposed", reason="PROPOSAL_ONLY", attempts=0,
                          target_branch_rank=needed, dataset="E1-routing-v1",
                          hypothesis="首个分支漏掉最近点，增加一个候选分支再比较。",
                          candidate={"leaves": min(2, needed)})
            if self._enabled and self._remaining:
                self._remaining -= 1
                record.update(attempts=1)
                try:
                    observed = self._execute(leaves, record["candidate"]["leaves"])
                except subprocess.TimeoutExpired:
                    record.update(state="failed", reason="TIMEOUT")
                except (OSError, subprocess.CalledProcessError, ValueError):
                    record.update(state="failed", reason="WORKER_UNAVAILABLE")
                else:
                    matched = observed == list(truth)
                    record.update(state="measured" if matched else "failed", matched=int(matched),
                                  reason="MATCH" if matched else "NEIGHBOR_MISSED")
            elif self._enabled:
                record.update(reason="LIMIT")
            self._records.append(record)
            return deepcopy(record)

    def _execute(self, leaves, count):
        # Only the trusted, static kernel is executable. No extensible scripts or arbitrary arguments.
        with TemporaryDirectory() as folder:
            worker = Path(folder) / "worker.py"
            worker.write_bytes(Path(__file__).with_name("worker.py").read_bytes())
            env = {"TEMP": folder, "TMP": folder}
            if os.name == "nt":
                env["SystemRoot"] = os.environ["SystemRoot"]
            proc = subprocess.run([sys.executable, "-I", "-S", "-B", str(worker)],
                                  input=json.dumps([leaves, count]), text=True, encoding="utf8",
                                  capture_output=True, env=env, cwd=folder, timeout=self._timeout, check=True)
            return json.loads(proc.stdout)
