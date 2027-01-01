"""Guard the public v1 examples and the speech/Live2D handoff against drift."""

import ast
import inspect
import json
from pathlib import Path
from textwrap import dedent
import time

from jsonschema import Draft202012Validator
import pytest

from native_app.interaction.host import Session, stage_feedback
from native_app.interaction.windows import KEYS
from native_app.live2d import contract
from native_app.live2d.room import Room

DOCS = Path(__file__).resolve().parents[2] / "contracts/interaction_v1"


def schema(name):
    obj = json.loads((DOCS / f"{name}.schema.json").read_text(encoding="utf8"))
    Draft202012Validator.check_schema(obj)
    check = Draft202012Validator(obj)
    for row in obj["examples"]:
        check.validate(row)
    return check, obj


def test_tool_signatures_and_examples_match_the_dispatcher():
    _, obj = schema("agent")
    tree = ast.parse(dedent(inspect.getsource(Session.tool)))
    operations = {
        node.comparators[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Compare)
        and isinstance(node.left, ast.Name)
        and node.left.id == "op"
        and isinstance(node.ops[0], ast.Eq)
        and isinstance(node.comparators[0], ast.Constant)
    }
    assert operations == set(obj["properties"]["op"]["enum"]) == {x["op"] for x in obj["examples"]}
    assert set(KEYS) == set(obj["$defs"]["step"]["properties"]["key"]["enum"])


def test_agent_examples_do_not_grant_local_authority():
    check, obj = schema("agent")
    for name in (
        "desktop.authorize",
        "desktop.confirm",
        "desktop.exclude",
        "output.set",
        "speech.say",
        "train.activate",
        "library.approve",
        "listen.start",
        "cloud.reserve",
    ):
        assert not check.is_valid(dict(op=name, args={}))
    assert not check.is_valid(dict(version=1, op="state.get", args={}))
    assert not check.is_valid(dict(op="speech.predict", args={"query": "甲" * 201}))
    assert not check.is_valid(dict(op="speech.predict", args={"query": "好", "consent": True}))
    assert not check.is_valid(
        dict(op="desktop.observe", args={"window": "d0c1b2a3f4", "ocr": True})
    )
    assert not check.is_valid(dict(op="desktop.stop", args={"confirm": True}))
    steps = next(x["args"]["steps"] for x in obj["examples"] if x["op"] == "desktop.plan")
    switch, typing, key, scroll, click = steps
    for invalid in (
        [],
        [click] * 17,
        [dict(switch, target="11")],
        [dict(click, x=3)],
        [dict(key, key="control")],
        [dict(typing, text="甲\n乙")],
        [dict(scroll, amount=0)],
        [dict(scroll, amount=6)],
        [dict(typing, text="乙" * 161)],
    ):
        assert not check.is_valid(dict(op="desktop.plan", args={"steps": invalid}))


def test_stage_parameters_and_feedback_match_the_room(tmp_path):
    check, obj = schema("stage")
    fields = obj["$defs"]["sync"]["properties"]["args"]
    terms = contract.METHODS["speech.sync"].split()
    assert set(fields["properties"]) == {x.rstrip("?") for x in terms}
    assert set(fields["required"]) == {x for x in terms if not x.endswith("?")}
    assert list(contract.SCENES) == obj["$defs"]["scene"]["enum"]
    room = Room(tmp_path)
    try:
        check.validate(stage_feedback(room.call("state.get")))
        room.call("runtime.start")
        args = dict(obj["examples"][0]["args"], played_at_ms=round(time.time() * 1000))
        check.validate(dict(op="speech.sync", args=args))
        assert room.call("speech.sync", **args)["ok"]
        active = room.call("state.get")
        check.validate(active)
        visible = stage_feedback(active)
        assert visible["mouth_remaining_ms"] > 0
        check.validate(visible)
        assert not check.is_valid(dict(visible, mouth_remaining_ms=-1))
        assert not check.is_valid(dict(visible, expression="undefined"))
    finally:
        room.close()


@pytest.mark.parametrize(
    "update",
    [
        {"duration": 0.199},
        {"duration": 60.1},
        {"envelope": [0]},
        {"envelope": [0] * 1201},
        {"envelope": [0.1, 1.001]},
        {"played_at_ms": True},
        {"extra": 0},
        {"scene": "unknown"},
    ],
)
def test_stage_rejects_invalid_packets(update):
    check, obj = schema("stage")
    assert not check.is_valid(dict(op="speech.sync", args={**obj["examples"][0]["args"], **update}))
