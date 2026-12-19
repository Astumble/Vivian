"""Run contract cases against the existing isolated workbench HTTP fixture."""
from uuid import uuid4
from time import monotonic, sleep

import pytest
from test_resource_contract import http as http


@pytest.mark.parametrize("http",["json","sqlite","memory"],indirect=True)
def test_graph_commands(http):
    def command(action, **args):
        return http("orchestrate", body=dict(action=action, **args))

    assert command("load") == dict(saved=None, run=None)
    key = http("createNote",body={"title":"test"})["note"]["meta"]["id"]
    step = dict(agent="stub", next="", match="", contains="", review=True)
    plan = dict(entry=key, steps={key: step}, limit=2)
    assert command("save", plan=plan)["saved"] == plan
    assert command("load")["saved"] == plan
    http("orchestrate",body=dict(action="start",plan=plan),error="SCHEMA_VALIDATION_FAILED")
    http("orchestrate",body=dict(action="save",plan=dict(plan,limit=9)),error="SCHEMA_VALIDATION_FAILED")
    token = command("start",plan=plan,cycle=False,confirm=True,request=uuid4().hex)["run"]["id"]
    deadline = monotonic()+35
    while monotonic()<deadline:
        row = command("status")["run"]
        if row["pending"]:
            break
        sleep(.1)
    assert row["status"]=="waiting"
    command("decide",id=token,token=row["pending"]["token"],allow=True)
    while monotonic()<deadline:
        row = command("status")["run"]
        if not row["active"]:
            break
        sleep(.1)
    assert row["status"]=="completed"
