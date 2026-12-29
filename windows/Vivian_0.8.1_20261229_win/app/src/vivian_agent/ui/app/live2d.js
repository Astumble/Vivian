import {el} from "./api.js";

const scenes = {greet:"打招呼",think:"思考",work:"工作",success:"成功",failure:"失败",comfort:"安慰",idle:"待机",quiet:"安静"};
const labels = {welcome:"问候",ponder:"思考",focus:"专注",cheer:"庆祝",concern:"关切",comfort:"安慰",observe:"观察",still:"静默"};
const modes = {auto:"自动择优",rules:"仅规则",network:"神经网络"};
const names = {fish:"大肥鱼"};
const messages = {"training.start":"已提交训练","training.mode":"已更新策略","training.feedback":"已保存纠正",
  "training.activate":"权重已切换","motion.stop":"已停止动作","model.load":"正在加载角色",
  "model.preview":"正在加载预览","model.register":"预览已入库","model.calibrate":"幅度已保存",
  "character.create":"已创建角色","physics.set":"物理设置已更新，请重新编译","layer.approve":"已保存本次确认"};
const states = {queued:"排队中",running:"运行中",failed:"失败",pending:"待处理",done:"完成",cancelled:"已取消",interrupted:"中断"};
const pct = n => (100*n).toFixed(2)+"%";
const style = `
#view-interaction .stage-tools {width:clamp(298px,36%,414px);padding:20px;gap:12px;box-sizing:border-box}
#view-interaction iframe {background:radial-gradient(ellipse at center,var(--accent-weak),transparent 76%)}
.stage-tools header,.live-tabs,.live-line,.live-row {display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.stage-tools header {justify-content:space-between}
.stage-tools header h2 {font-size:18px}
.live-tabs {padding:4px;background:var(--accent-weak);border-radius:10px;flex-wrap:nowrap}
.live-tabs button {flex:1;border:0;background:none;color:var(--fg);padding:7px;cursor:pointer}
.live-tabs button[aria-pressed=true] {background:var(--panel);color:var(--accent);border-radius:7px;box-shadow:0 1px 3px #0001}
.live-page {display:flex;flex-direction:column;gap:10px;font-size:13px;line-height:1.5}
.live-page[hidden] {display:none}
.live-page :is(input,select,textarea) {border:1px solid var(--line);border-radius:7px;min-width:0;width:100%;box-sizing:border-box;background:var(--panel);color:var(--fg);padding:8px;font:inherit}
.live-page input[type=range] {padding:0;accent-color:var(--accent)}
.live-page .live-line>select,.live-line>input {flex:1}
.live-page button,.stage-tools .btn {font-size:12px;padding:6px 9px}
.live-actions {display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px}
.live-actions button.btn {padding:9px 0;justify-content:center;text-align:center}
.live-help,.live-result {font-size:12px;line-height:1.6;color:var(--muted);overflow-wrap:anywhere}
.live-result {color:var(--accent);min-height:1.6em}
.live-page details {padding:8px 0;border-top:1px solid var(--line)}
.live-page details summary {cursor:pointer;font-weight:550}
.live-page details>*:not(summary){margin-top:8px}
.live-page pre {white-space:pre-wrap;word-break:break-all;max-height:220px;overflow:auto;font:11px/1.6 Consolas,monospace}
.live-page progress,.live-page canvas {width:100%;accent-color:var(--accent)}
.live-page img {width:100%;max-height:210px;object-fit:contain;background:var(--accent-weak);border-radius:8px}
.live-page .live-metric {background:var(--accent-weak);border-radius:9px;padding:12px;line-height:1.8}
.live-page label {font-size:12px;color:var(--muted)}
.stage-tools .stage-emotion {font-size:12px}
@media(max-width:850px){#view-interaction.on{display:grid;grid-template-rows:40% 60%}#view-interaction iframe,#view-interaction .stage-tools{width:100%}}
`;
function field(hint,value=""){
  const n=el("input"); n.placeholder=hint; n.value=value; n.setAttribute("aria-label",hint); return n;
}
function button(text,fn,id){
  const n=el("button","btn",text);
  if(id)n.id=id;
  n.onclick=async()=>{
    n.disabled=true;
    try { await fn(); } finally { n.disabled=false; }
  };
  return n;
}
function select(options,title){
  const n=el("select"); n.setAttribute("aria-label",title);
  for(const [key,text] of Object.entries(options))n.add(new Option(text,key));
  return n;
}
function line(...items){
  const row=el("div","live-line"); row.append(...items); return row;
}
function details(title,...items){
  const n=el("details"); n.append(el("summary",null,title),...items); return n;
}
function help(text){return el("div","live-help",text);}
const show = (node,obj) => {node.textContent=JSON.stringify(obj,null,2);};
function debuggerPanel(act,send,open){
  const methods=select({},"本机操作"), payload=el("textarea"), output=el("pre");
  const schema=help("");
  payload.setAttribute("aria-label","JSON 参数");
  payload.value="{}";
  payload.rows=4;
  methods.id="live-api";
  payload.id="live-args";
  const submit=button("发送本机请求",async()=>{
    let args;
    try {
      args=JSON.parse(payload.value);
      if(!args || typeof args!=="object" || Array.isArray(args))throw Error();
    }catch{output.textContent="请填写一个 JSON 对象";return;}
    const row=await act(methods.value,args);
    show(output,row);
    if(row.ok && methods.value==="runtime.start")open();
  },"live-submit");
  const panel=details("本机接口调试",help("操作会直接作用于当前项目。只填写参数对象，问号表示可选字段。"),
    methods,schema,payload,submit,output);
  panel.ontoggle=async()=>{
    if(!panel.open || methods.length)return;
    const data=await send("api.help");
    if(!data.ok){output.textContent=data.error;return;}
    for(const name of Object.keys(data.methods))methods.add(new Option(name,name));
    methods.onchange=()=>{schema.textContent=data.methods[methods.value]||"无需参数";};
    methods.value="state.get";
    methods.onchange();
  };
  return panel;
}

