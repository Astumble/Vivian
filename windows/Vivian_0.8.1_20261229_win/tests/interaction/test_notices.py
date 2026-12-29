"""Task results are local generic notices, never speech from the pending queue."""

import time
import pytest
from test_host import request
from test_schedule import panel


def until(predicate, timeout=2):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return False


@pytest.mark.parametrize("success", [True, False])
def test_batch_notice_only_after_idle_and_audio_opt_in(panel, monkeypatch, success):
    host, s, sample = panel
    speech = s.speech

    def generate(*args, **kw):
        if not success:
            raise RuntimeError("synthetic test")
        return {"status": "pass"}

    monkeypatch.setattr(speech, "_render", generate)
    assert request(host, "settings.set", busy=True, cooldown=0)["ok"]
    assert request(host, "batch.start", texts=["练习一。"])["ok"]
    speech.batch.future.result(2)
    assert until(lambda: s.last_decision.get("action") == "delay")
    assert not s.caption
    request(host, "settings.set", busy=False)
    assert until(lambda: s.last_decision.get("action") == "proactive")
    assert s.last_decision["source"] == "batch"
    assert "预制" in s.caption and "练习一" not in s.caption
    assert s.last_decision["scene"] == ("success" if success else "failure")
    assert speech.job is None and not speech.player.active


def test_independent_desktop_done_and_model_ownership(panel, monkeypatch):
    host, s, _ = panel

    def finish(*args, **kwargs):
        s.desk.last = {"status": "done", "observations": [{"label": "窗口内容"}]}
        return s.desk.last

    monkeypatch.setattr(s.desk, "plan", finish)
    monkeypatch.setattr(s.desk, "confirm", finish)
    s.desk.owner = object()
    request(host, "desktop.confirm", token="approval", allow=True)
    time.sleep(0.28)
    assert not s.caption
    s.desk.owner = None
    request(host, "desktop.plan", steps=[])
    assert until(lambda: "桌面" in s.caption)
    assert "窗口内容" not in s.caption and s.speech.job is None
    assert s.last_decision["source"] == "desktop"


def test_enabled_notice_speaks_only_the_generic_template(panel, monkeypatch):
    host, s, _ = panel
    submitted = []
    monkeypatch.setattr(s.speech, "say", lambda ticket, line: submitted.append((ticket.task, line)))
    s.flags["read_aloud"] = True
    s.enqueue_notice("desktop", "done")
    assert until(lambda: submitted == [("desktop", "桌面任务已完成。")])
    time.sleep(0.22)
    assert len(submitted) == 1


def test_cooldown_stop_dnd_gesture_and_quiet_context(panel, monkeypatch):
    host, s, _ = panel

    def finish(*args, **kwargs):
        s.desk.last = {"status": "done"}
        return s.desk.last

    monkeypatch.setattr(s.desk, "plan", finish)
    s.recent = time.monotonic()
    request(host, "desktop.plan", steps=[])
    assert until(lambda: s.last_decision.get("action") == "delay")
    request(host, "desktop.stop")
    request(host, "settings.set", cooldown=0)
    time.sleep(0.3)
    assert not s.caption
    request(host, "settings.set", dnd=True)
    request(host, "desktop.plan", steps=[])
    request(host, "settings.set", dnd=False, initiative=0.2)
    time.sleep(0.25)
    assert not s.caption
    request(host, "desktop.plan", steps=[])
    assert until(lambda: s.last_decision.get("action") == "gesture")
    assert not s.caption
    request(host, "settings.set", initiative=1)
    s.hear("我正在开会，请用文字回答", "duplex")
    request(host, "desktop.plan", steps=[])
    time.sleep(0.3)
    assert not s.caption and s.draft
    s.quiet_context = False
    request(host, "settings.set", busy=True)
    request(host, "desktop.plan", steps=[])
    request(host, "all.stop")
    request(host, "settings.set", busy=False)
    time.sleep(0.3)
    assert not s.caption
