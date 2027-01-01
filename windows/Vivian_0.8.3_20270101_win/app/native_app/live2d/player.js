// One parameter writer per model. Cubism applies the author's physics afterwards.
const output = document.querySelector("output");
const canvas = document.querySelector("canvas");
const view = window === top ? "pet" : "panel";
// An iframe in a hidden application tab can still have a visible document.
// Only the embedding workbench may pause this panel. A pet owns its own clock.
let panelActive=true;
const hidden=()=>document.hidden||!panelActive;
if(view==="panel")addEventListener("message",event=>{
  if(event.source!==parent||!/^http:\/\/127\.0\.0\.1:\d+$/.test(event.origin)||
     event.data?.type!=="vivian-panel-visibility"||typeof event.data.active!=="boolean"||
     panelActive===event.data.active)return;
  panelActive=event.data.active;
  document.dispatchEvent(new Event("vivian-panel-change"));
});
const clamp = (x, lo=0, hi=1) => Math.max(lo, Math.min(hi, x));
const ease = x => x*x*(3-2*x);
const get = async path => {
  const response = await fetch(path);
  if (!response.ok) throw Error("本地舞台不可用 " + response.status);
  return response.json();
};
let quality=4096, density=1, degraded="", atlases=[], limit=0, spikes=0, sourceSize;
let coreFrames=0, receivedFrames=0, transferred=0;
let frames = 0, lastFrames = 0, lastTime = performance.now(), fps = 0;
let packet = {seq:-1}, model, generation, ranges, sampled = {}, pointer;
function beat(error="") {
  const now = performance.now();
  fps = Math.round(10000*(frames-lastFrames)/Math.max(1, now-lastTime))/10;
  lastTime = now;
  lastFrames = frames;
  const row = {model, generation, view, frames, coreFrames,receivedFrames, transferred, fps, params:sampled, error, seq:packet.seq,
               quality,density,degraded,atlases,limit,spikes, size:[canvas.width,canvas.height],sourceSize:canvas.hidden?sourceSize:undefined, source:canvas.hidden?"shared":"core",
               visibility:hidden()?"hidden":"visible", viewport:[innerWidth,innerHeight]};
  fetch("/beat", {method:"POST",body:JSON.stringify(row)}).catch(()=>{});
}
async function listen() {
  for (;;) {
    try {
      if(!panelActive){
        await new Promise(resolve=>document.addEventListener("vivian-panel-change",resolve,{once:true}));
        continue;
      }
      const next = await get("event?" + packet.seq+"-"+(packet.revision||0));
      if (next.model !== model || next.generation !== generation) {
        location.reload();
        return;
      }
      packet = next;
      output.value="";
    } catch {
      output.value = "舞台断开，等待恢复";
      await new Promise(resolve => setTimeout(resolve, 1500));
    }
  }
}
function between(keys, t, length) {
  const i = keys.findIndex(key => key.time >= t);
  const a = i === 0 ? {time:0, values:{}} : keys[i < 0 ? keys.length-1 : i-1];
  const b = i < 0 ? {time:length, values:{}} : keys[i];
  const weight = ease(clamp((t-a.time)/Math.max(.001,b.time-a.time)));
  const values = {};
  for (const key of Object.keys(keys[0].values)) {
    const base = key.endsWith("Open") ? 1 : 0;
    values[key] = (1-weight)*(a.values[key] ?? base) + weight*(b.values[key] ?? base);
  }
  return values;
}
let applied=null, drawn=null, reported=0;
// Count only the first visible, effective postrenders of this receipt, never heartbeat deltas.
// A transferred bitmap confirms delivery but does not perform a native Cubism read here.
let observation=null;
function flushObservation(){
  if(!observation)return;
  const {timer,mark,stats}=observation;
  observation=null;
  clearTimeout(timer);
  acknowledge({...mark,...stats});
}
function observeNative(mark){
  if(observation && (mark.receipt!==observation.mark.receipt || mark.seq!==observation.mark.seq))
    flushObservation();
  if(mark.receipt<=reported)return;
  const x=sampled.AngleX ?? sampled.ParamAngleX;
  if(!Number.isFinite(x)||Math.abs(x)>180){
    flushObservation();
    acknowledge(mark);
    return;
  }
  if(!observation)observation={mark,stats:{frames:0,xmin:x,xmax:x},timer:setTimeout(flushObservation,240)};
  const stats=observation.stats;
  stats.xmin=Math.min(x,stats.xmin);
  stats.xmax=Math.max(x,stats.xmax);
  if(++stats.frames===8)flushObservation();
}
function acknowledge(mark) {
  if (!mark || mark.receipt<=reported || hidden() || !innerWidth || !innerHeight) return;
  const row={...mark,view,model,generation,frame:frames};
  reported=mark.receipt;
  fetch("/rendered",{method:"POST",body:JSON.stringify(row)}).catch(()=>{
    if(reported===mark.receipt)reported=0;
  });
}
function pose() {
  const now = Date.now()/1000, t = now-packet.started;
  const active = t >= 0 && t < packet.duration;
  const length = packet.motionDuration || packet.duration;
  const motion = active && t<length && packet.frames?.length;
  const cue = [packet.cues?.draft,packet.cues?.affect,packet.cues?.face].find(c=>c&&c.until>now);
  const track = motion ? packet : cue?.frames?.length && now>=cue.started ? cue : null;
  const p = track ? between(track.frames,now-track.started,motion?length:track.duration) : {};
  applied = track?.receipt ? {receipt:track.receipt,seq:packet.seq} : null;
  const eyelids = applied && p.ParamEyeLOpen < .99 && p.ParamEyeROpen < .99;
  if(cue && !track && !cue.frames && cue.tag!=="typing"){
    const [x,y,smile,brow] = ({
      smile:[4,3,.7,.2],nod:[0,-7,.35,.1],turn:[7,2,.1,.2],away:[0,-4,0,.15],
      back:[-4,5,.8,.3],front:[0,3,.25,.2]
    })[cue.tag]||[-5,-3,.1,.12];
    Object.assign(p,{AngleX:x,AngleY:y,AngleZ:-x*.6,PositionX:x*.24,
      ParamEyeBallX:x/15,ParamEyeBallY:y/14,EyeSmile:Math.max(0,smile),BrowInnerUp:brow});
    if(!packet.envelope)p.ParamMouthForm=smile;
  }
  const blink = ease(clamp(Math.abs(now % 4.13 - .13)/.12));
  authoredBlink=eyelids && blink>.5;
  const breath = .5 + .48*Math.sin(now*1.48);
  const look = !active && pointer && pointer.until>now ? pointer : {x:0,y:0};
  const mouth = packet.envelope;
  const voiceTime=t-(packet.voiceStart||0), voiceLength=packet.voiceDuration||packet.duration;
  if (mouth && active && voiceTime>=0 && voiceTime<voiceLength) {
    const pos = voiceTime*mouth.length/voiceLength, i = Math.floor(pos);
    p.ParamMouthOpenY = (mouth[i] || 0)*(1-pos+i)+(mouth[i+1] || 0)*(pos-i);
  }
  return {AngleX:look.x*9,AngleY:look.y*6,AngleZ:Math.sin(now*.81)*1.2, PositionX:0,
    PositionY:breath*1.3,ParamBreath:breath,ParamEyeBallX:look.x,ParamEyeBallY:look.y,
    ParamMouthOpenY:0,ParamMouthForm:0,EyeSmile:0,BrowInnerUp:0,...p,
    ParamEyeLOpen:(p.ParamEyeLOpen ?? 1)*blink,ParamEyeROpen:(p.ParamEyeROpen ?? 1)*blink};
}
let authoredBlink=false;
const aliases = {AngleX:"ParamAngleX",AngleY:"ParamAngleY",AngleZ:"ParamAngleZ",
                 PositionX:"ParamBodyAngleX",PositionY:"ParamBodyAngleY"};
