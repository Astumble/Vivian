import assert from 'node:assert/strict';
import { mkdir, mkdtemp, readdir, writeFile } from 'node:fs/promises';
import { resolve, join } from 'node:path';
import { spawn } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';
import { createServer } from 'node:net';

// node scripts/verify-desktop-interactions.mjs <.../VivianAgent/VivianAgent.exe> [--compat]
// Qt desktop smoke test. Use a local Node runtime with native WebSocket (22+).
if (!process.argv[2]) throw Error("Pass the path to the packaged VivianAgent.exe");
const entry = resolve(process.argv[2]);
// Keep test notes, settings and snapshots in a fresh directory on every run.
const root = resolve(".handoff-tmp/interaction-qa");
await mkdir(root, { recursive:true });
const base = await mkdtemp(join(root,"run-"));
console.log("Isolated workspace and screenshots",base);
const workspace = join(base, '回归工作区 & 样例');
await mkdir(workspace, { recursive: true });
const probe = createServer();
await new Promise(resolvePort => probe.listen(0, '127.0.0.1', resolvePort));
const port = probe.address().port;
await new Promise(close => probe.close(close));
const child = spawn(entry,['--workspace',workspace,'--host-port','9',...(process.argv.includes("--compat")?['--compat']:[])],
 {windowsHide:true,env:{...process.env,QTWEBENGINE_REMOTE_DEBUGGING:'127.0.0.1:'+port,M9_AUTO_CLOSE_MS:process.argv.includes("--compat")?"90000":"48000"}});
child.stderr.on('data',b=>console.log(b.toString().slice(-300)));
child.on("error",console.error);
let exited;
child.on('exit', code => { exited = code; });

async function until(fn, timeout = 20000) {
  const start = Date.now();
  let last;
  if (exited !== undefined) throw Error("Desktop exited: "+exited);
  while (Date.now() - start < timeout) {
    try { const result = await fn(); if (result) return result; }
    catch (error) { last = error; }
    await delay(120);
  }
  throw Error('Timed out ' + String(fn).slice(0, 190) + ' ' + (last || ''));
}

