"""Contrast pairs for both the automated tests and the offline speech pipeline."""

from native_app.interaction.predict import Predictor, EXAMPLES

OFF_TOPIC = (
    "",
    "嗯",
    "天气怎么样",
    "今天要做数学作业",
    "这是2还是3",
    "说说你的工作计划",
    "请解释什么是暂停",
    "我想知道怎么继续",
    "我刚才说的是谢谢这个词",
    "不需要暂停",
    "别暂停",
    "先不用检查",
    "不要继续",
    "我不是让你继续",
    "别说再见",
    "为什么要暂停",
    "如何暂停",
    "谢谢你，先不用回答了",
    "不用保持安静",
    "我正在开会",
    "重写一下这个函数",
    "不暂停",
    "不继续",
    "不检查",
    "不应该暂停",
    "我要暂停吗",
    "暂停键在哪里",
    "暂停按钮在哪",
)


def check(speech, ticket):
    """Check the network after an independent reload and before touching synthesis."""
    speech.net = Predictor(speech.net.root)
    tests = [(q, a) for a, _, held in EXAMPLES for q in held.split("|")]
    assert speech.net.report["heldout"] == len(tests)
    assert all(speech.net.rank(q, 1)[0]["text"] == a for q, a in tests)
    for query in OFF_TOPIC:
        assert not speech.net.rank(query), query
        speech.forecast(ticket, query, 1)
        assert not len(speech.forecasts) and speech.speculation is None
    return {
        "reloaded": True,
        "out_of_scope": len(OFF_TOPIC),
        "queued": len(speech.forecasts),
        "submitted": speech.speculation is not None,
        "in_scope_first": len(tests),
    }