// Qt may lose the first WebGL context before the avatar's textures finish loading.
// Observe the canvas before PIXI creates that context. Limit retries per view.
let lost=false;
function recover(event) {
  event?.preventDefault();
  if(lost)return;
  lost=true;
  const key="vivian-retry-"+view;
  let attempt=3;
  try {
    attempt=Number(sessionStorage.getItem(key)||0)+1;
    sessionStorage.setItem(key,String(attempt));
  } catch {}
  output.value=attempt<=2?"渲染中断，正在恢复":"渲染中断，请重新开启舞台";
  if(model)beat("context-lost");
  if(attempt<=2)setTimeout(()=>location.reload(),500*attempt);
}
canvas.addEventListener("webglcontextlost",recover);
async function start() {
  ({model, ranges, generation,quality} = await get("info"));
  // Wait for the transparent Qt surface to be composited before allocating WebGL.
  await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done())));
  const app = new PIXI.Application({view:canvas, resolution:window.devicePixelRatio||1, autoDensity:true,
    autoStart:false, width:Math.max(1,innerWidth), height:Math.max(1,innerHeight),
    backgroundAlpha:0, antialias:false, powerPreference:"high-performance"});
  app.ticker.maxFPS = 0;
  const gl=app.renderer.gl;
  if(gl.isContextLost())return recover();
  limit=gl.getParameter(gl.MAX_TEXTURE_SIZE);
  if(limit<quality)throw Error("显卡贴图上限 "+limit+"，请在设备选项降低画质");
  const avatar = await PIXI.live2d.Live2DModel.from("/avatar.model3.json", {
    autoInteract:false, autoUpdate:false, motionPreload:"NONE"});
  if(lost||gl.isContextLost())return recover();
  const m = avatar.internalModel, core = m.coreModel;
  atlases=(avatar.textures||[]).map(t=>[t.baseTexture.realWidth,t.baseTexture.realHeight]);
  const poseState=new Map();
  let lastPose=performance.now();
  m.eyeBlink = m.breath = undefined;
  m.updateFocus = () => {};
  m.updateNaturalMovements = () => {
    const values = pose(), stamp=performance.now();
    const dt=clamp((stamp-lastPose)/1000,.001,.045);
    lastPose=stamp;
    sampled = {};
    let effective=false;
    for (const [key,raw] of Object.entries(values)) {
      const id = ranges[key] ? key : aliases[key];
      if (!ranges[id]) continue;
      const [low,high] = ranges[id];
      let value = clamp(raw,low,high);
      const prior=poseState.get(id);
      if(prior && packet.smooth!==false && !/Open|Breath/.test(key)){
        const speed=/EyeBall/.test(id)?32:/Brow|Smile/.test(id)?24:17;
        const delta=prior.value-value, f=prior.v+speed*delta, decay=Math.exp(-speed*dt);
        const target=value+(delta+dt*f)*decay;
        const max=(high-low)*.09;
        value=clamp(prior.value+clamp(target-prior.value,-max,max),low,high);
        prior.v=(prior.v-speed*dt*f)*decay;
      }
      if(prior&&/Angle|Position/.test(key)&&Math.abs(prior.value-value)>(high-low)*.1)spikes++;
      poseState.set(id,{value,v:prior?.v||0});
      core.setParameterValueById(id,value);
      sampled[id] = Math.round(core.getParameterValueById(id)*1000)/1000;
      if (authoredBlink && /Eye[LR]Open/.test(id) && sampled[id]<.99) effective=true;
      if (/Angle|PositionX|EyeBall|MouthForm|Smile|Brow/.test(key) &&
          Math.abs(raw)>.005 && Math.abs(sampled[id])>.005) effective=true;
    }
    if(!effective)applied=null;
  };
  app.stage.addChild(avatar);
  avatar.anchor.set(.5,0);
  function fit() {
    if(hidden()||!innerWidth||!innerHeight)return;
    const w = innerWidth, h = innerHeight;
    app.renderer.resolution=density*(window.devicePixelRatio||1);
    app.renderer.resize(Math.max(1,w), Math.max(1,h));
    avatar.scale.set(Math.min(.97*w/m.originalWidth,.97*h/m.originalHeight));
    avatar.position.set(w/2,.015*h);
  }
  fit();
  const nextResolution=resolutionPolicy(quality);
  setInterval(()=>{
    if(hidden())return;
    if(!canvas.hidden&&fps){
      density=nextResolution(fps);
      degraded=density<1?"持续低帧，暂降画布":"";
    }
    if(app.renderer.resolution!==density*(devicePixelRatio||1))fit();
  },1100);
  addEventListener("resize", fit);
  canvas.onpointermove = e => { pointer = {x:2*e.clientX/innerWidth-1,
      y:1-2*e.clientY/innerHeight,until:Date.now()/1000+1.2}; };
  app.ticker.add(()=>avatar.update(Math.min(60,app.ticker.deltaMS)));
  let checked=0;
  function hasPixels() {
    // Check alpha in the actual WebGL back buffer once per action, before compositing.
    const w=gl.drawingBufferWidth, h=gl.drawingBufferHeight;
    const row=new Uint8Array(w*4);
    for(const y of [.5,.25,.75]){
      gl.readPixels(0,Math.floor(y*h),w,1,gl.RGBA,gl.UNSIGNED_BYTE,row);
      for(let i=3;i<row.length;i+=4)if(row[i]>0)return true;
    }
    return false;
  }
  app.renderer.on("postrender",()=>{
    const mark=applied;
    applied=drawn=null;
    if(lost||gl.isContextLost()||canvas.hidden||hidden()||!innerWidth||!innerHeight||
       !gl.drawingBufferWidth||!gl.drawingBufferHeight)return;
    frames++;coreFrames++;
    if(mark && (checked===mark.receipt||hasPixels())){
      checked=mark.receipt;
      drawn=mark;
      observeNative(mark);
    }
    if(coreFrames===12){
      try {sessionStorage.removeItem("vivian-retry-"+view);}catch{}
    }
  });
  share(app);
  const reflectVisibility=()=>{
    if(hidden())app.stop();
    else{
      lastTime=performance.now();lastFrames=frames;fps=0;
      fit();
      if(!canvas.hidden)app.start();
    }
    beat();
  };
  document.addEventListener("visibilitychange",reflectVisibility);
  document.addEventListener("vivian-panel-change",reflectVisibility);
  if(!hidden())app.start();
  output.value="";
  listen();
  setInterval(()=>{if(panelActive)beat()},1000);
}
start().catch(error=>{if(!lost){output.value="渲染失败 · "+error.message; console.error(error);beat("render");}});

