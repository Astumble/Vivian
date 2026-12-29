// One parameter writer per model. Cubism applies the author's physics afterwards.
const output = document.querySelector("output");
const canvas = document.querySelector("canvas");
const view = window === top ? "pet" : "panel";
const clamp = (x, lo=0, hi=1) => Math.max(lo, Math.min(hi, x));
const ease = x => x*x*(3-2*x);
const get = async path => {
  const response = await fetch(path);
  if (!response.ok) throw Error("本地舞台不可用 " + response.status);
  return response.json();
};
let frames = 0, lastFrames = 0, lastTime = performance.now(), fps = 0;
let packet = {seq:-1}, model, generation, ranges, sampled = {}, pointer;
function beat(error="") {
  const now = performance.now();
  fps = Math.round(10000*(frames-lastFrames)/Math.max(1, now-lastTime))/10;
  lastTime = now;
  lastFrames = frames;
  const row = {model, generation, view, frames, fps, params:sampled, error, seq:packet.seq,
               size:[canvas.width,canvas.height], source:canvas.hidden?"shared":"core",
               visibility:document.visibilityState, viewport:[innerWidth,innerHeight]};
  fetch("/beat", {method:"POST",body:JSON.stringify(row)}).catch(()=>{});
}
async function listen() {
  for (;;) {
    try {
      const next = await get("event?" + packet.seq);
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
function pose() {
  const now = Date.now()/1000, t = now-packet.started;
  const active = t >= 0 && t < packet.duration;
  const length = packet.motionDuration || packet.duration;
  const p = active && t<length && packet.frames ? between(packet.frames, t, length) : {};
  const blink = ease(clamp(Math.abs(now % 4.13 - .13)/.12));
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
const aliases = {AngleX:"ParamAngleX",AngleY:"ParamAngleY",AngleZ:"ParamAngleZ",
                 PositionX:"ParamBodyAngleX",PositionY:"ParamBodyAngleY"};
async function start() {
  ({model, ranges, generation} = await get("info"));
  const app = new PIXI.Application({view:canvas, resolution:1, autoDensity:true,
    backgroundAlpha:0, antialias:false, powerPreference:"high-performance"});
  app.ticker.maxFPS = 0;
  const avatar = await PIXI.live2d.Live2DModel.from("/avatar.model3.json", {
    autoInteract:false, autoUpdate:false, motionPreload:"NONE"});
  const m = avatar.internalModel, core = m.coreModel;
  m.eyeBlink = m.breath = undefined;
  m.updateFocus = () => {};
  m.updateNaturalMovements = () => {
    const values = pose();
    sampled = {};
    for (const [key,raw] of Object.entries(values)) {
      const id = ranges[key] ? key : aliases[key];
      if (!ranges[id]) continue;
      const [low,high] = ranges[id];
      const value = clamp(raw,low,high);
      core.setParameterValueById(id,value);
      sampled[id] = Math.round(core.getParameterValueById(id)*1000)/1000;
    }
  };
  app.stage.addChild(avatar);
  avatar.anchor.set(.5,0);
  function fit() {
    const w = innerWidth, h = innerHeight;
    app.renderer.resize(Math.max(1,w), Math.max(1,h));
    avatar.scale.set(Math.min(.97*w/m.originalWidth,.97*h/m.originalHeight));
    avatar.position.set(w/2,.015*h);
  }
  fit();
  let slow=0;
  // Change the backing buffer only when sustained load calls for it.
  setInterval(()=>{
    if (canvas.hidden || !fps || document.hidden) return;
    slow = fps < 30 ? slow+1 : 0;
    if (slow >= 3 && app.renderer.resolution===1) {
      app.renderer.resolution=.85;
      fit();
    }
  },1100);
  addEventListener("resize", fit);
  canvas.onpointermove = e => { pointer = {x:2*e.clientX/innerWidth-1,
      y:1-2*e.clientY/innerHeight,until:Date.now()/1000+1.2}; };
  app.ticker.add(()=>avatar.update(Math.min(60,app.ticker.deltaMS)));
  app.renderer.on("postrender",()=>frames++);
  share(app);
  canvas.addEventListener("webglcontextlost",e=>{ e.preventDefault();setTimeout(()=>location.reload(),800); });
  output.value="";
  listen();
  setInterval(()=>beat(),1000);
}
start().catch(error=>{output.value="渲染失败 · "+error.message; console.error(error);beat("render");});

// With both surfaces open the pet keeps rendering when the panel is hidden.
// A lost channel returns the panel to autonomous rendering within one second.
function share(app) {
  const bus = new BroadcastChannel("live-"+model+"-"+generation);
  let last = 0;
  if (view === "pet") {
    bus.onmessage = ({data}) => {
      if (data.track) last=performance.now();
      if (data.pointer) pointer=data.pointer;
    };
    app.renderer.on("postrender",()=>{
      if (!last || performance.now()-last>2200) return;
      createImageBitmap(canvas).then(image => {
        try { bus.postMessage({image, params:sampled}); }
        finally { image.close(); }
      });
    });
    return;
  }
  const mirror = document.createElement("canvas");
  const context = mirror.getContext("bitmaprenderer");
  if (!context) return;
  mirror.style.cssText="width:100vw;height:100vh;object-fit:contain;display:none";
  document.body.prepend(mirror);
  mirror.onpointermove = e => { canvas.onpointermove(e); bus.postMessage({pointer}); };
  bus.onmessage = ({data}) => {
    if (!data.image) return;
    last=performance.now();
    if (!canvas.hidden) {
      app.stop();
      canvas.hidden=true;
      canvas.style.display="none";
      mirror.style.display="block";
    }
    if (mirror.width!==data.image.width) mirror.width=data.image.width;
    if (mirror.height!==data.image.height) mirror.height=data.image.height;
    context.transferFromImageBitmap(data.image);
    sampled=data.params;
    frames++;
  };
  setInterval(()=>{
    if (innerWidth && innerHeight) bus.postMessage({track:true});
    if (canvas.hidden && performance.now()-last>1000) {
      mirror.style.display="none";
      canvas.style.display="block";
      canvas.hidden=false;
      app.start();
    }
  },500);
}
