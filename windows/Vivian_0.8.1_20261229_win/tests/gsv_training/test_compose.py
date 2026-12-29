"""Do not let matching faster phrases change even one word of a confirmed reply."""

from native_app.interaction.quality import split


def test_maximal_complete_phrases_are_reusable():
    head = "好的，我先检查一下。"
    greeting = "你好。"
    body = "这次没有发现未处理的任务。"
    choices = {head, greeting, head + greeting, "我先检查一下。", "不客气。"}
    text = head + greeting + body + "不客气。"
    assert split(text, choices) == [head + greeting, body, "不客气。"]
    assert split(head + greeting, choices) == [head + greeting]
    assert split(text, choices | {text}) == [text]
    assert split(body + greeting + "还有其他需求吗？", choices) == [
        body,
        greeting,
        "还有其他需求吗？",
    ]


def test_compose_never_drops_or_promotes_a_substring():
    options = {"同意。", "先暂停", "3.", "朗读。", "可以。", "五分钟。"}
    for text in (
        "不同意。",
        "不要先暂停",
        "请先暂停一下！",
        "3.14 是近似值。",
        "不用朗读。",
        "不是五分钟。",
    ):
        assert split(text, options) == [text]
    original = "\n  可以。   这次不需要朗读。\n" + ("一二三四五六七八九" * 32) + "。可以。"
    result = split(original, options)
    assert "".join(result) == original
    assert result.count("可以。") == 2
    assert all(0 < len(p) <= 72 for p in result)


def test_full_multi_sentence_cache_executes_in_order_without_generation(tmp_path):
    from .test_inflight import prepare
    from native_app.interaction.library import scope
    import shutil

    speech, models, ticket, sync = prepare(tmp_path)
    order = []
    try:
        key = scope(speech.studio.snapshot(), "自然")
        source = speech.studio.root / "first.wav"
        shutil.copyfile(models.source, source)
        row = speech.library.screen(key, models.line, "自然", source, models.line, models.source)
        speech.library.approve(row["id"], True)
        speech._play = lambda who, path, text: order.append((path, text)) is None
        speech.say(ticket, models.line + "\n" + models.line)
        speech.job.result(timeout=2)
        assert order == [(source, models.line)] * 2
        assert models.calls == 0 and speech.route == "library"
    finally:
        speech.close()