// Pick the larger backing buffer. Equal-sized peers prefer the pet as producer.
function canShare(from,to){
  return !from.hidden && !to.hidden && from.view!==to.view && to.w>0 && to.h>0 &&
    from.w>=to.w && from.h>=to.h && (from.w>to.w || from.h>to.h || from.view==="pet");
}

// Keep native pixels if reducing fill rate cannot restore a usable frame rate.
// Once a trial fails, re-arm only after a sustained recovery.
function resolutionPolicy(quality){
  let slow=0, recovered=0, trial=[], reduced=false, locked=false;
  return fps=>{
    if(quality===8192)return 1;
    recovered=fps>=24?recovered+1:0;
    if(recovered>=6){reduced=false;locked=false;slow=0;}
    if(reduced){
      trial.push(fps);
      if(trial.length===9){
        if(trial.reduce((a,b)=>a+b,0)/trial.length<24){
          reduced=false;
          locked=true;
        }
        trial=[];
      }
    }else if(!locked){
      slow=fps<=16?slow+1:0;
      if(slow>=5){reduced=true;trial=[];slow=0;}
    }
    return reduced ? .85 : 1;
  };
}

function surface(view,image){
  return {view,w:image.width,h:image.height};
}

// Only the two authenticated local views load the broker. The worker pairs
// ports, while the image itself goes directly from the producer to the mirror.
function frameLink(view,name,receive){
  let broker=null, port=null, last=-Infinity, inflight=0;
  function reset(){
    port?.close();
    port=null;
    last=-Infinity;
    inflight=0;
  }
  try{
    broker=new SharedWorker("/link.js",name);
    broker.port.onmessage=({ports:[next]})=>{
      if(!next)return;
      reset();
      port=next;
      next.onmessage=event=>{
        const data=event.data;
        if(next!==port){data.image?.close();return;}
        if(data.direct){last=performance.now();return;}
        if(data.ack){inflight=Math.max(0,inflight-1);return;}
        if(data.image){
          try{receive(event);}
          finally{next.postMessage({ack:true});}
        }
      };
      next.postMessage({direct:true});
    };
    broker.port.postMessage(view);
  }catch{reset();}
  return {
    tick(){port?.postMessage({direct:true});},
    offer(packet){
      if(!port||performance.now()-last>=1000)return false;
      // Skip stale frames while the receiver is busy. Never queue a video backlog.
      if(inflight>=3)return true;
      try{
        port.postMessage(packet,[packet.image]);
        inflight++;
        return true;
      }catch{reset();return false;}
    },
    close(){reset();broker?.port.close();}
  };
}

