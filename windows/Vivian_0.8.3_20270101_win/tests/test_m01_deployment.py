"""M01 两个入口在测试区与开发区使用同一台配套监测器。"""
from pathlib import Path


def test_standalone_m01_resolves_inspector_and_cpu_training() -> None:
    from qa.M01.vector_lab.scope_bridge import INSPECTOR
    from qa.M01.vector_lab.training_bridge import TRAINING_ROOT

    root = Path(__file__).resolve().parents[1]
    warehouse = root.parents[2] if root.parent.name == "current_test_version" else root.parents[1]
    assert INSPECTOR == root.parent / "VivianInspector_0.1.1_20270101_win"
    assert (INSPECTOR / "runtime.py").is_file()
    assert (TRAINING_ROOT / ".venv/Scripts/python.exe").is_file()
