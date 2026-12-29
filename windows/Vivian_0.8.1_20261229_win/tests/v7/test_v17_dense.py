from dataclasses import replace
import pytest
from contracts.v1 import Scope
from vivian_agent.application.memory import Memory
from vivian_agent.application.memory_v7.encoder import LocalEncoder


def fixture_encoder(m, coords):
    scope = Scope(version="1", project_id=m.project, readable=(m.project,), writable=(m.project,),
                  purpose="learn", policy_version="fixture", privacy=2)

    def embed(text):
        return next((v for k, v in coords.items() if k in text), (0, 0, 1))

    return LocalEncoder(scope, "fixed", "v1", 3, embed, embed)


def test_independent_semantic_route_and_exact_evidence(tmp_path):
    m = Memory(tmp_path / "db", "p")
    m.record("a", "性能", "无关。" * 160 + "首字延迟。首字延迟。")
    m.record("b", "多久开始冒字", "记录")
    m.record("hidden", "首字延迟", "仅限本地")
    Memory(m.path, "other").record("x", "性能", "首字延迟")
    enc = fixture_encoder(m, {"首字延迟": (1, 0, 0), "多久开始冒字": (1, 0, 0)})
    snap = m.vectors.rebuild(enc)
    assert "a" not in {x["id"] for x in m.search("多久开始冒字")}
    result = m.dense.search("多久开始冒字", enc)
    hits = {hit["id"]: hit for hit in result["hits"]}
    assert set(hits) == {"a", "b"} and len(result["hits"]) == 2
    assert set(hits["b"]["routes"]) == {"sparse", "dense"}
    assert hits["a"]["routes"] == {"dense": 1.0}
    assert hits["a"]["snapshot_id"] == snap.snapshot_id
    assert "首字延迟" in m.segments.text(hits["a"]["evidence"])


def test_model_failure_drops_all_dense_results_and_keeps_code(tmp_path):
    m = Memory(tmp_path / "db", "p")
    m.record("a", "故障", "ERR732")
    enc = fixture_encoder(m, {})
    def broken(_):
        raise RuntimeError("private detail")
    assert m.dense.search("ERR732", enc)["fallback"] == "NO_INDEX"
    m.vectors.rebuild(enc)
    result = m.dense.search("ERR732", replace(enc, encode_query=broken))
    assert result["fallback"] == "ENCODER_FAILED"
    hit, = result["hits"]
    assert hit["id"] == "a" and set(hit["routes"]) == {"sparse"}
    assert m.dense.search("ERR732", replace(enc, revision="other"))["fallback"] == "INCOMPATIBLE_SPACE"
    with pytest.raises(PermissionError):
        m.dense.search("ERR732", fixture_encoder(Memory(m.path, "other"), {}))


def test_cached_short_session_and_revision_change(tmp_path):
    m = Memory(tmp_path / "db", "p")
    m.record("a", "性能", "首字延迟")
    enc = fixture_encoder(m, {"首字延迟": (1, 0, 0), "多久开始冒字": (1, 0, 0)})
    m.vectors.rebuild(enc)
    calls = []
    port = replace(enc, encode_document=lambda text: calls.append(text) or enc.encode_document(text))
    hit, = m.dense.search("多久开始冒字", port)["hits"]
    assert not calls and m.segments.text(hit["evidence"]) == "首字延迟"
    m.learn("a", dict(summary="缓存", concepts=[], links=[], importance=.6))
    assert not m.dense.search("多久开始冒字", port)["hits"]
