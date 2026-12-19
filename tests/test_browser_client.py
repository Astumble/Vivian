"""验证真实 ES 模块的路由选择和适配结果。无需模型、浏览器或 npm 包。"""
import subprocess
from pathlib import Path


def test_browser_client_contract():
    folder = Path(__file__).resolve().parents[1] / "src/vivian_agent/ui/app"
    script = """
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {resourceURL} from "./resource-paths.js";
import * as v1 from "./api-v1.js";
import {get, post, patch, del} from "./api.js";
const spec = JSON.parse(readFileSync("../../../../contracts/api/v1/openapi.json"));
for (const [path, ops] of Object.entries(spec.paths)) {
  for (const [method, op] of Object.entries(ops)) {
    if (!op["x-workbench"]) continue;
    const tail = path.replace("{id}", "a-%3Eb") + "?path=a%20b";
    assert.equal(resourceURL(method, "/api" + tail), "/api/v1" + tail);
    assert.equal(typeof v1[op.operationId], "function");
  }
}
for (const path of ["/api/health", "/api/versions", "/api/v1/notes", "/api/notes/a/plugins"])
  assert.equal(resourceURL("GET", path), null);
assert.equal(resourceURL("DELETE", "/api/notes"), null);
const requests = [];
let reply = {ok:true, data:{notes:[]}, request_id:"one"};
globalThis.fetch = async (path, opts) => {
  requests.push([opts.method || "GET", path, opts.body]);
  if (!reply) throw Error("disconnected");
  return {ok:reply.ok, status:reply.ok ? 200 : 409, json:async () => reply};
};
assert.deepEqual(await get("/api/notes"), {ok:true, notes:[]});
assert.deepEqual(await v1.listNotes({windows:"a,b"}), reply);
assert.deepEqual(requests.pop().slice(0,2), ["GET", "/api/v1/notes?windows=a%2Cb"]);
await v1.deleteEdge("a->b");
assert.deepEqual(requests.pop().slice(0,2), ["DELETE", "/api/v1/edges/a-%3Eb"]);
reply = {ok:false, error:{code:"NOTE_CONFLICT",message:"changed",details:{conflict:true}}};
assert.deepEqual(await patch("/api/notes/a", {task:"a"}),
  {ok:false, conflict:true, code:"NOTE_CONFLICT", error:"changed"});
assert.deepEqual(requests.pop(), ["PATCH", "/api/v1/notes/a", JSON.stringify({task:"a"})]);
reply = null;
const count = requests.length;
assert.equal((await post("/api/notes", {})).offline, true);
assert.equal((await del("/api/notes/a")).offline, true);
assert.equal(requests.length, count + 2);
"""
    subprocess.run(["node", "--input-type=module", "-e", script], cwd=folder, check=True, timeout=15)
