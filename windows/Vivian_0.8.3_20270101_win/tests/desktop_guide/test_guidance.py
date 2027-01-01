"""No real desktop capture or input. Handles are fixture-only."""

import time

import pytest


@pytest.fixture
def desk(monkeypatch):
    from native_app.interaction import desktop, guide

    app = desktop.Desk()
    stamp = (2, 3, "test", "sample", "test window", "practice")
    entry = (11, "Edit", (10, 20, 200, 60), "", 0)
    monkeypatch.setattr(desktop.win, "process", lambda h: stamp)
    monkeypatch.setattr(desktop.gui, "IsIconic", lambda h: False)
    monkeypatch.setattr(desktop.win, "controls", lambda h, z: ({"11": entry}, []))
    monkeypatch.setattr(guide.Guide, "start", lambda self: True)
    monkeypatch.setattr(
        guide.gui, "ClientToScreen", lambda h, point: (100 + point[0], 200 + point[1])
    )
    monkeypatch.setattr(guide.gui, "GetClientRect", lambda h: (0, 0, 440, 330))
    key = app.pin(55)
    yield app, key
    app.close()


def test_l1_exclusive_scope_and_revocation(desk):
    app, key = desk
    action = dict(window=key, action="click", target="11")
    app.authorize([key], 0)
    assert app.plan([action])["status"] == "observe" and app.guide is None
    app.authorize([key], 1)
    assert app.plan([action, action])["status"] == "guide"
    marker = app.guide
    assert marker.targets(99) == []
    assert marker.targets(55) == [(1, (110, 220, 300, 260))]
    app.revoke()
    assert app.guide is None and marker.targets(55) == []


def test_l1_target_changed_or_expired_hides_highlight(desk, monkeypatch):
    from native_app.interaction import guide

    app, key = desk
    app.authorize([key], 1)
    app.plan([dict(window=key, action="click", target="11")])
    marker = app.guide
    marker.until = time.monotonic() - 0.1
    assert not marker.targets(55)
    app.plan([dict(window=key, action="click", target="11")])
    marker = app.guide
    monkeypatch.setattr(guide.win, "controls", lambda h, z: ({}, [(10, 20, 200, 60)]))
    assert not marker.targets(55)
    assert marker.stopped.is_set()


def test_model_read_grant_expires_even_without_console_polling(desk):
    app, key = desk
    app.authorize([key], 1, agent=True)
    assert app.observe(key, model=True)["targets"][0]["id"] == "11"
    app.expires = time.monotonic() - 1
    with pytest.raises(PermissionError):
        app.observe(key, model=True)
    assert not app.grants


@pytest.mark.parametrize(("kind", "value"), [("app", "SAMPLE.exe"), ("title", "St Win")])
def test_local_exclusions_clear_grants_and_survive_restart(desk, tmp_path, kind, value):
    from native_app.interaction.desktop import Desk

    app = Desk(tmp_path)
    other = Desk(tmp_path / "separate")
    try:
        key = app.pin(55)
        app.authorize([key], 2, agent=True)
        approval = app.plan([dict(window=key, action="click", target="11")])
        with pytest.raises(PermissionError):
            app.exclude(kind, value, True, False)
        assert app.pending
        app.exclude(kind, value, True, True)
        assert not app.windows and not app.grants and not app.pending
        assert "exclusions" not in app.status(model=True)
        with pytest.raises(PermissionError):
            app.confirm(approval["token"], True)
        with pytest.raises(PermissionError):
            app.pin(55)
        app.close()
        app = Desk(tmp_path)
        assert len(app.status()["exclusions"]) == 1
        with pytest.raises(PermissionError):
            app.pin(55)
        assert other.pin(55)
        app.exclude(kind, value, False, True)
        assert not app.grants and not app.windows and app.pin(55)
        assert not Desk(tmp_path).status()["exclusions"]
    finally:
        app.close()
        other.close()


def test_exclusions_validate_paths_and_cannot_enable_built_in_denials(desk):
    from native_app.interaction import windows as win

    app, key = desk
    for kind, pattern in (
        ("exe", "abc"),
        ("title", "\n"),
        ("app", r"C:\test.exe"),
        ("app", "*"),
        ("title", "x" * 81),
        ("app", False),
    ):
        with pytest.raises(ValueError):
            app.exclude(kind, pattern, True, True)
    assert key in app.windows
    app.exclude("app", "msedge", True, True)
    app.exclude("app", "msedge", False, True)
    assert "msedge" in win.BLOCK


def test_late_local_ocr_cannot_restore_an_excluded_preview(desk, monkeypatch):
    from native_app.interaction import desktop

    app, key = desk
    monkeypatch.setattr(desktop.win, "capture", lambda *args: "fixture")

    def recognize(_png):
        app.exclude("title", "test", True, True)
        return "discard stale preview"

    monkeypatch.setattr(desktop.win, "ocr", recognize, raising=False)
    with pytest.raises(PermissionError):
        app.observe(key, preview=True, ocr=True)
    assert not app.windows


@pytest.mark.parametrize("scale",[1,1.5,2])
def test_markers_follow_only_the_authorized_control_on_resize(desk,monkeypatch,scale):
    from native_app.interaction import guide

    app, key=desk
    app.authorize([key],1)
    app.plan([dict(window=key, action="click", target="11")])
    marker = app.guide
    offset=(-1900,-200)
    monkeypatch.setattr(guide.gui,"ClientToScreen",
                        lambda h,p:(p[0]+offset[0],p[1]+offset[1]))
    for j in range(5):
        rect=tuple(round(v*scale) for v in (16+j*12,22+j*3,110+j*12,45+j*3))
        fresh=(11,"Edit",rect,"",0)
        monkeypatch.setattr(guide.win,"controls",lambda h,z:({"11":fresh},[]))
        assert marker.targets(55)==[(1,tuple(v+offset[i%2] for i,v in enumerate(rect)))]
    monkeypatch.setattr(guide.win,"controls",lambda h,z:({"11":(929,"Edit",rect,"",0)},[]))
    assert not marker.targets(55) and marker.stopped.is_set()
