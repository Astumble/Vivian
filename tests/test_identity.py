"""用临时目录验证 R11 数据访问和页面包兼容，不读取真实工作区或凭据。"""
import json

from native_app.page_packages import discover
from native_app.plugin_registry import validate
from vivian_agent import config
from vivian_agent.infrastructure.profiles import profile_directory
from vivian_agent.infrastructure.windows_secrets import target
from vivian_agent.shared.identity import PRODUCT_NAME, R11_NAMESPACE


def test_existing_data_stays_in_place(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("FUSION_WORKSPACE", raising=False)
    monkeypatch.setattr(config, "SETTINGS", {})
    for namespace in (PRODUCT_NAME, R11_NAMESPACE, PRODUCT_NAME):
        home = tmp_path / namespace
        if (tmp_path / R11_NAMESPACE).exists() or namespace == R11_NAMESPACE:
            (home / "Workspace").mkdir(parents=True)
            (home / "providers").mkdir()
        assert config.desktop_workspace(None) == home / "Workspace"
        assert profile_directory() == home / "providers"
        assert target("stream-example") == namespace + "/stream-example"
    assert config.desktop_workspace(tmp_path) == tmp_path


def test_previous_page_package(tmp_path):
    prefix = R11_NAMESPACE.lower() + "_page"
    dist = tmp_path / (prefix + "_focus-1.0.0.dist-info")
    dist.mkdir()
    sample = dict(name="专注", version="1.0.0", id="focus", api=1, widgets=["timer"])
    manifest = dist / (prefix + ".json")
    manifest.write_text(json.dumps(sample), "utf8")
    assert discover(validate, [tmp_path]) == [sample]
    manifest.write_text(json.dumps(dict(sample, script="forbidden")), "utf8")
    assert not discover(validate, [tmp_path])
