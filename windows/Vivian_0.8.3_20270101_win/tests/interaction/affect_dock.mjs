// Launched only from test_affect_inputs.py. JSON over private stdio, never HTTP.
import assert from "node:assert/strict";
import {createInterface} from "node:readline";
import {quickControls} from "../../app/src/vivian_agent/ui/app/interaction-quick.js";
import {emit,state} from "../../app/src/vivian_agent/ui/app/store.js";

class Element extends EventTarget {
  children=[]; attrs=new Map(); textContent=""; value=""; selectedIndex=0; checked=false;
  append(...xs){this.children.push(...xs);}
  add(x){this.append(x);if(this.children.length===1)this.value=x.value;}
  replaceChildren(...xs){this.children=xs;}
  get options(){return this.children;}
  get selectedOptions(){return this.children.filter(x=>x.value===this.value);}
  setAttribute(k,v){this.attrs.set(k,v);}
  getAttribute(k){return this.attrs.get(k);}
  toggleAttribute(k,on){if(on)this.attrs.set(k,"");else this.attrs.delete(k);}
  removeAttribute(k){this.attrs.delete(k);}
  getClientRects(){return [];}
  showModal(){this.open=true;}
  close(){this.open=false;}
  remove(){}
}
const stream=createInterface({input:process.stdin});
const incoming=stream[Symbol.asyncIterator](), ops=[];
const body=new Element(), input=new Element();
globalThis.document={body,createElement:()=>new Element(),createTextNode:x=>x,
  querySelector:()=>null,getElementById:k=>k==="chat-input"?input:null};
globalThis.Option=class {constructor(text,id){this.text=text;this.value=String(id);}};
const prompts=[];
globalThis.window=Object.assign(new EventTarget(),{prompt:(name,s)=>prompts.push(s)});
let dock,poll;
const later=globalThis.setTimeout;
globalThis.setTimeout=(fn,ms)=>fn.name==="refresh"?(poll=fn):later(fn,ms);
let pending=Promise.resolve();
globalThis.fetch=(url,{body})=>{
  assert.equal(url,"/desktop/interaction");
  const request=JSON.parse(body);
  if(request.op==="capture.clear")assert.deepEqual(request,{version:1,op:"capture.clear",args:{}});
  ops.push(request.op);
  pending=pending.then(async()=>{
    process.stdout.write(body+"\n");
    const line=await incoming.next();
    assert.ok(!line.done);
    const reply=JSON.parse(line.value);
    if(!reply.ok)throw Error("native operation rejected "+request.op);
    return Response.json(reply);
  });
  return pending;
};
const wait=async fn=>{
  const deadline=performance.now()+4000;
  while(!fn()){
    assert.ok(performance.now()<deadline,"offscreen callback timeout");
    await new Promise(resolve=>later(resolve,5));
  }
};
state.selectedNoteId="synthetic";
quickControls({before:el=>{dock=el;}});
await wait(()=>poll);
const [tools,meter,drawer]=dock.children;
const [write,live,face,stop]=tools.children;
const hint=()=>drawer.children[0].children[0].textContent;
const modal=()=>body.children.find(x=>x.open);
drawer.open=true;
await drawer.ontoggle();
assert.deepEqual(ops.slice(1),["runtime.start","capture.devices"]);
await write.onclick();
await poll();
assert.equal(write.getAttribute("aria-pressed"),"true");
assert.equal(meter.hidden,false);
await stop.onclick();
assert.equal(meter.hidden,true);
const dialog=live.onclick();
await wait(modal);
await modal().children.at(-1).onclick();
await dialog;
assert.equal(live.getAttribute("aria-pressed"),"true");
const onScene=async()=>{
  await Promise.resolve();
  await pending;
};
let from=ops.length;
emit("view-changed","notes");
emit("note-selected","synthetic");
await onScene();
assert.deepEqual(ops.slice(from),[]);
state.view="flow";
emit("view-changed","flow");
await onScene();
assert.deepEqual(ops.slice(from),["capture.clear"]);
await poll();
assert.equal(live.getAttribute("aria-pressed"),"true");
from=ops.length;
state.view="notes";
emit("view-changed","notes");
state.selectedNoteId="next";
emit("note-selected","next");
await onScene();
assert.deepEqual(ops.slice(from).sort(),["capture.cancel","capture.clear"]);
assert.equal(prompts.at(-1),"0");
const choose=face.onclick();
await wait(modal);
await modal().children.at(-1).onclick();
await choose;
await poll();
assert.match(hint(),/未采到/);
from=ops.length;
state.view="flow";
emit("view-changed","flow");
await onScene();
assert.deepEqual(ops.slice(from),["capture.clear"]);
await stop.onclick();
assert.equal(face.getAttribute("aria-pressed"),"false");
assert.equal(ops.at(-1),"all.stop");
stream.close();
process.stdin.unref?.();
