import json
from unittest.mock import Mock

import pytest

from vivian_agent.shared.errors import WorkbenchError
from vivian_agent.workbench.sidebar_state import preferences, save
from native_app.page_packages import discover
from native_app.plugin_registry import Registry, validate
from vivian_agent.workbench.records import Records


@pytest.mark.parametrize("page", ["notes", "flow", "versions", "skills", "unknown", []])
def test_fixed_pages(tmp_path, page):
    with pytest.raises(WorkbenchError):
        save(tmp_path, {"hidePage": page})


@pytest.mark.parametrize("page", ["plugins", "explore", "plan", "evolution", "interaction"])
def test_detach_page(tmp_path, page):
    save(tmp_path, {"hidePage": page})
    save(tmp_path, {"rail": 92, "hiddenPages": []})
    assert preferences(tmp_path) == {"rail": 92, "hiddenPages": [page]}
    assert save(tmp_path, {"showPage": page}) == {"rail": 92}


def test_manifest_only(tmp_path, monkeypatch):
    from native_app import page_packages

    dist = tmp_path / "vivianagent_page_focus-1.2.0.dist-info"
    dist.mkdir()
    manifest = dist / "vivianagent_page.json"
    sample = dict(name="专注", version="1.2.0", id="focus", api=1, widgets=["timer"])
    monkeypatch.setattr(page_packages, "locations", lambda: [tmp_path])
    for bad in (dict(sample, script="x"), dict(sample, id="wrong"), dict(sample, version="1.1.0")):
        manifest.write_text(json.dumps(bad), "utf8")
        assert not discover(validate)
    manifest.write_bytes(b"x" * 8200)
    assert not discover(validate)
    manifest.write_text(json.dumps(sample), "utf8")
    reg = Registry(Records(tmp_path), Mock())
    assert reg.request({"action":"discover"})["pages"] == [sample]
    assert not reg.path.exists()
    assert reg.request(dict(action="install", manifest=sample))["ok"]
    assert reg.request(dict(action="disable", id="focus"))["items"][-1]["enabled"] is False
    assert reg.request(dict(action="enable", id="focus"))["items"][-1]["enabled"] is True
