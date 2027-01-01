// Node only. No window, device, HTTP service, user workspace or native plugin.
import assert from "node:assert/strict";
import {quickControls} from "../../app/src/vivian_agent/ui/app/interaction-quick.js";

class Element extends EventTarget {
  children=[]; attrs=new Map(); textContent=""; value=""; selectedIndex=0;
  append(...children){this.children.push(...children);}
  add(child){this.append(child); if(this.children.length===1)this.value=child.value;}
  get options(){return this.children;}
  get selectedOptions(){return this.children.filter(o=>o.value===this.value);}
  replaceChildren(...items){this.children=items;}
  setAttribute(key,value){this.attrs.set(key,value);}
  getAttribute(key){return this.attrs.get(key);}
  removeAttribute(key){this.attrs.delete(key);}
  toggleAttribute(key,value){if(value)this.attrs.set(key,"");else this.attrs.delete(key);}
  getClientRects(){return [];}
}
globalThis.Option=class {constructor(text,id){this.text=text; this.value=String(id);}};
globalThis.window=Object.assign(new EventTarget(),{prompt:()=>{}});
globalThis.document={getElementById:id=>id==="chat-input"?new Element():null,
  createElement:()=>new Element(),createTextNode:text=>text,querySelector:()=>null};
let poll, dock, snapshot={meter:{mode:"off"},camera:{active:false}};
globalThis.setTimeout=fn=>{poll=fn;};
const calls=[];
const response=values=>Response.json({ok:true,...values});
let handle=op=>{assert.equal(op,"session.capabilities");return response(snapshot);};
globalThis.fetch=async(url,opts)=>{
  assert.equal(url,"/desktop/interaction");
  const {op,args}=JSON.parse(opts.body);
  calls.push(op);
  return handle(op,args);
};
const settle=()=>new Promise(done=>setImmediate(done));
quickControls({before:node=>{dock=node;}});
await settle();
const [tools,meter,drawer]=dock.children, [write,live,face,stop]=tools.children;
const [title,options]=drawer.children,[detail,mic]=options.children;
const hint=()=>title.children[0].textContent;
assert.deepEqual(calls,["session.capabilities"]);
snapshot.meter={mode:"dictate",open:true,samples:0,message:"准备录音"};
await poll();
assert.equal(meter.hidden,true);
assert.equal(write.getAttribute("aria-pressed"),"false");
assert.match(hint(),/等待|准备|连接/);
for(const [reason,expected] of [[2,/占用/],[3,/权限|拒绝/],[4,/打开|启动/],[5,/格式/],[6,/首帧/],
                              [7,/中断/],[8,/人声/],[9,/有效|识别/],[10,/识别失败/]]){
  snapshot.meter={mode:"off",open:false,error:"fault",reason,message:"设备反馈 "+reason};
  await poll();
  assert.match(hint(),expected);
  assert.ok(detail.textContent.includes(snapshot.meter.message));
}
snapshot={meter:{mode:"off"},camera:{active:true,receiving:false,message:"面捕准备中"}};
await poll();
assert.match(hint(),/准备/);
assert.equal(face.getAttribute("aria-pressed"),"false");
snapshot.camera={active:false,reason:6,message:"摄像头未返回首帧"};
await poll();
assert.match(hint(),/面捕|摄像头/);
assert.ok(drawer.attrs.has("data-error"));
console.log("Passed offscreen status and fault feedback");

// A failing status endpoint must not block an emergency stop.
calls.length=0;
handle=op=>op==="all.stop"?response({}):response({ok:false,error:"状态不可用"});
await stop.onclick();
assert.equal(calls[0],"all.stop");
assert.equal(meter.hidden,true);
assert.equal(face.getAttribute("aria-pressed"),"false");
assert.match(hint(),/停止/);

// Device removal cannot silently switch the next dictation to another input.
handle=op=>{
  if(op==="capture.devices")return response({devices:[{id:-1,name:"默认"},{id:-2,name:"共享"}]});
  return response({meter:{mode:"off"},camera:{active:false}});
};
drawer.open=true;
mic.value="7";
await drawer.ontoggle();
assert.equal(mic.value,"7");
assert.match(hint(),/重选|重新选择|不可用/);
calls.length=0;
await write.onclick();
assert.ok(!calls.includes("capture.begin"));
console.log("Passed stop priority and removed device handling");

// Shared-mode suggestions must preserve the exact cause and remain opt-in.
const {confirmLive}=await import("../../app/src/vivian_agent/ui/app/interaction-live.js");
document.body=new Element();
Element.prototype.showModal=Element.prototype.close=Element.prototype.remove=()=>{};
const request=new AbortController(), liveOps=[];
const pending=confirmLive({
  call:async op=>{
    liveOps.push(op);
    return {devices:[{id:-1,name:"WinMM"},{id:-2,name:"WASAPI"}]};
  },
  caps:{meter:{error:"Open",device:-1,code:4,reason:2,message:"WinMM Open (4) · 设备被占用"}},
  selected:"-1",note:"local",title:"local",signal:request.signal,
  option:()=>({item:new Element(),check:new Element()})
});
await settle();
const modal=document.body.children.at(-1);
assert.match(modal.children[4].textContent,/占用/);
assert.deepEqual(liveOps,["capture.devices"]);
request.abort();
assert.equal(await pending,null);
console.log("Passed explicit retry with original device message");

// F9 is released before the previous capture.begin response returns.
mic.value="-2";mic.onchange();
drawer.open=false;
calls.length=0;
let resolveBegin, submitted;
const idle={epoch:"local",token:"",meter:{mode:"off"},camera:{active:false}};
const active={...idle,token:"one",meter:{mode:"dictate",open:true,samples:320,device:-2}};
handle=(op,args)=>{
  if(op==="capture.begin"){
    submitted=args;
    return new Promise(done=>{resolveBegin=done;});
  }
  if(op==="capture.end")return response({...active,ended:true,meter:{mode:"dictate",message:"识别中"}});
  return response(idle);
};
const f9=type=>window.dispatchEvent(Object.assign(new Event(type),{key:"F9"}));
f9("keydown");await settle();
assert.equal(submitted.device,-2);
assert.equal(submitted.automatic,false);
assert.equal(submitted.speaker,false);
f9("keyup");resolveBegin(response(active));await settle();
assert.equal(calls.filter(x=>x==="capture.end").length,1);
assert.equal(calls.filter(x=>x==="capture.begin").length,1);
await stop.onclick();
calls.length=0;
// An old poll cannot relight the dock after stop.
let late;
handle=op=>op==="session.capabilities"?new Promise(done=>{late=done;}):response({});
const inflight=poll();
await stop.onclick();
late(response(active));await inflight;
assert.equal(meter.hidden,true);
assert.equal(write.getAttribute("aria-pressed"),"false");
console.log("Passed early F9 release, explicit device and stale poll after stop");
