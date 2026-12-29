"""Compatibility boundary for the v1 memory messages."""
import json

import pytest


def test_memory_wire_workflow():
    from contracts.v1 import decode
    shared = {"version": "1", "project_id": "demo"}
    for data in [
        dict(kind="recall", query="声音同步", note_id="note"),
        dict(kind="turn", turn_id="t", note_id="note", message_ids=["t/0","t/1"],
             occurred_at="2026-12-27T10:00:00+08:00", event_id="e1"),
        dict(kind="feedback", event_id="e2", anchor="t", target="s", sign=1,
             confidence=.75, origin="user", observed_version=1),
        dict(kind="retract", event_id="e3", retracts="e2"),
    ]:
        msg = decode(json.dumps({**shared, **data}))
        assert msg.kind == data["kind"]
        assert decode(msg.model_dump_json()) == msg
    for bad in ({"version":"2"}, {"project_id":""}, {"project_id":None}, {"writable":["other"]}):
        with pytest.raises(ValueError):
            decode(json.dumps({**shared, **data, **bad}))

def test_host_validates_project_and_embedding():
    from contracts.v1 import Scope, decode
    scope = Scope(version="1", project_id="demo", readable=("demo","other"),
                  writable=("demo",), privacy=2, policy_version="p1", purpose="recall")
    raw = dict(version="1", project_id="other", kind="embedding", source_id="m", source_version=2,
               encoder_id="e", revision="a", dimension=2, role="document", values=[0.,1.])
    vector = decode(json.dumps(raw))
    scope.require(vector)
    with pytest.raises(PermissionError):
        scope.require(vector, write=True)
    for bad in ({"dimension":3}, {"values":[0.,float("nan")]}, {"values":[0.,0.]}, {"role":"bogus"}):
        with pytest.raises(ValueError):
            decode(json.dumps({**raw, **bad}))
    with pytest.raises(PermissionError):
        scope.require(decode(json.dumps({**raw,"project_id":"unknown"})))

def test_candidate_is_bound_to_authorized_evidence_and_snapshot():
    from contracts.v1 import decode, Scope
    def message(kind, **attrs):
        return decode(json.dumps(dict(version="1", project_id="demo", kind=kind, **attrs)))
    scope = Scope(version="1", project_id="demo", readable=("demo",), writable=(),
                  privacy=2, policy_version="a", purpose="recall")
    snapshot = message("snapshot", snapshot_id="g1", encoder_id="e", encoder_revision="1",
                       algorithm_revision="v1", dimension=2, watermark=3, index_generation=1)
    evidence = message("evidence", evidence_id="ev", session_id="s", message_id="s/0",
                       span=[0,2], source_version=0, level=1)
    candidate = message("candidate", session_id="s", evidence_ids=["ev"], routes={"word":.4},
                        score=.4, conflict=False, snapshot_id="g1")
    candidate.check(scope, snapshot, [evidence])
    with pytest.raises(ValueError):
        candidate.check(scope, snapshot, [])
    with pytest.raises(PermissionError):
        candidate.check(scope, snapshot, [evidence.model_copy(update={"level":3})])
    with pytest.raises(ValueError):
        candidate.check(scope, snapshot.model_copy(update={"snapshot_id":"g2"}), [evidence])
    with pytest.raises(ValueError):
        snapshot.check(message("embedding",source_id="a",source_version=0,encoder_id="e",
                               revision="different",dimension=2,role="query",values=[0,1]))

def test_experiment_binds_report_and_budget():
    from contracts.v1 import decode
    charge = dict(kind="reservation", version="1", project_id="demo", job_id="j", maximum=8,
                  currency_unit="micro-CNY", period="2026-12", actual=3, state="settled")
    assert decode(json.dumps(charge)).actual == 3
    for invalid in (9, -1, None, True):
        with pytest.raises(ValueError):
            decode(json.dumps({**charge, "actual":invalid}))
    report = dict(kind="evaluation", version="1", project_id="demo", run_id="r", build="build",
                  dataset="cases", profile="quality", metrics={"hit3":10}, violations=[], fallback_id="sparse")
    assert decode(json.dumps(report)).metrics["hit3"] == 10
    with pytest.raises(ValueError):
        decode(json.dumps({**report, "metrics":{"hit3":float("inf")}}))

def test_published_examples_roundtrip_and_schema_is_current():
    from pathlib import Path
    from contracts.v1 import decode, adapter
    from jsonschema import Draft202012Validator
    folder = Path(__file__).resolve().parents[2] / "contracts" / "v1"
    schema = json.loads((folder / "messages.schema.json").read_text(encoding="utf8"))
    assert schema == adapter.json_schema()
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    samples = json.loads((folder / "examples.json").read_text(encoding="utf8"))
    assert {item["kind"] for item in samples} == set(schema["discriminator"]["mapping"])
    for sample in samples:
        validator.validate(sample)
        assert decode(json.dumps(sample)).kind == sample["kind"]
