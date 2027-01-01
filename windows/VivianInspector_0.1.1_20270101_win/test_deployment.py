"""按明确的测试台部署位置检查桌面和独立 M01 两个入口。"""
from pathlib import Path
import re
import unittest

from runtime import BASE, ROOT, PYTHON, TRAIN, inventory


class DeploymentTests(unittest.TestCase):
    def test_launcher_models_and_m01_assets_use_the_paired_version(self) -> None:
        self.assertEqual(ROOT, BASE.parent / "Vivian_0.8.3_20270101_win")
        for entry in (ROOT/"Vivian.exe", PYTHON, PYTHON.with_name("pythonw.exe"), TRAIN):
            self.assertTrue(entry.is_file(), entry)
        self.assertEqual({k: v["missing"] for k, v in inventory(ROOT).items() if v["missing"]}, {})

    def test_live_renderer_and_launcher_are_inspector_local(self) -> None:
        launcher = (BASE/"Launcher.cs").read_text("utf8")
        self.assertNotIn("VivianAgent", launcher)
        self.assertTrue((BASE/".venv/Scripts/pythonw.exe").is_file())
        scripts = re.findall(r'<script src="([^"]+)"', (BASE/"view.html").read_text("utf8"))
        lab = BASE / "field"
        self.assertTrue((lab / "index.html").is_file())
        for item in re.findall(r'(?:href|src)="([^"]+)"', (lab/"index.html").read_text("utf8")):
            if not item.startswith("qrc:"):
                self.assertTrue((lab/item).is_file(), item)
        self.assertNotIn("VivianAgent/", (BASE/"view.html").read_text("utf8"))
        for file in ("scope_charts.js", "specialists.js"):
            self.assertIn(lab/file, [(BASE/s).resolve() for s in scripts if not s.startswith("qrc:")])
            self.assertTrue((lab/file).is_file())
