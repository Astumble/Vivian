from test_host import host_at, request


def test_interruption_can_resolve_to_pause_or_resume(tmp_path, monkeypatch):
    monkeypatch.setenv("VIVIAN_HOME", str(tmp_path / "data"))
    host = host_at(tmp_path)
    try:
        request(host, "runtime.start")
        s = host.interaction.live
        t = s.new("a")
        s.speech.player.active = t
        s.speech.player.motion = t.turn
        s.barge()
        assert t.paused.is_set() and not t.stop.is_set()
        s.hear("暂停", "duplex")
        assert t.paused.is_set() and not t.stop.is_set()
        s.hear("继续", "duplex")
        assert not t.paused.is_set()
        s.barge()
        s.hear("我再补充一点", "duplex")
        assert t.stop.is_set()
        assert s.draft == "我再补充一点"
        s.speech.player.active = None
        t = s.new("b")
        s.hear("紧急停止", "duplex")
        assert t.stop.is_set() and s.draft == ""
    finally:
        host.interaction.close()
        host.companion.close()


def test_empty_barge_recovers_but_explicit_quiet_cannot_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("VIVIAN_HOME", str(tmp_path / "data"))
    host = host_at(tmp_path)
    try:
        request(host, "runtime.start")
        s = host.interaction.live
        t = s.new("one")
        s.speech.player.active = t
        s.speech.player.motion = t.turn
        s.barge()
        s.listener.on_empty()
        assert s.timeline.valid(t) and not t.paused.is_set()
        s.barge()
        s.hear("请安静", "duplex")
        assert t.stop.is_set() and not s.draft
    finally:
        host.interaction.close()
        host.companion.close()


def test_silent_task_keeps_a_local_draft_and_preserves_work(tmp_path, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("VIVIAN_HOME", str(tmp_path / "data"))
    host = host_at(tmp_path)
    try:
        request(host, "runtime.start")
        s = host.interaction.live
        t = s.agent_ticket = s.new("running")
        s.current_job = SimpleNamespace(done=False, dialogue={"action": "deep"})
        s.flags["auto_send"] = True
        assert s.decide("我正在开会，请用文字回答").get("keep_draft")
        s.hear("我正在开会，请用文字回答", "wake")
        assert s.draft == "我正在开会，请用文字回答"
        assert s.timeline.valid(t) and s.current_job.dialogue["action"] == "silent"
        assert not s.speech.player.active
        assert s.decide("我还没说完")["action"] == "listen"
        s.hear("我还没说完", "duplex")
        assert t.paused.is_set() and not t.stop.is_set()
        s.flags["auto_send"] = False
        s.hear("继续", "duplex")
        s.hear("不用暂停", "duplex")
        assert not t.paused.is_set() and not t.stop.is_set()
    finally:
        host.interaction.close()
        host.companion.close()


def test_agent_cannot_reactivate_old_foreground(tmp_path, monkeypatch):
    monkeypatch.setenv("VIVIAN_HOME", str(tmp_path / "data"))
    host = host_at(tmp_path)
    try:
        request(host, "runtime.start")
        s = host.interaction.live
        old = s.new("one")
        current = s.new("two")
        s.speech.cancel(old)
        assert not current.stop.is_set()
        assert request(host, "settings.set", dnd=True)["ok"]
        assert current.stop.is_set()
        assert not request(host, "settings.set", predict=float("nan"))["ok"]
    finally:
        host.interaction.close()
        host.companion.close()