let socket;
try {
  const page = await until(async () => {
    const response = await fetch('http://127.0.0.1:' + port + '/json/list');
    const targets = await response.json();
    return targets.find(target => target.type === 'page' && target.url.includes('shell=1'));
  }, 30000);
  socket = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((open, fail) => { socket.onopen = open; socket.onerror = fail; });
  let sequence = 0;
  const pending = new Map();

  const issues = [];
  socket.onmessage = event => {
    const message = JSON.parse(event.data);
    if (pending.has(message.id)) { pending.get(message.id)(message); pending.delete(message.id); }
    if (message.method === 'Page.javascriptDialogOpening') {

      void call('Page.handleJavaScriptDialog', { accept: true }).catch(() => {});
    }
    if (message.method === 'Runtime.exceptionThrown') issues.push(message.params.exceptionDetails.exception?.description);
  };
  async function call(method, params={}) {
    const id = ++sequence;
    const response = new Promise(resolveAnswer => pending.set(id, resolveAnswer));
    socket.send(JSON.stringify({ id, method, params }));
    const message = await response;
    if (message.error) throw Error(message.error.message);
    return message.result;
  }
  async function js(expression) {
    const result = await call('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (result.exceptionDetails) throw Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
    return result.result.value;
  }
  const query = selector => 'document.querySelector(' + JSON.stringify(selector) + ')';
  async function point(selector) {
    return js('(()=>{const r=' + query(selector) + '.getBoundingClientRect();return {x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)}})()');
  }
  async function click(selector, button = 'left') {
    const pos = await point(selector);
    for (const type of ['mousePressed', 'mouseReleased']) {
      await call('Input.dispatchMouseEvent', { type, ...pos, button, clickCount: 1 });
    }
  }
  const wait=expr=>until(()=>js(expr),18000);
  async function shot(name){
    const result=await call('Page.captureScreenshot',{format:'png'});
    await writeFile(join(base,name+'.png'),Buffer.from(result.data,'base64'));
  }
  await call("Page.enable"); await call("Runtime.enable");
  await call("Emulation.setFocusEmulationEnabled",{enabled:true});
  await wait('window.__VA && document.getElementById("chat-runner").value==="minimal"');
await delay(550);
  const api=(url,data)=>js('fetch('+JSON.stringify(url)+','+(data?JSON.stringify({method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify(data)}):'{}')+').then(r=>r.json())');
  console.log(await js('(()=>{const g=document.createElement("canvas").getContext("webgl"), ext=g?.getExtension("WEBGL_debug_renderer_info");return [innerWidth,innerHeight,devicePixelRatio,ext&&g.getParameter(ext.UNMASKED_RENDERER_WEBGL)]})()'));
  async function measure(sel, type) {
    const result=await js('('+function(sel,type){
      return new Promise(resolve=>{
        const el=document.querySelector(sel),r=el.getBoundingClientRect(), x=r.x+r.width/2,y=r.y+r.height/2;
        const w=el.contentWindow;
        let times=[],guide=false,prev=performance.now(),start=prev;
        const fire=(ev,dx)=>el.dispatchEvent(new PointerEvent('pointer'+ev,{pointerId:1,clientX:x+dx,clientY:y,buttons:ev==='up'?0:1,button:0,pointerType:'mouse',bubbles:true,cancelable:true}));
        if(type!=='scroll')fire('down',0);
        function run(){
          const now=performance.now(),dt=now-start;
          times.push(now-prev);prev=now;
          if(dt<2200){
            if(type==='scroll')w.scrollTo(0,dt*3);
            else fire('move',90*Math.sin(dt/260));
            guide ||= !!el.style.transform && type==='pane';
            requestAnimationFrame(run);return;
          }
          if(type!=='scroll')fire('up',0);
          times.sort((a,b)=>a-b);
          resolve({type,frames:times.length,p50:times[Math.floor(times.length*.5)],p95:times[Math.floor(times.length*.95)],max:times.at(-1),guide,y:w?.scrollY});
        }
        requestAnimationFrame(run);
      });
    }.toString()+')('+JSON.stringify(sel)+','+JSON.stringify(type)+')');
    console.log(result);
    assert.equal(result.guide,false);
  }
  const ids=[];
  for(const title of Array.from({length:11},(_,i)=>'测试'+i)){
    const n=await api('/api/notes',{title});
    assert(n.ok, JSON.stringify(n));
    ids.push(n.note.meta.id);
  }
  for(let i=0;i<2;i++)assert((await api('/api/edges',{from:ids[i],to:ids[i+1],mode:i?'manual':'auto'})).ok);
  if (process.argv.includes("--tasks")) {
    const note = ids[0];
    await js("window.__VA.openNote(" + JSON.stringify(note) + ")");
    await wait('document.querySelector("#editor-id").textContent === '+JSON.stringify(note));
    await js(`document.querySelector('#editor-tabs [data-tab=task]').click();
      const editor = document.querySelector('#md-editor');
      editor.value="隔离保存测试"; editor.dispatchEvent(new Event("input"))`);
    await until(async()=> (await api("/api/notes/"+note)).note.tabs.task.includes("隔离保存测试"));
    await js(`document.querySelector('#editor-tabs [data-tab=chat]').click()`);
    const send = id => js(`(()=>{
      const select=document.querySelector("#chat-runner");
      select.value=${JSON.stringify(id)};
      if (!select.value) throw Error("missing choice");
      select.dispatchEvent(new Event("change"));
      document.querySelector("#chat-input").value="abc";
      document.querySelector("#chat-send").click();
      document.querySelector("#task-consent .primary").click();
    })()`);
    const press = async text => {
      const expr = "[...document.querySelectorAll('#chat-messages button')].find(b=>b.textContent===" + JSON.stringify(text) + ")";
      await wait("Boolean("+expr+")");
      await js(expr+".click()");
      await wait("!document.querySelector('#chat-send').disabled");
    };
    for (const [button, expected] of [["仅允许本次","共 3 个字符"],["拒绝","已拒绝统计"],["取消任务","已取消"]]) {
      await send("fake");
      await press(button);
      await wait("document.querySelector('#chat-messages').textContent.includes("+JSON.stringify(expected)+")");
      console.log("task passed", button);
    }
    await send("minimal_demo-turn");
    await wait("!document.querySelector('#chat-send').disabled");
    assert((await api("/api/notes/"+note)).note.tabs.log.includes("Runtime/minimal_demo-turn"));
    console.log("editor, task controls and offline worker ok");
  }
  if (process.argv.includes("--sections")) {
    console.log("rail tests start");
    await wait("!document.querySelector('#section-add').disabled");
    await click('#section-add');
    await wait("document.querySelector('#section-dialog').open");
    await js("document.querySelector('#section-name').value='海洋'");
    await click('#section-submit');
    await wait("document.querySelector('.custom-section.on')?.childNodes.length===0");
    const key=await js("location.hash");
    assert.equal(await js("document.querySelector('#top').offsetHeight+document.querySelector('#statusbar').offsetHeight"),0);
    await shot('empty-section');
    await call('Page.reload');
    await until(()=>js("document.readyState==='complete' && document.getElementById('section-add')?.disabled===false"));
    await wait("document.querySelector('.custom-section.on')?.ariaLabel==='海洋'");
    assert.equal(await js("location.hash"),key);
    await click('#section-add');
    await js("document.querySelector('#section-name').value='交互'");
    await click('#section-submit');
    await wait("!document.querySelector('#section-error').hidden");
    await click('#section-cancel');
    await click('#section-remove');
    await click('#section-cancel');
    assert.equal(await js("location.hash"),key);
    await click('#section-remove');
    await click('#section-submit');
    await wait("!document.querySelector('.custom-section') && location.hash==='#notes'");
    assert(await js(`(()=>{
      const plus=document.getElementById('section-add').getBoundingClientRect();
      const minus=document.getElementById('section-remove').getBoundingClientRect();
      return plus.x===minus.x && plus.bottom<minus.top && minus.bottom<=innerHeight;
    })()`));
    await click("#section-remove");
    assert(await js(`Array.from(document.querySelector('#section-choice').options)
      .every(row=>!['notes','flow','versions','skills'].includes(row.value))`));
    await js("document.querySelector('#section-choice').value='plan'");
    await click("#section-submit");
    await wait("document.querySelector('[data-view=plan]').hidden");
    await click("#section-add");
    await js(`(()=>{const select=document.querySelector('#section-source');
      select.value='plan'; select.dispatchEvent(new Event("change"));})()`);
    await click("#section-submit");
    await wait("location.hash==='#plan' && !document.querySelector('[data-view=plan]').hidden");
    await click('[data-view=notes]');
    console.log('section creation, restore, validation and deletion passed');
  }
  const flow='button[data-view="flow"]';
  const card=i=>'.flow-node[data-id="'+ids[i]+'"]';
  const rect=s=>js(query(s)+'.getBoundingClientRect().toJSON()');
  const wheel=async()=>{await js(query('#flow-viewport')+'.dispatchEvent(new WheelEvent("wheel",{deltaY:-100,ctrlKey:true,bubbles:true,cancelable:true,clientX:500,clientY:300}))');await delay(160)};
  const drag=async(a,b)=>{
    const mouse=(type,x,y,buttons)=>call('Input.dispatchMouseEvent',{type,button:'left',buttons,x:Math.round(x),y:Math.round(y),clickCount:1});
    await mouse('mousePressed',a.x,a.y,1);
    for(let i=1;i<=8;i++)await mouse('mouseMoved',a.x+(b.x-a.x)*i/8,a.y+(b.y-a.y)*i/8,1);
    await mouse('mouseReleased',b.x,b.y,0);
    await delay(220);
  };
  await click("#btn-refresh"); await delay(500);
  const mouse=(type,p,buttons=0,modifiers=0)=>call("Input.dispatchMouseEvent",{type,button:type==="mouseMoved"&&!buttons?"none":"left",buttons,modifiers,x:Math.round(p.x),y:Math.round(p.y),clickCount:1});
  const move=p=>mouse("mouseMoved",p);
  for (const [name,pane,sign] of [["tree","#tree-pane",1],["right","#relation-pane",-1]]) {
    const d="[data-size-pane="+name+"]";
    const a=await point(d);
    const w=(await rect(pane)).width;
    await mouse("mousePressed",a,1);
    for(const offset of [42,105,-41,84,15,0]){
      await mouse("mouseMoved",{...a,x:a.x+offset},1);
      await delay(85);
      assert.equal((await rect(pane)).width,w+offset*sign);
      assert.equal(await js(query(d)+".style.transform"),"");
    }
    await mouse("mouseReleased",a);
  }
  console.log("live widths ok");
  await measure('[data-size-pane=tree]','pane');
  await measure('[data-size-pane=right]','pane');
  await click(flow);await wait('document.querySelectorAll(".flow-node").length===11');await delay(360);
  await measure(card(0),'node');
  const plus=".flow-port";
  async function handle(i,side){
    if (process.argv.includes("--compat")) {
      await js("new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done(true))))");
    }
    const r=await rect(card(i));
    const x=side==="right"?r.right-3:side==="left"?r.left+3:r.x+r.width/2;
    const y=side==="bottom"?r.bottom-3:side==="top"?r.top+3:r.y+r.height/2;
    await move({x,y});
    await until(async()=>js("!"+query(plus)+".hidden && "+query(plus)+".dataset.side==="+JSON.stringify(side)),3500);
    assert.equal(await js(query(plus)+".hidden"),false,side+" missing");
    assert.equal(await js(query(plus)+".dataset.side"),side);
    const button=await point(plus);
    await move(button);
    assert.equal(await js("document.elementFromPoint("+button.x+","+button.y+").className"),"flow-port");
    return button;
  }
  for(const side of ["left","top","bottom","right"]) await handle(1,side);
  await shot("handle");
  const checkCount=async n=>until(async()=> (await api("/api/edges")).edges.length===n,3500);
  const dst=await rect(card(4));
  await drag(await handle(1,"bottom"),{x:dst.x+dst.width/2,y:dst.top+4});
  await checkCount(3);
  const edge=(await api("/api/edges")).edges.at(-1);
  assert.deepEqual([edge.from,edge.to,edge.fromSide,edge.toSide,edge.mode],[ids[1],ids[4],"bottom","top","auto"]);
  console.log("four sides and drag ok");
  await delay(250);
  const start=await point(card(1));
  const path='#flow-lines path:last-child';
  const d0=await js(query(path)+'.getAttribute("d")');
  await mouse("mousePressed",start,1);
  await mouse("mouseMoved",{x:start.x+30,y:start.y+12},1);
  await delay(100);
  assert.notEqual(await js(query(path)+'.getAttribute("d")'),d0);
  assert(Math.abs((await point(card(1))).x-start.x-30)<=1);
  await mouse("mouseReleased",{x:start.x+30,y:start.y+12});
  const canvas=await rect("#flow-viewport");
  const blank={x:canvas.right-35,y:canvas.top+25};
  async function openMenu(){
    await handle(2,"right");await click(plus);await move(blank);await delay(100);
    assert(await js('document.querySelector("#flow-preview path").getAttribute("d")'));
    for (const type of ["mousePressed","mouseReleased"])await call("Input.dispatchMouseEvent",{type,...blank,button:"right",clickCount:1});
    await wait('!!document.querySelector(".link-menu")');
  }
  await openMenu();await shot("menu");
  await click(".link-menu button:last-child");
  await checkCount(3);
  assert(!await js('document.querySelector("#flow-preview path").getAttribute("d")'));
  await openMenu();await click(".link-menu button");
  await wait('!!document.querySelector("dialog input")');
  await call("Input.insertText",{text:"测试下游"});
  await click("dialog .primary");
  await checkCount(4);await delay(300);
  assert.equal((await api("/api/notes")).notes.length,12);
  assert.equal((await api("/api/edges")).edges.at(-1).from,ids[2]);
  await shot("created");
  console.log("move+edge, cancel, create ok");
  await click("#flow-fit");await delay(300);
  await click("#flow-minus");await delay(200);
  const h=await handle(3,"left");
  await mouse("mousePressed",h,1,2);await mouse("mouseReleased",h,0,2);
  await click(card(5));await checkCount(5);
  assert.equal((await api("/api/edges")).edges.at(-1).mode,"manual");
  await delay(250);
  await handle(3,"left");await click(plus);await click(card(5));await delay(300);
  await checkCount(5);
  await handle(3,"left");await click(plus);
  await call("Input.dispatchKeyEvent",{type:"keyDown",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  assert.equal(await js("document.querySelector('#flow-viewport').dataset.linking||''"),"");
  const empty = canvas;
  await drag({x:empty.x+25,y:empty.y+12},{x:empty.right-40,y:empty.bottom-35});
  assert.equal(await js("document.querySelectorAll('.flow-node.selected').length"),12);
  const size = (await rect(card(0))).width;
  await wheel();
  // Software rendering at high DPI may need more than one frame after the wheel event.
  await until(async()=> (await rect(card(0))).width>size, 4000);
  const posA=await point(card(0)), posB=await point(card(1));
  await drag(posA,{x:posA.x+22,y:posA.y+19});
  await until(async()=>Math.abs((await point(card(1))).x-posB.x-22)<2,4000);
  await click("[data-view=explore]");
  await wait('document.querySelector("#radar-frame").contentDocument?.body?.scrollHeight>3000');await delay(500);
  await measure('#radar-frame','scroll');
  await js('document.querySelector("#radar-frame").contentWindow.scrollTo(0,0)');
  const frame=await point("#radar-frame");
  for(let i=0;i<20;i++) {
    await call("Input.dispatchMouseEvent",{type:"mouseWheel",...frame,deltaX:0,deltaY:i<13?680:-510});
    if(i%4===2)await shot("scroll"+i);
  }
  await delay(250);
  await wait('document.querySelector("#radar-frame").contentWindow.scrollY>500');
  assert.deepEqual(issues,[]);
  console.log("manual, duplicate, escape, group, scroll ok");
} finally {
  socket?.close();
  child.stdin.end();
  // Keep the test process attached until Qt has shut down and released its workspace lock.
  if (exited === undefined) {
    await new Promise((done, fail) => {
      const timeout = setTimeout(() => {
        child.kill();
        fail(new Error("The test desktop did not close before the deadline"));
      }, process.argv.includes("--compat") ? 105000 : 65000);
      child.once("exit", () => { clearTimeout(timeout); done(); });
    });
  }
  assert.equal(exited, 0, "Desktop exit");
  assert.equal((await readdir(workspace)).includes(".desktop.lock"), false, "Workspace lock left behind");
  console.log("desktop exited and workspace lock released");
}
