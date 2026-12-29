from native_app.interaction.predict import Predictor, Forecasts


def test_training_and_independent_serving(tmp_path):
    net = Predictor(tmp_path)
    results = net.fit([dict(query="我要歇会", answer="好的，休息一下吧。", positive=True)])
    assert results["changed"] and results["heldout"] >= 8
    assert results["accuracy"] >= 0.55
    revived = Predictor(tmp_path)
    assert revived.rank("我要歇会")[0]["text"] == "好的，休息一下吧。"
    assert revived.rank("你好") == net.rank("你好")
    assert 0 <= results["baseline"] <= 1


def test_speculation_never_substitutes_unconfirmed_words():
    queue = Forecasts(2)
    queue.add("a", "版本 2", 0.6)
    queue.add("a", "版本 2", 0.5)
    queue.add("a", "完成", 0.7)
    queue.add("a", "其他", 0.05)
    assert len(queue) == 2
    assert queue.take("a", "未完成") is None
    assert queue.take("a", "版本 3") is None
    queue.invalidate()
    assert queue.take("a", "完成") is None
