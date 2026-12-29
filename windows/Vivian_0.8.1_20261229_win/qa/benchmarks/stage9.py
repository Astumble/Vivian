"""Run the V28 process checks and emit only non-sensitive verification data on stdout."""
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]


class Evidence:
    def __init__(self):
        self.cases = []
        self.flow = {}

    def pytest_runtest_logreport(self, report):
        if report.when != "call":
            return
        self.cases.append({"test": report.nodeid.split("::")[-1], "outcome": report.outcome})
        for name, value in report.user_properties:
            if name in ("http", "stdio", "requests", "after_rollback"):
                self.flow[name] = value


def main():
    evidence = Evidence()
    with redirect_stdout(sys.stderr):
        code = pytest.main(["-c", str(ROOT / "pytest.ini"), "-q", "--tb=short",
                            str(ROOT / "tests/v7/test_v28_integration.py")], plugins=[evidence])
    if code:
        return int(code)
    from vivian_agent import __version__
    if not evidence.flow or not all(c["outcome"] == "passed" for c in evidence.cases):
        raise RuntimeError("INCOMPLETE_ACCEPTANCE")
    print(json.dumps(dict(version=__version__, python=sys.version.split()[0],
                          model="loopback-simulator", data="synthetic", production_approval=False,
                          flow=evidence.flow, passed=len(evidence.cases), cases=evidence.cases),
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
