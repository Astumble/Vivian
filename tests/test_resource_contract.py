"""真实回环 HTTP，逐个执行工作台契约，只在临时项目使用离线适配器。"""
import json
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

import pytest
from jsonschema import Draft202012Validator
from vivian_agent.bootstrap.resources import resources
from vivian_agent.infrastructure.storage import MemoryRepository, SQLiteRepository
from vivian_agent.infrastructure.migration import convert
from vivian_agent.workbench.api import WorkbenchService
from vivian_agent.presentation import v1
from vivian_agent.service import LocalService
from vivian_agent.ui.shell import _Handler


@pytest.fixture
def http(tmp_path, monkeypatch, request):
    home = tmp_path / "raven-home"
    home.mkdir()
    monkeypatch.setenv("RAVEN_HOME", str(home))
    fake = {"offline": {"models": ["sample"], "apiKey": "fixture-value"}}
    (home / "config.json").write_text(json.dumps({"providers": fake}), "utf8")
    project = tmp_path / "project"
    project.mkdir()
    (project / "sample.md").write_text("hello", "utf8")
    backend = getattr(request, "param", "json")
    if backend == "migrated":
        WorkbenchService(project).turns.shutdown()
        project = convert(project, tmp_path / "migrated")
    repository = {"json": lambda: None, "migrated": lambda: None, "memory": MemoryRepository,
                  "sqlite": lambda: SQLiteRepository(tmp_path, create=True)}[backend]()
    service = LocalService(project, host_url="http://127.0.0.1:9", repository=repository)
    assert set(resources(service).actions) == set(v1.RESOURCES)
    handler = type("Bound", (_Handler,), {"service": service})
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        try:
            yield client(server.server_port)
        finally:
            server.shutdown()
            thread.join()
            service.workbench.turns.shutdown()
    if backend == "migrated":
        reopened = WorkbenchService(project)
        assert isinstance(reopened.records.repository, SQLiteRepository)
        assert reopened.notes.count() >= 2
        reopened.turns.shutdown()
        convert(project, tmp_path / "export", export=True)
    if repository is not None or backend == "migrated":
        root = project / ".fusion-workbench"
        assert not (root / "edges.json").exists()
        assert not list((root / "nodes").glob("*/*.json"))
        assert not list((root / "zones").glob("*.json"))
        assert not list((root / "flows").glob("*.json"))


def client(port):
    opener = build_opener(ProxyHandler({}))
    paths = {op["operationId"]: (method.upper(), path)
             for path, methods in v1.SPEC["paths"].items() for method, op in methods.items()}

    def call(op, key="", body=None, query="", error="", legacy=False):
        method, path = paths[op]
        url = f"http://127.0.0.1:{port}" + ("/api" if legacy else v1.PREFIX)
        url += path.replace("{id}", quote(key, safe="")) + query
        data = json.dumps(body).encode() if body is not None else None
        req = Request(url, data, {"Content-Type": "application/json"}, method=method)
        try:
            response = opener.open(req, timeout=10)
        except HTTPError as exc:
            response = exc
        with response:
            reply = json.load(response)
        assert response.status == (v1.ERRORS[error] if error else 200), (op, reply)
        if legacy:
            assert reply.pop("ok")
            return reply
        name = "Error" if error else op + "Response"
        schema = {"$ref": "#/components/schemas/" + name, "components": v1.SPEC["components"]}
        Draft202012Validator(schema).validate(reply)
        assert reply["request_id"]
        if error:
            assert reply["error"]["code"] == error
            return reply["error"].get("details", {})
        call.seen.add(op)
        return reply["data"]

    call.seen = set()
    return call


