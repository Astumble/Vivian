"""
接口探针：真实 raven.core.runtime.SwapCoordinator 是否存在、签名与源码一致。

所属层：测试（tests_ours）。
说明：这是**接口核对**，不是热替换实测（SwapCandidate 需要活 RavenRuntime）。
"""

from __future__ import annotations

import pytest

from vivian_agent.versioning.selfcheck import probe_swap_coordinator


def test_swap_coordinator_interface_matches_the_source() -> None:
    """SwapCoordinator 存在、六个方法齐全、begin/abort 可被驱动。"""
    report = probe_swap_coordinator()
    if not report.get("available"):
        pytest.skip(f"raven.core.runtime 不可用: {report.get('reason')}")
    assert report["methods"] == ["begin", "abort", "stage", "take", "release", "track"]
    assert "min_interval_s" in report["signature"]
    assert report["generation"] == 1
