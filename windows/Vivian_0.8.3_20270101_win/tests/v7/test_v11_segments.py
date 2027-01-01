import pytest
from contracts.v1 import Evidence
from vivian_agent.application.memory import Memory


def test_tail_evidence_is_exact_unique_and_reproducible(tmp_path):
    db = Memory(tmp_path / "db", "alpha")
    answer = "渲染管线。" * 1200 + "\n\n🪁 音频校准 E8907 使用缓冲。E8907 重试"
    db.record("turn", "导出", answer)
    hits, _ = db.recall("E8907", "new")
    assert [h["id"] for h in hits] == ["turn"]
    assert "E8907" in hits[0]["summary"]
    ref = Evidence.model_validate(hits[0]["evidence"])
    assert ref.message_id == "turn/1"
    assert "E8907" in answer[slice(*ref.span)]
    parts = db.segments.split("turn", 1)
    assert db.segments.merge(parts) == answer
    assert db.segments.split("turn", 1) == parts
    assert db.segments.text(ref) == answer[slice(*ref.span)]
    with pytest.raises(ValueError):
        db.segments.merge(parts[1:])
    assert db.rebuild() == 1
    assert db.search("E8907")[0]["evidence"] == hits[0]["evidence"]


def test_short_topic_shift_and_refinement_on_miss(tmp_path):
    db = Memory(tmp_path / "db", "alpha")
    db.record("s", "上传", "上传失败。上传已重试。")
    assert len(db.segments.split("s", 1)) == 1
    assert len(db.segments.split("s", 1, missed=True)) == 2
    db.record("m", "汇报", "索引更新完毕。\n\n温室自动浇水。")
    parts = db.segments.split("m", 1)
    assert len(parts) == 2
    assert "浇水" in db.segments.text(parts[1])
    with pytest.raises(ValueError):
        db.segments.merge([parts[0], parts[0]])
    db.learn("m", dict(summary="日常", concepts=[], importance=.6, links=[]))
    with pytest.raises(ValueError, match="STALE"):
        db.segments.text(parts[0])


def test_no_outbound_or_foreign_bypass(tmp_path):
    path = tmp_path / "db"
    db = Memory(path, "alpha")
    db.record("s", "日志", "旧记录" * 1800 + " TAILPRIVATE", privacy=3)
    assert db.search("TAILPRIVATE")
    assert not db.recall("TAILPRIVATE", "new")[0]
    other = Memory(path, "beta")
    assert not other.search("TAILPRIVATE")
    with pytest.raises(KeyError):
        other.segments.split("s", 1)


def test_retry_on_missed_short_index_and_locate_unpunctuated_tail(tmp_path):
    m = Memory(tmp_path / "db", "alpha")
    m.record("first", "导入", "alpha." + "早期设计" * 52 + " Q7719")
    assert "Q7719" in m.recall("Q7719", "n")[0][0]["summary"]
    m.record("second", "索引", "报告已保存。报告补充 Z9708")
    m.learn("second", dict(summary="运行结束", concepts=[], links=[], importance=.5))
    found = m.search("Z9708")
    assert found[0]["evidence"]["message_id"] == "second/1"
    assert "Z9708" in found[0]["summary"]


def test_long_unbroken_text_keeps_the_match_when_disclosing(tmp_path):
    m = Memory(tmp_path / "db", "alpha")
    m.record("long", "日志", "导出数据" * 110 + " Z8877")
    hits, _ = m.recall("Z8877", "n")
    assert "Z8877" in hits[0]["summary"]
