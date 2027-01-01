"""工作版和测试副本的固定配套位置，不从其他版本中猜测。"""
from pathlib import Path

WORK = Path(__file__).resolve().parents[3]
IN_LAB = WORK.parent.name == "current_test_version" and WORK.parents[1].name == "VivianLab"
WAREHOUSE = WORK.parents[2] if IN_LAB else WORK.parents[1]
TOOLS = WAREHOUSE / "VivianLab/Test_Tools" if IN_LAB else WORK.parent
INSPECTOR = TOOLS / "VivianInspector_0.1.1_20270101_win"
TRAINING_ROOT = WAREHOUSE / "Simulation_Training_LLM_of_CPU"
