import json
import pytest
from vivian_agent import build_info, config


def test_desktop_and_minimal_precedence(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "APP_ROOT", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", {"workspace": "configured", "minimal_home": "external"})
    monkeypatch.delenv("FUSION_WORKSPACE", raising=False)
    monkeypatch.delenv("FUSION_MINIMAL_HOME", raising=False)
    monkeypatch.setenv("FUSION_MINIMAL_PYTHON", "env/python.exe")
    assert config.desktop_workspace(None) == tmp_path / "configured"
    assert config.minimal_paths() == (tmp_path / "external", tmp_path / "env/python.exe")
    monkeypatch.setenv("FUSION_WORKSPACE", "dev")
    monkeypatch.setenv("FUSION_MINIMAL_HOME", "override")
    assert config.desktop_workspace(None) == tmp_path / "dev"
    assert config.desktop_workspace(tmp_path) == tmp_path
    assert config.minimal_paths()[0] == tmp_path / "override"


def test_packaged_runtime_precedence(tmp_path, monkeypatch):
    """模拟独立宿主与用户显式配置，避免打包后继续依赖原开发目录。"""
    monkeypatch.setattr(config.sys, "frozen", True, raising=False)
    monkeypatch.setattr(config, "SETTINGS", {})
    monkeypatch.delenv("FUSION_MINIMAL_PYTHON", raising=False)
    original = config.Path.is_file
    monkeypatch.setattr(config.Path, "is_file", lambda p: "vivian-raven" in p.parts or original(p))
    assert config.minimal_paths()[1] == config.Path("D:/Tools/vivian-raven/.venv/Scripts/python.exe").resolve()
    monkeypatch.setenv("FUSION_MINIMAL_PYTHON", str(tmp_path / "custom.exe"))
    assert config.minimal_paths()[1] == tmp_path / "custom.exe"


def test_contract_and_product_are_independent(tmp_path, monkeypatch):
    assert build_info.PRODUCT == "M" + ".".join(build_info.__version__.split(".")[:2])
    assert build_info.api_major() == 1
    monkeypatch.setattr(build_info, "ROOT", tmp_path)
    contract = tmp_path / "contracts/api/v1/openapi.json"
    contract.parent.mkdir(parents=True)
    contract.write_text(json.dumps({"servers": [{"url": "/api/v1"}], "info": {"version": "2.0.0"}}))
    with pytest.raises(ValueError, match="prefix"):
        build_info.api_major()
