from native_app.interaction.multimodal import addressed, initiative


def test_target_and_missing_signal():
    face = dict(reliable=True, front=True, speaking=True)
    for j in range(20):
        assert addressed(f"薇薇安，请解释第{j}页", None, False)[0] == "submit"
        assert addressed(f"帮我检查第{j}节", face, True)[0] == "submit"
    for j in range(10):
        for text, signal in [
            (f"小王，请处理第{j}页", face),
            (f"你说第{j}章", None),
            (f"我自己看看第{j}项", face),
            (f"妈妈第{j}段", face),
            (f"薇薇安解释第{j}点", dict(multiple=True)),
            (f"薇薇安第{j}行然后", face),
        ]:
            assert addressed(text, signal, False)[0] != "submit"
    assert addressed("薇薇安，暂停按钮在哪", None, False)[0] == "submit"
    assert addressed("薇薇安，先停一下", None, False)[0] == "pause"
    assert addressed("继续", None, False)[0] != "resume"


def test_initiative_suppression():
    for j in range(20):
        assert initiative("back", True, j % 2 == 0, False, 91, 90) in {"remote", "local"}
        assert initiative("back", True, True, True, 91, 90) == "gesture"
        assert initiative("back", True, True, False, 89, 90) == "gesture"
    assert initiative("nod", True, True, False, 100, 90) == "gesture"


def test_auto_commit_checks_destination_and_consumes_once(tmp_path, monkeypatch):
    import time
    import numpy as np
    from native_app.interaction import capture
    from native_app.interaction.audio import read_wav, resample
    from qa.gsv_training.fixtures import load_clips
    from test_host import request, host_at, _ModelServer, _Completion, configure

    rate, pcm = read_wav(load_clips()[0]["path"])
    audio = resample(pcm, rate, 16000)

    def simulated(index, stop, enabled, trace):
        trace("Start")
        for pos in range(0, len(audio) - 320, 320):
            yield audio[pos : pos + 320]
        while not stop.wait(0.005):
            yield np.zeros(320, np.float32)

    monkeypatch.setattr(capture, "packets", simulated)
    with _ModelServer([_Completion("本地确认")]) as model:
        configure(monkeypatch, tmp_path, model)
        host = host_at(tmp_path)
        try:
            wb = host.service.workbench
            note = wb.create_note({"title": "本地检验"})["note"]["meta"]["id"]
            assert request(host, "runtime.start")["ok"]
            s = host.interaction.live
            monkeypatch.setattr(s.models, "prepare_asr", lambda *a, **kw: None)
            monkeypatch.setattr(s.models, "transcribe", lambda *a, **kw: "薇薇安，请检查这一页")
            start = request(
                host,
                "capture.begin",
                epoch=request(host, "session.capabilities")["epoch"],
                mode="live",
                note=note,
                confirm=True,
                automatic=True,
                speaker=False,
            )
            assert start["ok"], start
            token = start["token"]
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline and not request(host, "session.capabilities")["ready"]:
                time.sleep(0.02)
            entry = request(host, "capture.take", token=token)["result"]
            assert entry and entry["kind"] == "send", request(host, "session.capabilities")
            assert not request(host, "live.commit", token=token, id=entry["id"], note="elsewhere")["ok"]
            assert not model.captured()
            args = dict(token=token, id=entry["id"], note=note)
            sent = request(host, "live.commit", **args)
            assert sent["ok"], sent
            assert not request(host, "live.commit", **args)["ok"]
            turn = sent["turn"]
            runtime = wb.turns.active(turn)
            for event in runtime.stream(turn):
                if event["type"] == "ApprovalRequested":
                    runtime.approve(turn, event["data"]["tool_call_id"], "deny")
            assert wb.turns.snapshot(turn)["status"] == "completed"
            assert len(model.captured()) == 1
            assert request(host, "capture.cancel", token=token)["ok"]
            assert not request(host, "live.commit", **args)["ok"]
        finally:
            host.interaction.close()
            host.companion.close()


def test_greeting_isolated_description_and_revocation(tmp_path, monkeypatch):
    import time
    from test_host import request, host_at, _ModelServer, _Completion, configure
    from vivian_agent.extensions.agents import review

    with _ModelServer([_Completion("回来啦。")]) as model:
        configure(monkeypatch, tmp_path, model)
        monkeypatch.setattr(review, "_settings_file", None)
        host = host_at(tmp_path)
        try:
            assert request(host, "runtime.start")["ok"]
            session = host.interaction.live
            controls = session.controls
            cam = controls.camera
            proc = object()
            cam.note = host.service.workbench.create_note({"title": "不得上传的标题"})["note"]["meta"][
                "id"
            ]
            cam.proc, cam.greet, cam.remote = proc, True, True
            session.draft = "不应外发的测试草稿"
            try:
                for j in range(20):
                    session.recent = 0
                    session.flags["busy"] = j % 4 == 0
                    session.prefs["dnd"] = j % 4 == 1
                    session.quiet_context = j % 4 == 2
                    if j % 4 == 3:
                        session.recent = time.monotonic()
                    controls.observe(cam, proc, "back")
                    assert controls.greeting == 0
                session.recent = 0
                session.flags["busy"] = session.quiet_context = session.prefs["dnd"] = False
                controls.observe(cam, proc, "back")
                deadline = time.monotonic() + 4
                while not controls.message and time.monotonic() < deadline:
                    time.sleep(0.02)
                assert controls.message == "回来啦。", model.captured()
                assert model.captured()[0]["messages"] == [
                    dict(role="user", content="观察到有人离开后返回。")
                ]
                stamp = controls.greeting
                controls.observe(cam, proc, "back")
                assert controls.greeting == stamp
                assert request(host, "face.local")["ok"]
                controls.message = ""
                session.recent = 0
                controls.observe(cam, proc, "back")
                deadline = time.monotonic() + 2
                while not controls.message and time.monotonic() < deadline:
                    time.sleep(0.02)
                assert controls.message == "欢迎回来。"
                assert len(model.captured()) == 1 and not session.speech.player.active
                assert not session.desk.pending
            finally:
                cam.proc = None
        finally:
            host.interaction.close()
            host.companion.close()


def test_live_echo_check_uses_recognition_aliases_and_rejects_partial_address():
    from native_app.interaction.listening import Gate

    gate = Gate("live")
    for j in range(10):
        assert not gate.accept(f"微微安，检查第{j}页", f"薇薇安，检查第{j}页")
        assert addressed(f"Vivianlee please answer{j}", None, False)[0] == "review"
        assert addressed(f"小王帮我检查第{j}页", None, True)[0] == "review"
        assert addressed(f"我自己想想第{j}条", None, False)[0] == "review"
        assert addressed(f"薇薇安我想问第{j}题然后", None, True)[0] == "review"
        assert addressed(f"薇薇安第{j}项", {"multiple": True}, True)[0] == "review"
