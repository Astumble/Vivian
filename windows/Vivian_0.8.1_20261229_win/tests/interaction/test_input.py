import numpy as np
from native_app.interaction.listening import Gate, Utterance


def test_wake_word_and_echo_and_stop():
    gate = Gate("wake", "薇薇安")
    assert gate.accept("旁人正在说话") is None
    assert gate.accept("薇薇安，帮我看看") == "帮我看看"
    assert gate.accept("薇薇安，帮我看看", "帮我看看") is None
    assert Gate("duplex").accept("紧急停止", "紧急停止") is None
    assert Gate("duplex").accept("紧急停止", "正在检查") == "紧急停止"
    assert Gate("off").accept("你好") is None


def test_paraformer_default_wake_and_homophone_echo():
    for command in ("请暂停一下", "紧急停止", "请继续", "先不要出声"):
        assert Gate("wake").accept("微微安" + command) == command
        assert Gate("wake", "小助手").accept("微微安" + command) is None
    gate = Gate("wake")
    assert gate.accept("微微安", "薇薇安。") is None
    assert gate.accept("不该打开") is None


def test_custom_wake_replaces_default_and_echo_never_opens_gate():
    gate = Gate("wake", "小助手")
    assert gate.accept("维维安，打开") is None
    assert gate.accept("小助手", "小助手") is None
    assert gate.accept("这是背景声") is None
    assert gate.accept("小助手，继续") == "继续"


def test_adaptive_endpoint_and_playback_suppression():
    speech = np.random.default_rng(42).normal(0, 0.08, 320 * 40).astype(np.float32)
    vad = Utterance(400)
    for i, x in enumerate(speech.reshape(-1, 320)):
        assert vad.feed(x, (speech, (i + 1) * 0.02)) is None
    assert not vad.speaking
    for x in speech.reshape(-1, 320):
        assert vad.feed(x) is None
    assert vad.speaking
    pieces = [vad.feed(np.zeros(320)) for _ in range(30)]
    assert len([x for x in pieces if x is not None]) == 1
