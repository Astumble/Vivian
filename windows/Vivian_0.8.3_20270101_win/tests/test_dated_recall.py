"""Synthetic local calendar samples, including an earlier question."""
from datetime import date, datetime, timedelta, timezone
from vivian_agent.application.memory import Memory


def stamp(days, hour=12, minute=0):
    day = date.today() - timedelta(days=days)
    local = datetime(day.year, day.month, day.day, hour, minute)
    return local.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def test_recall_user_turns_by_local_day_without_crossing_project_or_author(tmp_path):
    db = tmp_path / "calendar.db"
    one = Memory(db, "one", shared=["other"])
    two = Memory(db, "other")
    with_times = {"early": stamp(1, 0, 1), "late": stamp(1, 23, 59),
                  "foreign": stamp(1), "denied": stamp(1), "old": stamp(2)}
    for key, prompt in (("early", "哪一种纸桥最结实？"), ("late", "折成了波纹。"),
                        ("denied", "仅限本地的演示"), ("foreign", "外部条目。"), ("old", "更早的消息。")):
        owner = two if key == "foreign" else one
        owner.record(key, prompt, "这是模型的回答。", note="first")
    with one.connect() as conn:
        conn.executemany("UPDATE sessions SET created=? WHERE id=?", [(v,k) for k,v in with_times.items()])
    one.record("recent", "今天的新消息。", "今天的回答。", note="current")
    for query in ("你知道我昨天给你发送了什么信息吗？", "昨天我说了什么？", "我昨天问过你什么",
                  "你记得昨天我都问了些什么吗？"):
        hits, prev = one.recall(query, "current")
        assert prev == "recent"
        assert [r["id"] for r in hits] == ["late", "early"]
        assert all(r["evidence"]["message_id"] == r["id"] + "/0" for r in hits)
        assert "纸桥" in hits[1]["summary"] and "模型的回答" not in str(hits)
    assert one.recall("我前天发了什么", "current")[0][0]["id"] == "old"
    assert one.recall("我今天做了什么运动？", "current")[0][0]["id"] == "recent"
    assert Memory(db,"none").recall("我昨天发了什么", "x")[0] == []
    assert one.recall("昨天这个会话我发了什么", "current")[0] == []
    assert one.recall("昨天我在这个会话发了什么", "current")[0] == []
    assert one.recall("我问什么是昨天", "current")[0][0]["id"] == "recent"


def test_dated_question_reaches_model_and_does_not_mix_speakers(tmp_path, monkeypatch):
    import json
    from test_workbench import configure, run_turn, WorkbenchService, _ModelServer, _Completion
    with _ModelServer([_Completion("这是合成答复蓝鲸。"), _Completion("合成回忆。")]) as model:
        configure(monkeypatch, tmp_path, model)
        wb = WorkbenchService(tmp_path / "project")
        first, _ = run_turn(wb, "怎样搭一座波纹纸桥？")
        second, _ = run_turn(wb, "我今天问过你什么？")
        assert first["status"] == second["status"] == "completed"
        assert second["memory"]["status"] == "indexed"
        sent = json.dumps(model.captured()[-1]["messages"], ensure_ascii=False)
        assert "波纹纸桥" in sent and "蓝鲸" not in sent