function share(app) {
  const bus=new BroadcastChannel("live-"+model+"-"+generation);
  const mirror=document.createElement("canvas"), context=mirror.getContext("bitmaprenderer");
  if(!context){bus.close();return;}
  mirror.style.cssText="width:100vw;height:100vh;object-fit:contain;display:none";
  document.body.prepend(mirror);
  const dimensions=()=>({view,w:canvas.width,h:canvas.height,hidden:hidden()||!innerWidth||!innerHeight});
  const link=frameLink(view,bus.name,event=>bus.onmessage(event,true));
  let peer=null, last=0, sending=false;
  function resume(){
    if(!canvas.hidden)return;
    mirror.style.display="none";
    canvas.style.display="block";
    canvas.hidden=false;
    if(!hidden())app.start();
  }
  function announce(){
    const here=dimensions();
    bus.postMessage({track:here});
    link.tick();
    if(!peer||performance.now()-last>900||!canShare(peer,here))resume();
  }
  mirror.onpointermove=e=>{canvas.onpointermove(e);bus.postMessage({pointer});};
  bus.onmessage=({data},direct=false)=>{
    if(data.track){
      if(data.track.view!==view)peer={...data.track,seen:performance.now()};
      if(peer&&!canShare(peer,dimensions()))resume();
    }
    if(data.pointer)pointer=data.pointer;
    if(!data.image)return;
    const frame=surface(data.view,data.image);
    if(!canShare(frame,dimensions())){
      data.image.close();
      resume();
      return;
    }
    if(!canvas.hidden){
      app.stop();
      canvas.hidden=true;
      canvas.style.display="none";
      mirror.style.display="block";
    }
    sourceSize=[frame.w,frame.h];
    last=performance.now();
    if(mirror.width!==frame.w)mirror.width=frame.w;
    if(mirror.height!==frame.h)mirror.height=frame.h;
    context.transferFromImageBitmap(data.image);
    sampled=data.params;
    frames++;receivedFrames++;
    flushObservation();
    acknowledge(data.mark);
    if(direct)transferred++;
  };
  app.renderer.on("postrender",()=>{
    if(sending||canvas.hidden||!peer||performance.now()-peer.seen>1100||!canShare(dimensions(),peer))return;
    sending=true;
    const params=sampled, mark=drawn;
    createImageBitmap(canvas).then(image=>{
      try{if(!link.offer({view,image,params,mark}))bus.postMessage({view,image,params,mark});}
      finally{image.close();}
    }).catch(()=>{}).finally(()=>{sending=false;});
  });
  setInterval(()=>{if(panelActive)announce()},350);
  addEventListener("resize",announce);
  document.addEventListener("visibilitychange",announce);
  document.addEventListener("vivian-panel-change",announce);
  addEventListener("pagehide",()=>{link.close();bus.close();},{once:true});
  announce();
}