def notes_and_edges(http):
    a, b = [http("createNote", body={"title": title, "layout": None})["note"]["meta"]["id"]
            for title in ("甲", "乙")]
    assert http("workspace")["count"] == 2
    assert http("listNotes") == http("listNotes", legacy=True)
    http("listNotes", query="?windows=" + a)
    http("readNote", a, query="?view=editor")
    http("patchNote", a, {"task": "测试"})
    assert http("readNote", a, legacy=True)["note"]["tabs"]["task"] == "测试"
    http("patchNote", a, {"task": "no", "base_text": "wrong"}, error="NOTE_CONFLICT")
    dup = http("duplicateNote", a, {})["note"]["meta"]["id"]
    http("deleteNote", dup)
    http("readNote", dup, error="NOTE_NOT_FOUND")
    edge = {"from": a, "to": b, "mode": "auto"}
    http("createEdge", body=edge)
    http("createEdge", body=edge, error="EDGE_DUPLICATE")
    http("createEdge", body={"from": b, "to": a, "mode": "auto"}, error="FLOW_CYCLE")
    key = http("listEdges")["edges"][0]["id"]
    http("updateEdge", key, {"mode": "manual"})
    http("outgoing", a)
    http("deleteEdge", key)
    return a, b


def flows(http, a, b):
    catalog = http("providers")
    assert "fixture-value" not in str(catalog) and "source" not in catalog
    http("setNoteModel", a, {"provider": "offline", "model": "sample"})
    http("runNote", a, {"runner": "stub"}, error="APPROVAL_REQUIRED")
    payload = dict(runner="stub", prompt="demo", confirm=True, request_id=str(uuid4()))
    run = http("runNote", a, payload)["run"]
    assert http("runNote", a, payload)["run"] == run
    http("readFlow", run["id"])
    http("planFlow", body={"start": a})
    http("runFlow", body={"start": a, "runner": "host"}, error="APPROVAL_REQUIRED")
    http("runFlow", body={"start": a, "runner": "stub"}, error="FLOW_REFUSED")
    http("createEdge", body={"from": a, "to": b, "mode": "auto"})
    http("runFlow", body={"start": a, "runner": "stub"})
    http("listFlows", query="?to=" + a)
    http("deliveries", query="?to=" + a)
    http("stopFlow", body={"stopped": False})
    http("activity")
    http("usage")


def files_and_zones(http, a, b):
    http("files")
    http("readFile", query="?path=sample.md")
    http("createFolder", body={"name": "folder", "parent": ""})
    http("listZones")
    zone = http("createZone", body={"name": "qa", "capability": "readonly"})["zone"]["id"]
    http("assignNote", b, {"zone_id": zone})
    assert http("patchNote", b, {"task": "no"}, error="PERMISSION_DENIED")["denied"]
    http("checkCapability", body={"note_id": b, "action": "read"})
    http("approveCapability", body={"zone_id": zone, "action": "read"})
    http("updateZone", zone, {"name": "demo", "capability": "workspace"})
    http("setMembers", zone, {"members": [b]})
    http("workspaceNode", zone, {"folder": "folder"})
    payload = {"ids": [a], "name": "area", "import_default": False}
    plan = http("previewArea", body=payload)
    http("applyArea", body=dict(payload, confirm=True, token=plan["token"]))


@pytest.mark.parametrize("http", ["json", "memory", "sqlite", "migrated"], indirect=True)
def test_workbench_contract(http):
    a, b = notes_and_edges(http)
    flows(http, a, b)
    files_and_zones(http, a, b)
    point = {"x": 1, "y": 2, "s": 1}
    http("flowLayout")
    http("saveLayout", body={"nodes": {a: point}, "view": point})
    http("sidebars")
    http("saveSidebars", body={"tree": 230})
    http("edgeVisibility")
    http("setEdgeVisibility", body={"visible": False})
    http("graph")
    http("rebuildGraph", body={})
    assert http.seen == set(v1.RESOURCES)


def test_bad_resource_contract(http):
    http("listNotes", query="?windows=a&windows=b", error="INVALID_ARGUMENT")
    http("files", query="?unknown=x", error="INVALID_ARGUMENT")
    http("createNote", body={"title": 1}, error="SCHEMA_VALIDATION_FAILED")
    http("createNote", body={"admin": True}, error="SCHEMA_VALIDATION_FAILED")
    assert http("workspace")["count"] == 0


def test_save_with_large_base_contract(http):
    note = http("createNote", body={})["note"]["meta"]["id"]
    text = "a" * 600_000
    http("patchNote", note, {"task": text})
    http("patchNote", note, {"task": text + "b", "base_text": text})
    assert http("readNote", note)["note"]["tabs"]["task"] == text + "b"
