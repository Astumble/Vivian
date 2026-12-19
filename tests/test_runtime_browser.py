"""在真实 ES 模块上模拟刷新、序号断档、重连、响应遗失。"""
from pathlib import Path
import subprocess


def test_runtime_browser_resume():
    folder = Path(__file__).resolve().parents[1] / "src/vivian_agent/ui/app"
    script = """
import assert from "node:assert/strict";
import {resumeTask, runTask} from "./runtime-chat.js";
let streams = [], paths = [], waits = [], messages = [];
const agent = {id:"fixture", label:"test", cancel:true};
const row = {note_id:"one", turn_id:"tid", agent:"fixture", cursor:"a:3", text:"one",
             pending:{tool_call_id:"id"}, seq:3, status:"waiting"};
globalThis.fetch = async (url, options) => {
  paths.push([url, options.method || "GET"]);
  let data = url.includes("?") ? {turn:structuredClone(row)} : {...row, seq:5, text:"one two", cursor:"b:5"};
  return {ok:true, json:async()=>({ok:true, data})};
};
globalThis.setTimeout = (fn, delay) => { waits.push(delay); queueMicrotask(fn); };
globalThis.EventSource = class {
  constructor(url) { this.url = url; streams.push(this); }
  close() { this.closed = true; }
  send(seq, type, data, turn_id="tid") { this.onmessage({data:JSON.stringify({seq,type,data,turn_id})}); }
};
const tick = () => new Promise(resolve => setImmediate(resolve));
const running = new Set();
const task = resumeTask("one", [agent], running, () => messages.push(running.has("one")));
await resumeTask("one", [agent], running, () => assert.fail());
await tick();
assert.equal(streams.length, 1);
assert(running.has("one") && streams[0].url.includes("a%3A3"));
streams[0].send(4,"TextDelta",{text:"bad"},"different");
streams[0].send(3,"TextDelta",{text:"bad"});
streams[0].send(5,"ToolResult",{});
await tick();
assert.deepEqual(waits,[2000]);
assert(streams[0].closed && streams[1].url.includes("b%3A5"));
streams[1].send(6,"TextDelta",{text:" three"});
streams[1].send(7,"TurnFinished",{reason:"completed"});
const result = await task;
assert.equal(result.text,"one two three");
assert.equal(result.pending,null);
assert(!running.size && streams[1].closed && messages.at(-1) === false);
assert.deepEqual(paths, [["/api/v1/turns?note_id=one","GET"],["/api/v1/turns/tid","GET"]]);
let starts = 0, key;
globalThis.fetch = async (url, options) => {
  if (options.method === "POST") {
    starts++;
    key = JSON.parse(options.body).idempotency_key;
    throw Error("lost response");
  }
  assert(url.endsWith("&idempotency_key=" + key));
  return {ok:true, json:async()=>({ok:true,data:{turn:{...row,status:"completed"}}})};
};
assert.equal((await runTask(agent,"one","test",()=>{})).turn.text,"one");
assert.equal(starts,1);
"""
    subprocess.run(["node", "--input-type=module", "-e", script], cwd=folder, check=True, timeout=15)
