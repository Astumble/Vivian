"""Sourced from interactive use and local SAPI -> Paraformer transcripts."""

import pytest
from native_app.interaction.flow import decide


@pytest.mark.parametrize(
    ("phrase", "action"),
    [
        ("请暂停一下。", "pause"),
        ("麻烦帮我暂停一下", "pause"),
        ("请你先等一下", "pause"),
        ("暂时停一下", "pause"),
        ("请继续", "resume"),
        ("可以继续了", "resume"),
        ("紧急停止", "cancel"),
        ("请立刻停止", "cancel"),
        ("帮我取消任务", "cancel"),
        ("先让我说完", "listen"),
        ("我还没说完", "listen"),
        ("先不要出声", "silent"),
        ("我正在开会，请保持安静。", "silent"),
        ("暂时不要打扰我", "silent"),
        ("我先去睡觉了，等我明天再看结果。", "silent"),
    ],
)
def test_spoken_control_beats_playback(phrase, action):
    result = decide(phrase, playing=True, task="paused" if action == "resume" else "idle")
    assert result["action"] == action
    assert result["prediction"] == 0


@pytest.mark.parametrize(
    "phrase",
    [
        "不用暂停。",
        "别暂停",
        "不要停止",
        "继续",
        "不必取消任务",
        "为什么要暂停",
        "我刚才说的是暂停这个词。",
        "请解释紧急停止按钮",
        "不用保持安静",
        "明天要开会",
        "睡觉前请讲个故事",
        "我还没睡觉",
        "如何设置不要打扰模式",
        "他说请安静是在说什么？",
        "如果我正在开会，如何更改音量？",
    ],
)
def test_negation_reference_or_question_does_not_act(phrase):
    assert decide(phrase)["action"] in ("brief", "deep")


@pytest.mark.parametrize(
    "phrase",
    [
        "我要睡觉了，你直接把这一整个任务全部跑完，等我起床我再来检查",
        "我正在开会，请用文字回答。",
        "只用文字回复，帮我检查进度",
    ],
)
def test_explicit_quiet_task_can_be_reviewed_as_text(phrase):
    result = decide(phrase, playing=True)
    assert result["action"] == "silent" and result["keep_draft"]
    assert not any(result[k] for k in ("intensity", "prediction", "emotion"))
    assert not decide(phrase, addressed=False).get("keep_draft")
    assert not decide(phrase, prefs={"dnd": True}).get("keep_draft")


def test_priority_and_length():
    assert decide("请保持安静")["action"] == "silent"
    assert not decide("请保持安静").get("keep_draft")
    assert decide("请立即停止", prefs={"dnd": True})["action"] == "cancel"
    assert decide("紧急停止", addressed=False)["action"] == "silent"
    assert decide("我明白了")["action"] == "gesture"
    assert decide("不用解释，告诉我结论")["action"] == "brief"
    assert decide("可以详细解释一下吗？")["action"] == "deep"
    assert decide("我在忙，请简短说明如何编排任务", hits=3)["action"] == "brief"
    assert decide("我还没说完", playing=True, prefs={"interrupt": False})["action"] == "listen"
