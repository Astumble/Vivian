from native_app.interaction.flow import Timeline, decide


def test_generation_never_revives():
    timeline = Timeline()
    t = timeline.begin("dialog", "job", "fish")
    timeline.cancel()
    assert t.stop.is_set()
    assert not timeline.valid(t)
    new = timeline.begin("next", "job", "fish")
    assert timeline.valid(new)
    assert not timeline.cancel(t)
    assert timeline.valid(new)


def test_policy_does_not_answer_background_or_dnd():
    assert decide("你好", addressed=False)["action"] == "silent"
    assert decide("你好", prefs={"dnd": True})["action"] == "silent"
    assert decide("等我说完", finished=False)["action"] == "listen"
    assert decide("详细解释为什么", hits=2)["action"] == "deep"
    assert decide("暂停", playing=True)["action"] == "pause"
    assert decide("紧急停止", prefs={"dnd": True})["action"] == "cancel"
    assert decide("", task="done", recent=2)["action"] == "delay"
    assert decide("", task="done", recent=600)["action"] == "proactive"
