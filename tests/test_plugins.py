"""Hot activation, per-workspace persistence and capability limits."""
from unittest.mock import Mock

import pytest

from vivian_agent.workbench.records import Records
from native_app.plugin_registry import Registry


SAMPLE = dict(api=1, name="自习", id="study", version="1.2.0", widgets=["timer"], minutes=30)


def test_install_and_restore(tmp_path):
    records = Records(tmp_path)
    room = Mock()
    reg = Registry(records, room)
    assert not reg.path.exists()
    install = dict(action="install", manifest=SAMPLE)
    assert reg.request(install)["ok"]
    assert not reg.request(install)["ok"]
    assert reg.request(dict(action="disable", id="study"))["ok"]
    reg = Registry(records, room)
    assert not reg.request(dict(action="list"))["items"][1]["enabled"]
    assert reg.request(dict(action="enable", id="study"))["items"][1]["enabled"]
    assert len(reg.request(dict(action="remove", id="study"))["items"]) == 1
    room.suspend.assert_not_called()


def test_live_lifecycle(tmp_path):
    room = Mock()
    reg = Registry(Records(tmp_path), room)
    reg.request({}, stage=True)
    room.request.assert_called_once_with({})
    assert reg.request(dict(action="disable", id="live2d"))["ok"]
    room.suspend.assert_called_once()
    assert not reg.request({}, stage=True)["ok"]
    assert reg.request(dict(action="remove", id="live2d"))["items"] == []
    reg = Registry(Records(tmp_path), room)
    assert not reg.request({}, stage=True)["ok"]
    assert reg.request(dict(action="restore"))["items"][0]["enabled"]
    reg.request({}, stage=True)
    assert room.request.call_count == 2


@pytest.mark.parametrize("patch", [
    {"id": "../file"}, {"api": True}, {"name": "<svg>"}, {"script": "test"},
    {"widgets": ["live2d"]}, {"id": "live2d"}, {"widgets": [["timer"]]},
    {"accent": "url(file)"}, {"accent": "#FFFFFF"}, {"minutes": True}, {"minutes": 181}, {"name": "a"*9000},
])
def test_invalid_manifest(tmp_path, patch):
    reg = Registry(Records(tmp_path), Mock())
    assert not reg.request(dict(action="install", manifest={**SAMPLE, **patch}))["ok"]
    assert not reg.path.exists()
