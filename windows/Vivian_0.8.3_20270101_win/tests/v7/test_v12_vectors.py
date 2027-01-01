from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from contracts.v1 import Scope
from vivian_agent.application.memory import Memory
from vivian_agent.application.memory_v7 import Context, encoder


def backend(db, factory=encoder.mock_encoder):
    scope = Scope(version="1", project_id=db.project, readable=(db.project,), writable=(db.project,),
                  purpose="learn", policy_version="test", privacy=2)
    return factory(Context(db.path, scope, {}))


def test_incremental_cache_and_pinned_versions(tmp_path):
    db = Memory(tmp_path / "db", "alpha")
    db.record("a", "调试", "记录")
    db.record("b", "导入", "结果")
    calls = []
    base = backend(db)
    port = replace(base, encode_document=lambda text: calls.append(text) or base.encode_document(text))
    initial = db.vectors.rebuild(port)
    assert len(calls) == 2
    db = Memory(db.path, "alpha")
    assert db.vectors.rebuild(port) == initial and len(calls) == 2
    db.learn("a", dict(summary="调整", concepts=[], links=[], importance=.6))
    latest = db.vectors.rebuild(port)
    assert len(calls) == 3 and latest.index_generation > initial.index_generation
    assert [v.source_version for v in db.vectors.read(initial)] == [0, 0]
    assert [v.source_version for v in db.vectors.read(latest)] == [1, 0]
    with pytest.raises(PermissionError):
        Memory(db.path, "beta").vectors.read(latest)
    with pytest.raises(ValueError):
        db.vectors.read(latest.model_copy(update={"encoder_id": "forged"}))


def test_switch_during_concurrent_write_and_abort(tmp_path):
    db = Memory(tmp_path / "db", "alpha")
    db.record("a", "日志", "记录")
    old = db.vectors.rebuild(backend(db, encoder.hash_encoder))
    mock = backend(db)
    with pytest.raises(ValueError):
        db.vectors.rebuild(replace(mock, encode_document=lambda _: [0.0]))
    assert db.vectors.active() == old
    entered, release = Event(), Event()
    def slow(text):
        entered.set()
        assert release.wait(10)
        return mock.encode_document(text)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(db.vectors.rebuild, replace(mock, encode_document=slow))
        try:
            assert entered.wait(5)
            assert db.vectors.active() == old
            assert Memory(db.path, "alpha").record("b", "追加", "保存")
        finally:
            release.set()
        new = pending.result()
    assert db.vectors.active() == new
    assert {v.source_id for v in db.vectors.read(new)} == {"a", "b"}
    assert all(v.encoder_id == mock.encoder_id for v in db.vectors.read(new))
    assert db.vectors.read(old)[0].encoder_id == "hash384-v1"
    with pytest.raises(ValueError):
        new.check(db.vectors.read(old)[0])
