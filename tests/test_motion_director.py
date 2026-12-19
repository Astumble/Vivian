from contextlib import nullcontext
import json
from types import SimpleNamespace

import pytest

from vivian_agent.application.events import Buffer
from vivian_agent.extensions.agents.expression import Expression, expressive_stream, trajectory
from vivian_agent.extensions.agents.streaming import run
from native_app.director import Director


def test_no_unvalidated_commands():
    for payload in ({"energy": True}, {"mood": 1.2}, {"nod": -1}, {"tilt": float("nan")},
                    {"path": [[1, 0, 0], [1, 0, 5]]}, {"path": "invalid"}):
        with pytest.raises(ValueError):
            Expression(**payload)
    for raw in ("ordinary", "@motion bad\ntext", "@motion {}","@motion " + "a"*500, "@motion {\"cmd\":1}\n"):
        assert "".join(expressive_stream(iter(raw), pytest.fail)) == raw


def test_model_can_invent_an_unlisted_curve_from_stream():
    requests, calls = [], []

    def stream(text):
        requests.append(text)
        yield from '@motion {"mood":0.8,"path":[[-1,0,0],[1,1,-1]]}\n收到'

    def send(action, **kwargs):
        calls.append((action, kwargs))
        return {"ok": True, "ready": True}

    director = Director(Buffer(), SimpleNamespace(send=send))
    director.enabled = True
    wb = SimpleNamespace(turns=SimpleNamespace(motion=director), notes=SimpleNamespace(
        read=lambda _: {"meta":{"id":"n","title":"unit"},"tabs":{}}))
    job = SimpleNamespace(state={"turn_id":"t","text":""}, check=lambda: None,
                          interruptible=lambda _: nullcontext())
    job.emit = lambda kind, text: job.state.update(text=job.state["text"] + text)
    run(wb, lambda: SimpleNamespace(stream=stream, cancel=None), job, {"note_id":"n","prompt":"private"})
    director.accept(dict(type="TurnFinished", turn_id="t", data={"reason":"completed"}))
    director._step()
    assert len(requests) == 1 and "@motion" in requests[0] and job.state["text"] == "收到"
    assert "private" not in json.dumps(calls)
    track = calls[-1][1]["plan"]["actions"][0]
    xs = [frame["values"]["AngleX"] for frame in track["frames"]]
    assert min(xs) < 0 < max(xs) and xs[0] == xs[-1] == 0
    assert director.label == "愉快"
    director.enable(False)
    assert calls[-1][0] == "stop"


def test_cancel_drops_pending_and_extreme_values_are_bounded():
    room = Director(Buffer(), None)
    room.enabled = True
    room.accept(dict(type="TurnStarted", turn_id="t", data={}))
    assert room.pending
    room.accept(dict(type="TurnFinished", turn_id="t", data={"reason":"cancelled"}))
    assert not room.pending
    for sign in (1, -1):
        frames = trajectory(Expression(sign, 1, sign, sign, sign, 1, 1, 1))["actions"][0]["frames"]
        assert all(abs(frame["values"]["AngleX"]) <= 30 for frame in frames)
        assert all(b["time"] - a["time"] >= .08 for a, b in zip(frames, frames[1:]))
