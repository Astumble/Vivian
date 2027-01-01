"""版本交付检查。验证文件归属、真实入口、可迁移配置和冻结的记忆样例。"""
from hashlib import sha256
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def test_project_root_contains_only_entrypoints_and_project_metadata():
    required = {
        ".gitignore", "README.md", "pytest.ini", "package.json", "package-lock.json",
        "Vivian.exe", "Vivian.cmd", "Configure-Keys.cmd", "Interaction.vbs", "Live2D.vbs", "vivian.py",
    }
    files = {file.name for file in ROOT.iterdir() if file.is_file()}
    assert required <= files
    # Local .env and user notes are not distribution files. Track engineering files only.
    assert not {name for name in files - required if Path(name).suffix.lower() in
                {".py", ".mjs", ".cs", ".yml", ".lock", ".ps1", ".cmd", ".vbs", ".json"}}


def test_dynamic_plugins_and_local_launchers_resolve():
    patch = ROOT / "harness/vivian/vivian.patch.yml"
    plugins = re.findall(r"^\s*name:\s+\./(\S+\.mjs)\s*$", patch.read_text("utf8"), re.M)
    assert set(plugins) == {"guard.mjs", "interaction-tool.mjs", "live2d-tool.mjs",
                            "conversation-tool.mjs", "computer-status.mjs", "specialist-tool.mjs"}
    assert all((patch.parent / name).is_file() for name in plugins)
    for name in ("Interaction.vbs", "Live2D.vbs", "Vivian.cmd", "Configure-Keys.cmd"):
        scripts = re.findall(r"([\w./\\-]+\.py)\b", (ROOT / name).read_text("utf8"))
        assert scripts and all((ROOT / path.replace(chr(92), "/")).is_file() for path in scripts)
    assert (ROOT / "qa/interaction/Verify-Interaction.cmd").is_file()


def test_benchmark_uses_unchanged_corpus_and_dependency_locks():
    from qa.retrieval.corpus import LEGACY
    from vivian_agent.application.memory_lab import DATASET
    manifest = json.loads((ROOT / "qa/retrieval/manifest.json").read_bytes())
    assert LEGACY == DATASET == ROOT / "qa/retrieval/memory_cases.json"
    assert sha256(DATASET.read_bytes()).hexdigest() == manifest["sha256"]["memory_cases.json"]
    assert all((ROOT / "requirements" / name).is_file()
               for name in ("desktop.lock", "requirements.txt", "requirements.lock"))


def test_m01_launchers_use_this_version():
    for name, mode in (("启动模型观察台.cmd", True), ("启动向量工作台.cmd", False)):
        script = (ROOT / "qa/M01" / name).read_text("utf-8")
        assert r'pushd "%~dp0..\.."' in script
        assert r'set "PY=.venv\Scripts\python.exe"' in script
        assert r'"qa\M01\vector_lab\run.py"' in script
        assert ("--specialists" in script) is mode
    assert (ROOT / "qa/M01/vector_lab/run.py").is_file()
