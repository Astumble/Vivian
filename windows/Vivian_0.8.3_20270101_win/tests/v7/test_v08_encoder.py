"""V08 uses public memory sources and encoder.v1 with synthetic inputs only."""
import math

import pytest

from contracts.v1 import Recall, Scope, decode
from vivian_agent.application import personal
from vivian_agent.application.memory import features
from vivian_agent.application.memory_v7 import Context, sqlite_memory
from vivian_agent.application.memory_v7 import encoder
from vivian_agent.application.memory_v7.ports import Encoder


@pytest.fixture
def ctx(tmp_path):
    scope = Scope(version="1", project_id="demo", readable=("demo", "shared"),
                  writable=("demo",), privacy=2, policy_version="1", purpose="recall")
    return Context(tmp_path / "memory.sqlite", scope, {})


def recall(text, project="demo"):
    return Recall(version="1", kind="recall", project_id=project, query=text)


def test_hash_matches_legacy_memory_input(ctx):
    memory = sqlite_memory(ctx)
    assert memory.record("t1", "首字延迟", "两秒")
    hit, = memory.search("首字延迟")
    question, answer = memory.source(hit["id"])["messages"]
    text = question["text"] + " " + answer["text"]
    port = encoder.hash_encoder(ctx)
    assert isinstance(port, Encoder)
    doc = port.document("t1", hit["version"], text)
    query = port.query(recall(text))
    assert doc.source_id == "t1" and doc.source_version == hit["version"]
    assert doc.role == "document" and query.role == "query"
    assert doc.project_id == query.project_id == "demo"
    assert doc.encoder_id == query.encoder_id == memory.space("t1")["encoder"]
    assert doc.revision == query.revision == "v1"
    assert doc.dimension == query.dimension == 384
    assert doc.values == query.values == pytest.approx(personal.encode(features(text)))
    assert math.hypot(*doc.values) == pytest.approx(1)
    assert decode(doc.model_dump_json()) == doc



def test_mock_reproducible_and_isolated_from_same_size_hash(ctx):
    from contracts.v1 import SpaceSnapshot

    first = encoder.mock_encoder(ctx, dimension=384)
    second = encoder.mock_encoder(ctx, dimension=384)
    query = first.query(recall("等多久开始冒字"))
    doc = second.document("m/1", 4, "等多久开始冒字")
    assert query == second.query(recall("等多久开始冒字"))
    assert query.values == doc.values and query.role != doc.role
    assert query.source_id != doc.source_id and query.source_version == 0
    assert "冒字" not in query.source_id
    other = first.query(recall("播放声音"))
    assert query.source_id != other.source_id and query.values != other.values
    assert query.encoder_id == "mock-shake256" and query.revision == "v1"
    assert math.hypot(*query.values) == pytest.approx(1)
    snapshot = SpaceSnapshot(version="1", kind="snapshot", project_id="demo",
                             snapshot_id="s1", encoder_id=doc.encoder_id,
                             encoder_revision=doc.revision, dimension=384,
                             algorithm_revision="a1", watermark=0, index_generation=1)
    snapshot.check(query)
    with pytest.raises(ValueError, match="INCOMPATIBLE_SPACE"):
        snapshot.check(encoder.hash_encoder(ctx).query(recall("等多久开始冒字")))
    with pytest.raises(PermissionError, match="PROJECT_DENIED"):
        first.query(recall("跨项目", "unknown"))
    assert second.query(recall("授权查询", "shared")).project_id == "shared"



def test_chinese_model_uses_query_instruction_and_plain_documents(ctx):
    class StubModel:
        def get_sentence_embedding_dimension(self):
            return 3

        def encode(self, text):
            return {
                "为这个句子生成表示以用于检索相关文章：等多久开始冒字": [3, 0, 4],
                "首字延迟": [0, -5, 0],
            }[text]

    port = encoder.bge_zh_encoder(ctx, load_model=StubModel, revision="fixture-r2")
    query = port.query(recall("等多久开始冒字"))
    document = port.document("t2/1", 7, "首字延迟")
    assert query.values == pytest.approx((0.6, 0, 0.8))
    assert document.values == (0, -1, 0)
    assert query.dimension == document.dimension == 3
    assert query.revision == document.revision == "fixture-r2"
    assert query.encoder_id == document.encoder_id == "bge-small-zh-v1.5"
    assert port.fallback_reason is None
    assert (document.source_id, document.source_version) == ("t2/1", 7)



@pytest.mark.parametrize("missing, reason", [
    (FileNotFoundError, "MODEL_MISSING"),
    (ImportError, "RUNTIME_MISSING"),
    (None, "MODEL_MISSING"),
])
def test_missing_model_reports_actual_backend(ctx, missing, reason):
    def unavailable():
        if missing:
            raise missing("private-model-path")
        return None

    port = encoder.bge_zh_encoder(ctx, revision="absent", load_model=unavailable)
    baseline = encoder.hash_encoder(ctx)
    assert port.fallback_reason == reason and baseline.fallback_reason is None
    request = recall("离线启动")
    assert port.query(request) == baseline.query(request)
    assert port.document("m", 0, "离线启动") == baseline.document("m", 0, "离线启动")
    assert "private-model-path" not in repr(port)



@pytest.mark.parametrize("malformed", [
    [math.nan, 1], [1, math.inf], [0, 0], [0.5], [1, 2, 3], ["1", 2], [True, 1], [[1, 2]],
])
def test_invalid_model_vector_never_silently_switches_space(ctx, malformed):
    port = encoder.LocalEncoder(ctx.scope, "fixture", "r1", 2,
                                lambda text: malformed, lambda text: malformed)
    with pytest.raises(ValueError, match="^INVALID_VECTOR$"):
        port.document("t/1", 0, "测试输入")


@pytest.mark.parametrize("x", [1.7e308, 5e-324])
def test_extreme_finite_pairs_keep_unit_direction(ctx, x):
    port = encoder.LocalEncoder(ctx.scope, "fixture", "r1", 2,
                                lambda text: (x, -x), lambda text: (x, -x))
    assert port.query(recall("数值范围")).values == pytest.approx((math.sqrt(.5), -math.sqrt(.5)))


def test_no_fake_vectors_for_empty_features_or_blank_documents(ctx):
    with pytest.raises(ValueError, match="^INVALID_VECTOR$"):
        encoder.hash_encoder(ctx).query(recall("？！"))
    with pytest.raises(ValueError, match="^EMPTY_TEXT$"):
        encoder.mock_encoder(ctx).document("m1", 0, "  ")


def test_local_directory_only_and_backend_identity(ctx, tmp_path):
    port = encoder.local_bge(ctx, tmp_path / "missing", revision="offline")
    assert port.fallback_reason == "MODEL_MISSING"
    assert port.query(recall("延迟")).encoder_id == "hash384-v1"
    with pytest.raises(ValueError, match="LOCAL_MODEL_REQUIRED"):
        encoder.local_bge(ctx, "https://example.invalid/model", revision="offline")


def test_invalid_shape_cannot_be_registered(ctx):
    with pytest.raises(ValueError, match="INVALID_DIMENSION"):
        encoder.mock_encoder(ctx, dimension=True)
