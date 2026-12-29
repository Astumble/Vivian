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


def sample(tmp_path):
    m = Memory(tmp_path / "db", "p")
    coords = {"math": (1, 0, 0), "sound": (0, 1, 0), "wave": (1, 1, 0),
              "tone": (0, 1, .2), "rare": (0, 0, 1)}
    for key in coords:
        m.record(key, key, "record", parent="math" if key == "wave" else None)
    return m, m.vectors.rebuild(fixture_encoder(m, coords))


def test_overlapping_membership_tracks_feedback_but_history_does_not(tmp_path):
    m, snap = sample(tmp_path)
    edges = m.history.neighbors("wave")
    original = m.forest.grow(snap, roots=["math", "sound"])
    before = original["members"]["wave"]
    assert before == {"math": .5, "sound": .5}
    event = m.feedback("wave", "sound", "math", source="user")
    after = Memory(m.path, "p").forest.view(snap)["members"]["wave"]
    assert after["sound"] > .5 and sum(after.values()) == pytest.approx(1)
    m.retract(event)
    assert m.forest.view(snap)["members"]["wave"] == before
    assert m.history.neighbors("wave") == edges


def test_local_split_merge_undo_and_global_route(tmp_path):
    m, snap = sample(tmp_path)
    start = m.forest.grow(snap, roots=["math", "sound"])
    assert m.forest.route(snap, "rare") == {"global": True, "ids": sorted(start["members"])}
    split = m.forest.adjust(snap, "overload", "sound", capacity=1)
    assert len(split["roots"]) == 3
    extra, = set(split["roots"]) - set(start["roots"])
    merged = m.forest.adjust(snap, "merge", extra, into="sound")
    assert merged["members"] == start["members"]
    assert Memory(m.path, "p").forest.undo(snap)["members"] == split["members"]
    assert m.forest.undo(snap)["members"] == start["members"]
    with pytest.raises(ValueError):
        m.forest.undo(snap)
    for cause in ("miss", "conflict", "new"):
        result = m.forest.adjust(snap, cause, "rare")
        assert set(result["members"]) == set(start["members"])
        assert m.forest.route(snap, "rare") == {"global": False, "ids": ["rare"]}
        m.forest.undo(snap)
    with pytest.raises(PermissionError):
        Memory(m.path, "else").forest.view(snap)


def test_new_generation_inherits_visible_roots_and_adds_uncovered_topic(tmp_path):
    m, snap = sample(tmp_path)
    old = m.forest.grow(snap, roots=["math", "sound"])
    m.record("novel", "novel", "record")
    coords = {doc.source_id: doc.values for doc in m.vectors.read(snap)}
    latest = m.vectors.rebuild(fixture_encoder(m, coords))
    new = m.forest.grow(latest, previous=snap)
    assert new["roots"] == ["math", "sound", "novel"]
    assert new["members"]["novel"] == {"novel": 1}
    assert m.forest.view(snap) == old
