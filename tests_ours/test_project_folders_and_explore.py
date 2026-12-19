from pathlib import Path

import pytest

from vivian_agent.service import LocalService
from vivian_agent.ui import routes


@pytest.fixture
def service(tmp_path):
    return LocalService(tmp_path, host_url="http://127.0.0.1:9")


def test_copies_body_and_moves_note_without_replacing_existing_id(service):
    folder = routes.handle_post(service, "/api/files/folders", {"name": "项目甲"})
    assert folder == {"ok": True, "path": "项目甲"}
    assert (service.workbench.workspace / folder["path"]).is_dir()
    note = routes.handle_post(service, "/api/notes", {"title": "原件"})["note"]
    original_id = note["meta"]["id"]
    path = "/api/notes/" + original_id
    updated = routes.handle_patch(service, path, {"task": "正文", "context": "上下文",
                                                 "folder": "项目甲", "visibility": "pinned"})
    assert updated["note"]["meta"]["id"] == original_id
    assert updated["note"]["meta"]["zone_id"] == note["meta"]["zone_id"]
    assert updated["note"]["meta"]["pinned"]
    copied = routes.handle_post(service, path + "/duplicate", {})["note"]
    assert copied["meta"]["id"] != original_id
    assert copied["meta"]["folder"] == "项目甲"
    assert not copied["meta"]["pinned"]
    assert copied["tabs"]["task"] == "正文"
    assert copied["tabs"]["context"] == "上下文"
    assert routes.handle_patch(service, path, {"folder": ""})["note"]["meta"]["folder"] == ""
    assert routes.handle_delete(service, "/api/notes/" + copied["meta"]["id"])["ok"]
    assert routes.handle_get(service, path)["ok"]
    assert (service.workbench.workspace / "项目甲").is_dir()


def test_folders_reject_absolute_reserved_and_escaping_paths(service):
    for parent, name in [("../", "escape"), ("C:/", "escape"), ("/", "escape"),
                         ("", "../escape"), ("", "CON"), ("", ".git"), ("", "a:b")]:
        assert not routes.handle_post(service, "/api/files/folders", {"parent": parent, "name": name})["ok"]
    note_id = routes.handle_post(service, "/api/notes", {})["note"]["meta"]["id"]
    assert not routes.handle_patch(service, f"/api/notes/{note_id}", {"folder": "../"})["ok"]
    assert not routes.handle_patch(service, f"/api/notes/{note_id}", {"folder": "不存在"})["ok"]
    assert routes.handle_get(service, f"/api/notes/{note_id}")["note"]["meta"]["folder"] == ""


def test_sidebar_prefs_are_separate_from_edge_visibility(service):
    saved = routes.handle_post(service, "/api/ui/sidebars", {"rail": 999, "tree": 212, "rightClosed": True})
    assert saved["settings"] == {"rail": 160, "tree": 212, "rightClosed": True}
    assert routes.handle_get(service, "/api/ui/sidebars") == saved
    routes.handle_post(service, "/api/ui/edge-visibility", {"visible": False})
    assert routes.handle_get(service, "/api/ui/sidebars") == saved


def test_static_radar_access_is_limited_to_packaged_frontend():
    for url in ("/radar/", "/radar/classic/", "/radar/en/", "/radar/assets/app.js",
                "/radar/data/latest-24h.json?t=123", "/radar/assets/icons/favicon-32.png"):
        asset, _ = routes.static_asset(url)
        assert (Path(routes.__file__).parent / asset).is_file()
    for url in ("/radar/../index.html", "/radar/assets/../../index.html", "/radar/data/paid-source-state.json",
                "/radar/assets/.env", "/radar/scripts/update_news.py"):
        assert routes.static_asset(url) is None
