import json
from pathlib import Path
import tempfile

import pytest

from qa.M01.vector_lab.telemetry import TraceReader, normalize


def sample(step):
    return {"tokens": ["猫","爪"],"step": step,"attention": [[[[1,None],[.7,.3]]]],
            "run_id": "a", "next_token_topk": [{"token":"印","probability":.4}]}


def test_follow_partial_write_and_metrics_once():
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/"qa/M01/vector_lab") as d:
        p=Path(d)/"attention_history.jsonl"
        (p.parent/"metrics.jsonl").write_text('{"step":2,"run_id":"a","event":"eval","train_loss":3.5}\n'
                                             '{"step":2,"run_id":"b","event":"eval","train_loss":8.5}\n')
        p.write_text(json.dumps(sample(2))+"\n"+json.dumps(sample(4))[:20])
        reader=TraceReader(p)
        frames=reader.read()
        assert len(frames)==1 and frames[0]["metrics"][0]["train_loss"]==3.5
        assert not reader.read()
        with p.open("a") as target:
            target.write(json.dumps(sample(4))[20:]+"\n")
        assert [f["step"] for f in reader.read()]==[4]
        assert not reader.read()


def test_imported_archives_have_no_invented_hidden_states_or_future_metrics():
    f=normalize(sample(3))
    assert f["step"]==3 and not f["hidden"] and not f["lens"]
    assert f["attention"][0][0][0][1] is None
    assert f["next_token_topk"][0]["token"]=="印"
    for bad in ([], [[[[1.2, None],[.7,.3]]]], [[[[1]]]]):
        with pytest.raises(ValueError):
            normalize(dict(sample(1),attention=bad))


def test_example_is_a_causal_transformer_with_real_step_series():
    file = Path(__file__).resolve().parents[1]/"qa/M01/vector_lab/example.jsonl"
    frames = TraceReader(file).read()
    assert [f["step"] for f in frames] == [0,30,60,90,120]
    for f in frames:
        assert len(f["lens"]) == len(f["attention"]) == 6
        assert len(f["hidden"]) == 7
        assert len(f["lens"][-1]) == len(f["next_token_topk"]) == 5
        for a,b in zip(f["lens"][-1], f["next_token_topk"]):
            assert a["token"] == b["token"]
            assert a["probability"] == pytest.approx(b["probability"], abs=1e-6)
        assert f["metrics"][-1]["step"] == f["step"]
        for layer in f["attention"]:
            assert len(layer) == 4
            for head in layer:
                for i, row in enumerate(head):
                    assert sum(row) == pytest.approx(1, abs=2e-5)
                    assert not any(row[i+1:])
    last = frames[-1]["metrics"][-1]
    assert last["val_loss"] < frames[0]["metrics"][0]["val_loss"]
    assert last["delta"] > 0 and last["grad"] > 0 and len(last["layers"]) == 6


def test_latest_file_keeps_history_and_other_sources_reject_invalid_input():
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/"qa/M01/vector_lab") as d:
        p = Path(d)/"attention_latest.json"
        p.write_text(json.dumps(sample(10)))
        reader = TraceReader(p)
        assert reader.read()[0]["step"] == 10
        p.write_text(json.dumps(sample(11),separators=(",",":")))
        assert reader.read()[0]["step"] == 11 and reader.epoch == 0
        for bad in (42, {"tokens":"hi","attention":[[[[1,0],[0,1]]]]}, dict(sample(1),metrics=["bad"])):
            with pytest.raises(ValueError):
                normalize(bad)


def test_non_transformer_metric_stream_is_independent_and_bounded():
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/"qa/M01/vector_lab") as d:
        p = Path(d)/"metrics.jsonl"
        p.write_text('{"event":"start","run_id":"CNN-A"}\n'
                     '{"model":"CNN","run_id":"CNN-A","step":1,"loss":0.98}\n'
                     '{"model":"CNN","run_id":"CNN-A","step":2,"grad":0.42}\n')
        reader = TraceReader(p)
        f=reader.read()[-1]
        assert not f["attention"] and not f["tokens"] and f["model"] == "CNN"
        assert f["metrics"] == [{"step":1,"train_loss":.98},{"step":2,"grad":.42}]
        with p.open("a") as out:
            out.write('{"run_id":"CNN-B","step":1,"val_loss":0.66}\n')
        assert reader.read()[-1]["metrics"] == [{"step":1,"val_loss":.66}]