export function consolePanel(root,command,open){
  const tabs=el("div","live-tabs"), result=el("div","live-result");
  result.setAttribute("role","status");
  const pages=["动作","制模","训练"].map(()=>el("section","live-page"));
  const send=(op,args={})=>command("v1",{op,args});
  let loading="",activeTask="";
  send.progress=row=>{
    if(row.task!==activeTask || !row.status)return;
    result.textContent=row.error || ((row.op==="training.start"?"训练":"作业")+" · "+
      (states[row.status]||row.status)+" "+(row.progress||0)+"%");
  };
  async function act(op,args={}){
    const row=await send(op,args);
    activeTask=row.task||"";
    loading=row.ok && ["model.load","model.preview"].includes(op)?args.character:"";
    result.textContent=row.ok ? (row.suppressed?"动作已抑制 · "+(row.reason||"近期重复"):
      row.error||messages[op]||row.decision?.reason||(row.task?"已提交作业":"操作完成")) : row.error||"操作失败";
    return row;
  }
  const motion=motionPage(pages[0],act,send);
  pages[0].append(debuggerPanel(act,send,open));
  const studio=studioPage(pages[1],act,send);
  const train=trainPage(pages[2],act,send);
  function focus(i){
    loading=activeTask="";
    result.textContent="";
    pages.forEach((page,j)=>{page.hidden=j!==i;tabs.children[j].setAttribute("aria-pressed",String(j===i));});
    if(i===1)studio.refresh();
    if(i===2)train.refresh();
  }
  ["动作","制模","训练"].forEach((title,i)=>tabs.append(button(title,()=>focus(i),"live-tab-"+i)));
  root.append(el("style",null,style),tabs,result,...pages);
  focus(0);
  return row=>{
    if(loading && row.model===loading && row.clients?.panel?.frames>0){
      result.textContent=(names[loading]||loading+" 预览")+"已加载";
      loading="";
    }
    motion.paint(row);
    train.paint(row);
  };
}
function motionPage(page,act,send){
  const text=field("场景补充，例如「做完了，但很难过」");
  text.maxLength=512;
  const buttons=el("div","live-actions"), debug=el("pre"), live=el("div","live-metric");
  const gain=field("动作幅度","1");
  Object.assign(gain,{type:"range",min:".15",max:"1",step:".05"});
  const amount=el("label",null,"动作幅度 · 100%");
  gain.oninput=()=>amount.textContent="动作幅度 · "+Math.round(gain.value*100)+"%";
  gain.onchange=()=>act("model.calibrate",{gain:+gain.value});
  for(const [scene,label] of Object.entries(scenes))
    buttons.append(button(label,()=>act("motion.perform",{scene,text:text.value}),"live-"+scene));
  const info=el("pre");
  page.append(text,buttons,line(button("停止动作",()=>act("motion.stop"),"live-stop"),
    button("口型示例",()=>act("speech.sync",{duration:3,envelope:[0,.8,.2,.6,0,.8,.45,.6,.1,0]})),
    button("大肥鱼",()=>act("model.load",{character:"fish"}),"live-fish")),
    live,amount,gain,details("输入、推理与实时参数",debug),
    details("角色能力",button("读取本机档案",async()=>show(info,await act("model.inspect"))),info));
  let model="";
  return {paint(row){
    if(row.model!==model){
      model=row.model;
      send("model.calibrate").then(data=>{if(data.ok){gain.value=data.gain;gain.oninput();}});
    }
    const d=row.decision||{}, clients=Object.values(row.clients||{});
    live.textContent=(!row.active && d.action?"上次动作 · ":"")+(labels[d.action]||"待机")+" · "+(d.reason||"等待意图")+" ／ "+
      (clients.map(c=>(c.view==="panel"?"交互 ":"桌宠 ")+c.fps+" FPS").join(" · ")||"加载中");
    show(debug,{...d,affect:row.affect,parameters:clients[0]?.params});
  }};
}
function jobBox(act,send,done){
  const status=help(""),bar=el("progress"),box=el("div"), list=select({},"作业记录");
  bar.max=100;
  let task="",timer;
  async function watch(row){
    clearTimeout(timer);
    if(!row.ok){ status.textContent=row.error; return; }
    send.progress(row);
    task=row.task;
    bar.value=row.progress||0;
    status.textContent=task+" · "+(states[row.status]||row.status)+" "+bar.value+"% "+(row.checkpoint||"")+" "+(row.error||"");
    if(["running","queued"].includes(row.status)){
      timer=setTimeout(async()=>{if(box.isConnected)watch(await send("task.status",{task}));},700);
    }else if(row.status==="done")await done();
  }
  async function recent(){
    const r=await send("task.list");
    list.replaceChildren();
    for(const t of r.tasks||[])list.add(new Option(t.op+" · "+t.status+" · "+t.task.slice(-4),t.task));
    if(list.value)await watch(await send("task.status",{task:list.value}));
  }
  list.onchange=async()=>watch(await send("task.status",{task:list.value}));
  box.append(bar,status,line(button("历史",recent),list),line(
    button("取消作业",async()=>{if(task)watch(await act("task.cancel",{task}));}),
    button("恢复作业",async()=>{if(task)watch(await act("task.resume",{task}));})));
  return {box,run:async(op,args)=>watch(await act(op,{...args,request_id:crypto.randomUUID()}))};
}
function studioPage(page,act,send){
  const id=field("英文角色编号","sample"), source=field("工作区相对路径 · PSD / PNG / JPG");
  const role=field("图层角色，如 face_base","face_base"), list=select({},"选择图层");
  const gallery=select({},"角色库"), image=el("img"), info=help(""), box=field("左,上,右,下","180,102,330,258");
  const opacity=field("透明度 0–1","1"), dx=field("水平偏移","0"), dy=field("垂直偏移","0");
  const mode=select({analytic:"解析法预览",tha4:"THA4 教师绑定"},"绑定方式");
  const args=()=>({character:id.value}), idx=()=>({index:+list.value});
  const queue=jobBox(act,send,refresh);
  const run=(op,data={})=>queue.run(op,{...args(),...data});
  let revision="";
  async function preview(single){
    const r=await send("layer.image",{...args(),...(single?idx():{})});
    image.hidden=!r.image;
    if(r.image)image.src=r.image;
  }
  async function refresh(){
    const r=await send("character.list");
    gallery.replaceChildren();
    for(const key of r.characters||[])gallery.add(new Option(names[key]||key,key));
    if(r.characters?.includes(id.value))gallery.value=id.value;
    const row=await send("layer.list",args());
    info.textContent=row.ok ? row.layers.length+" 层 · "+(row.missing.length?"缺少 "+row.missing.join("、"):"基础图层齐全")+
      (row.empty?.length?" · 空层 "+row.empty.join(","):""):"先创建角色，再导入工作区素材";
    revision=row.revision;
    list.replaceChildren();
    for(const [i,l] of (row.layers||[]).entries())list.add(new Option((i+1)+" / "+l.role,i));
    image.hidden=true;
    if(row.revision)await preview(false);
  }
  gallery.onchange=()=>{if(gallery.value!=="fish"){id.value=gallery.value;refresh();}};
  list.onchange=()=>preview(true);
  page.append(line(gallery,button("加载角色",()=>act("model.load",{character:gallery.value}),"live-load")),
    line(id,button("创建",async()=>{await act("character.create",args());await refresh();},"live-create"),
         button("检查",refresh)),info,source,
    line(button("导入素材",()=>run("layer.import",{source:source.value})),
         button("本地测试图层",()=>run("layer.generate",{backend:"fixture"}),"live-fixture")),
    help("外部生图未连接。可从项目导入文件，或使用本机 41 层测试 PSD。"),image,list,
    details("拆分与单层编辑",role,box,line(
      button("按矩形拆分",()=>run("layer.split",{...idx(),role:role.value,box:box.value.split(",").map(Number)})),
      button("新增同尺寸层",()=>run("layer.create",{source:source.value,role:role.value}))),
      help("透明度倍数、水平和垂直偏移"),line(opacity,dx,dy),line(
      button("应用",()=>run("layer.edit",{...idx(),opacity:+opacity.value,dx:+dx.value,dy:+dy.value})),
      button("修改角色",()=>run("layer.edit",{...idx(),role:role.value})),
      button("单层重做",()=>run("layer.redo",{...idx(),...(source.value?{source:source.value}:{})}))),
      button("查看合成",()=>preview(false))),
    details("物理与审核",line(...[true,false].map(enabled=>button(enabled?"开启物理":"关闭物理",
      ()=>act("physics.set",{...args(),enabled})))),
      help("请逐层核对原尺寸图像。确认后可启动耗时的本地教师绑定。"),
      button("我已审核当前图层",()=>act("layer.approve",{...args(),revision}))),
    mode,line(button("绑定",()=>run("model.bind",{mode:mode.value})),
      button("编译",()=>run("model.build",{mode:mode.value})),
      button("预览",()=>act("model.preview",args()),"live-preview"),
      button("预览版入库",async()=>{await act("model.register",args());await refresh();})),
    help("预览仅用于检查动作、口型与物理，仍需人工验收。"),queue.box);
  return {refresh};
}
function trainPage(page,act,send){
  const mode=select(modes,"动作策略"), feedback=select(labels,"期望动作"), history=select({},"权重版本");
  const result=el("div","live-metric"),summary=el("pre"),pred=el("pre"),chart=el("canvas");
  chart.width=560; chart.height=168;
  mode.onchange=()=>act("training.mode",{mode:mode.value});
  const queue=jobBox(act,send,refresh);
  function draw(m){
    if(!m?.id){result.textContent="未加载权重，当前使用规则";return;}
    result.textContent="合成留出集 "+m.test+" 条 · 网络 "+pct(m.accuracy)+" ／ 规则 "+pct(m.rules)+
      " · 默认"+modes[m.default]+" · 权重变化 "+m.delta.toFixed(2);
    const c=chart.getContext("2d");
    c.clearRect(0,0,560,168);
    c.beginPath();
    m.curve.forEach((v,i)=>c.lineTo(12+i*532/(m.curve.length-1),136-112*v.loss/m.curve[0].loss));
    c.lineWidth=4;c.strokeStyle="#7369cf";c.stroke();
    c.fillStyle="#84839c";c.font="20px sans-serif";
    c.fillText("损失 "+m.curve[0].loss.toFixed(3)+" → "+m.curve.at(-1).loss.toFixed(3),15,164);
    show(summary,{id:m.id,parent:m.parent,seed:m.seed,features:m.features,weights:m.weights,curve:m.curve});
  }
  async function refresh(){
    const r=await send("training.history");
    history.replaceChildren();
    const entries=new Map([r.active,...(r.history||[])].filter(m=>m?.id).map(m=>[m.id,m]));
    for(const id of entries.keys())history.add(new Option(id,id));
    history.onchange=()=>draw(entries.get(history.value));
    draw(r.active);
  }
  page.append(mode,result,chart,line(history,button("切换权重",async()=>{
    await act("training.activate",{id:history.value});await refresh();})),
    details("版本指标与权重",summary),
    line(feedback,button("纠正上次动作",()=>act("training.feedback",{action:feedback.value}))),
    line(button("重新训练",()=>queue.run("training.start",{seed:31}),"live-train"),
      button("增量训练",()=>queue.run("training.start",{incremental:true}))),
    help("CPU 本地运行，增量训练使用已记录的动作反馈。合成成绩不代表真人偏好。"),queue.box,
    details("独立推理",button("推理上次输入",async()=>show(pred,await act("training.infer"))),pred));
  return {refresh,paint(row){if(row.mode)mode.value=row.mode;}};
}
