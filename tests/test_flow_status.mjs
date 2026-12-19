import assert from "node:assert/strict";
import { nodeOutcome } from "../src/vivian_agent/ui/app/flow-status.js";

const runs = [{chain:["a","b","c"], status:"error", hops:[
  {note_id:"a",ok:true}, {note_id:"b",ok:false,error:"未配置"}
]}];
assert.equal(nodeOutcome("a", runs).status, "ok");
assert.equal(nodeOutcome("b", runs).reason, "未配置");
assert.equal(nodeOutcome("c", runs).status, "blocked");
assert.equal(nodeOutcome("c", runs, true).status, "running");
assert.equal(nodeOutcome("other", runs).text, "待执行");
runs.unshift({chain:["b","c"], status:"denied", hops:[]});
assert.equal(nodeOutcome("b", runs).status,"denied");
assert.equal(nodeOutcome("c", runs).text,"未执行");
