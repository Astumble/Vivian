import {el} from "./api.js";

const axes=["头部左右","头部俯仰","头部侧倾","身体左右","视线左右","视线上下","嘴形","眼笑","眉内抬","闭眼"];
const inputs=["情绪倾向","活跃度","置信度","专注","左右","倾斜","强调","情绪余量"];
const blank=()=>Array.from({length:17},()=>Array(10).fill(0));
const text=s=>el("div","live-help",s);
const line=(...nodes)=>{const row=el("div","live-line");row.append(...nodes);return row;};
function control(tag,id,title){
  const node=el(tag);
  if(id)node.id="motion-"+id;
  node.setAttribute("aria-label",title);
  return node;
}
function button(title,id,action){
  const node=control("button",id,title);
  node.className="btn"; node.type="button"; node.textContent=title;
  node.onclick=async()=>{
    node.disabled=true;
    try{await action();}finally{node.disabled=false;}
  };
  return node;
}
function numeric(id,title,min,max,step,value,type="number"){
  return Object.assign(control("input",id,title),{type,min,max,step,value});
}
function labeled(title,node){
  const label=el("label","",title);
  label.append(node);
  return label;
}
function section(title,...children){
  const box=el("details");
  box.append(el("summary",null,title),...children);
  return box;
}
function replace(select,options,choice){
  select.replaceChildren(...options);
  if(options.some(o=>o.value===choice))select.value=choice;
}

export function motionEditor(page,act,send){
  const style=el("style",null,`
    .motion-grid{display:grid;grid-template-columns:1fr 1fr;gap:6px 12px}
    .motion-grid label{display:block;min-width:0}
    .motion-draw{touch-action:none;cursor:crosshair;border-radius:8px;width:560px;height:auto;aspect-ratio:560/224}
    .motion-stack{display:grid;gap:8px;min-width:0;grid-template-columns:minmax(0,1fr)}
    .motion-stack details>summary{cursor:pointer;font-weight:600}
    .motion-stack .motion-segment{padding:8px;border-left:3px solid var(--accent);background:var(--accent-weak)}
    .motion-segment .motion-grid{grid-template-columns:repeat(3,1fr);gap:4px}
    .motion-stack select{max-width:100%;text-overflow:ellipsis}
    .motion-stack :is(input,select,canvas){box-sizing:border-box;min-width:0;max-width:100%}
    .motion-stack input[type=range]{display:block;margin:0;padding:3px 0}
    .motion-stack .live-metric{overflow-wrap:anywhere}
  `);
  const box=el("div","motion-stack"), receipt=el("div","live-metric","等待执行");
  let pending=0, timer, curves=blank(), items=[], library=[], paused=false, task="", revision=0;
  const pause=button("暂停输入与情绪跟随","pause",async()=>{
    const row=await act("motion.pause",{enabled:!paused});
    if(row.ok)showPause(row.paused);
  });
  function showPause(value){
    paused=value;
    pause.textContent=paused?"恢复输入与情绪跟随":"暂停输入与情绪跟随";
    pause.setAttribute("aria-pressed",String(paused));
  }
  let submissions=false;
  const consent=button("允许发送后跟随","submissions",async()=>{
    const row=await act("motion.submissions",{enabled:!submissions});
    if(row.ok)showConsent(row.submissions);
  });
  function showConsent(value){
    submissions=value;
    consent.textContent=value?"撤销发送后跟随授权":"允许发送后跟随";
    consent.setAttribute("aria-pressed",String(value));
  }
  function paint(row){
    if(typeof row.motion_paused==="boolean")showPause(row.motion_paused);
    if(typeof row.motion_submissions==="boolean")showConsent(row.motion_submissions);
    const result=row.motion_result;
    if(!result?.opid || pending && result.opid!==pending)return;
    receipt.textContent="动作 "+result.opid+(result.rendered?" · 已确认绘制":" · 未确认绘制");
    if(result.frames)receipt.textContent+=" · 前 "+result.frames+" 帧头部 X "+result.xmin+"° 至 "+result.xmax+"°";
    pending=0;
  }
  function watch(row){
    if(!row.ok || !row.receipt)return;
    pending=row.opid;
    receipt.textContent="动作 "+row.opid+" · 等待绘制";
    clearTimeout(timer);
    const until=Date.now()+1000*row.duration+1300;
    const check=async()=>{
      if(!page.isConnected || pending!==row.opid)return;
      const state=await send("state.get");
      if(pending!==row.opid)return;
      if(state.ok)paint(state);
      if(!pending)return;
      if(Date.now()<until)timer=setTimeout(check,350);
      else {receipt.textContent="本次未收到绘制确认";pending=0;}
    };
    timer=setTimeout(check,250);
  }
  const duration=numeric("duration","片段时长",.6,8,.1,2.4);
  const grid=el("div","motion-grid");
  const values=inputs.map((title,i)=>{
    const node=numeric("input-"+i,title,[1,2,6].includes(i)?0:-1,1,.01,[.25,.6,.85,.2,.05,.1,.6,0][i],"range");
    const label=labeled("",node);
    const output=el("span");
    node.oninput=()=>output.textContent=title+" "+Number(node.value).toFixed(2);
    node.oninput(); label.prepend(output); grid.append(label);
    return node;
  });
  const signal=()=>values.map(node=>+node.value);
  const generate=button("生成并预览","generate",async()=>{
    const row=await act("motion.generate",{signal:signal(),duration:+duration.value,play:true});
    if(!row.ok)return;
    curves=row.points; draw(); watch(row);
  });
  const channel=control("select","channel","控制维度");
  axes.forEach((name,i)=>channel.add(new Option(name,String(i))));
  const position=numeric("position","时刻",1,15,1,8,"range");
  const value=numeric("value","控制值",-1,1,.001,0,"range");
  const plot=control("canvas","plot","拖动绘制参数曲线，或使用下面的时刻与控制值滑块");
  plot.className="motion-draw";plot.width=560;plot.height=224;
  const caption=text("");
  function draw(){
    const axis=+channel.value, pos=+position.value, ctx=plot.getContext("2d");
    // Keep the editor's 560 × 224 coordinate system independent of display scaling.
    ctx.setTransform(plot.width/560,0,0,plot.height/224,0,0);
    ctx.fillStyle="#122634";ctx.fillRect(0,0,560,224);
    ctx.strokeStyle="#385363";ctx.lineWidth=1;
    for(let i=0;i<=16;i++){
      ctx.beginPath();ctx.moveTo(16+i*33,14);ctx.lineTo(16+i*33,210);ctx.stroke();
    }
    ctx.fillStyle="#638290";ctx.fillRect(16,111,528,2);
    ctx.strokeStyle="#6eead4";ctx.lineWidth=4;ctx.beginPath();
    curves.forEach((row,i)=>ctx.lineTo(16+i*33,112-row[axis]*95));
    ctx.stroke();
    curves.forEach((row,i)=>{
      ctx.beginPath();ctx.arc(16+i*33,112-row[axis]*95,i===pos?8:4,0,Math.PI*2);
      ctx.fillStyle=i===pos?"#ffd38b":"#e1fcfa";ctx.fill();
    });
    value.value=curves[pos][axis];
    caption.textContent=axes[axis]+" · "+(duration.value*pos/16).toFixed(2)+" 秒 · "+Number(value.value).toFixed(3);
  }
  new ResizeObserver(([entry])=>{
    const {width,height}=entry.contentRect;
    if(!width||!height)return;
    const d=Math.min(window.devicePixelRatio||1,4);
    const w=Math.round(width*d),h=Math.round(height*d);
    if(plot.width===w&&plot.height===h)return;
    plot.width=w;plot.height=h;draw();
  }).observe(plot);
  position.oninput=channel.onchange=duration.oninput=draw;
  value.oninput=()=>{curves[+position.value][+channel.value]=+value.value;draw();};
  function trace(event){
    const r=plot.getBoundingClientRect();
    position.value=Math.round(((event.clientX-r.left)/r.width*560-16)/33);
    value.value=(112-(event.clientY-r.top)/r.height*224)/95;
    value.oninput();
  }
  plot.onpointerdown=e=>{plot.setPointerCapture(e.pointerId);trace(e);};
  plot.onpointermove=e=>{if(plot.hasPointerCapture(e.pointerId))trace(e);};
  const title=control("input","title","新片段名");
  title.placeholder="新片段名";title.maxLength=40;
  const asset=control("select","asset","已创建的片段或编排");
  const example=control("select","example","训练用片段");
  const weight=control("select","weight","生成器权重");
  const version=text(""), metrics=text(""), queue=el("div","motion-stack");
  async function refresh(choice,selected){
    const token=++revision;
    const row=await send("motion.library");
    if(!row.ok || token!==revision)return;
    library=row.assets;
    replace(asset,library.map(x=>new Option((x.kind==="sequence"?"编排":x.source==="authored"?"自编":"生成")+" · "+x.title+" · "+x.duration.toFixed(1)+" 秒",x.id)),choice||asset.value);
    replace(example,[new Option("只用合成监督",""),...library.filter(x=>x.kind==="clip").map(x=>new Option(x.title,x.id))],example.value);
    replace(weight,row.versions.map(id=>new Option((id===row.active?"当前 · ":"")+(id==="bundled"?"随附生成器":id),id)),selected||row.active);
    version.textContent=row.warning||("当前生成器 · "+row.active+" · 留出误差 "+row.info.validation.toFixed(5));
    showPause(row.paused);showConsent(row.submissions);renderList();
  }
  const create=button("保存为新片段","save",async()=>{
    const row=await act("motion.create",{title:title.value,points:curves,signal:signal(),duration:+duration.value});
    if(row.ok)await refresh(row.id);
  });
  const edit=button("读入编辑","load",async()=>{
    if(!asset.value)return;
    const row=await act("motion.read",{id:asset.value});
    if(!row.ok)return;
    if(row.kind==="sequence"){
      items=row.items;sequenceName.value=row.title;renderList();return;
    }
    curves=row.points;title.value=row.title;duration.value=row.duration;
    row.signal.forEach((v,i)=>{values[i].value=v;values[i].oninput();});draw();
  });
  const add=button("加入时间轴","add",()=>{
    const row=library.find(x=>x.id===asset.value);
    if(row?.kind!=="clip"){receipt.textContent="请先选择单个片段";return;}
    if(items.length>=12){receipt.textContent="最多编排 12 段";return;}
    items.push({clip:row.id,speed:1,gain:1,blend:items.length ? .15 : 0});renderList();
  });
  function renderList(){
    queue.replaceChildren();
    items.forEach((item,i)=>{
      if(!i)item.blend=0;
      const controls=el("div","motion-grid"), section=el("div","motion-segment");
      const label=library.find(x=>x.id===item.clip)?.title||"片段缺失";
      for(const [key,desc,min,max] of [["speed","速度 ×",.5,2],["gain","幅度",.1,1],["blend","交叠秒",0,4]]){
        const node=numeric("",desc,min,max,.05,item[key]);
        if(key==="blend"&&!i)node.disabled=true;
        node.oninput=()=>item[key]=+node.value;
        controls.append(labeled(desc,node));
      }
      const up=button("上移","",()=>{items.splice(i-1,0,items.splice(i,1)[0]);renderList();});
      up.disabled=!i;
      section.append(line(el("strong",null,(i+1)+" · "+label),up,button("移出","",()=>{items.splice(i,1);renderList();})),controls);
      queue.append(section);
    });
    if(!items.length)queue.append(text("从作品中选择片段，按播放顺序加入。"));
  }
  const sequenceName=control("input","sequence-title","编排名");
  sequenceName.placeholder="编排名";sequenceName.maxLength=40;
  const arrange=button("保存编排","arrange",async()=>{
    const row=await act("motion.arrange",{title:sequenceName.value,items});
    if(row.ok)await refresh(row.id);
  });
  const play=button("执行选中作品","play",async()=>{
    if(asset.value)watch(await act("motion.execute",{id:asset.value}));
  });
  const progress=el("progress"); progress.max=100;progress.value=0;
  const train=button("训练新版本","train",async()=>{
    if(task)return;
    let row=await act("motion.train",{clips:example.value?[example.value]:[],seed:311,request_id:crypto.randomUUID()});
    if(!row.ok)return;
    task=row.task;
    while(["queued","running"].includes(row.status) && page.isConnected){
      progress.value=row.progress; metrics.textContent="训练中 · "+row.progress+"%";
      await new Promise(resolve=>setTimeout(resolve,300));
      row=await send("task.status",{task});
      if(!row.ok)break;
    }
    task="";progress.value=row.progress||0;
    if(row.status!=="done"){metrics.textContent=row.error||"训练已结束，未生成权重";return;}
    const m=row.result.info;
    metrics.textContent=m.steps+" 步 · 留出均方误差 "+m.initial_validation.toFixed(5)+" → "+m.validation.toFixed(5)+
      " · 末步梯度 "+m.grad.toFixed(5)+(m.authored?" · 片段误差 "+m.authored_loss.toFixed(5):"")+" · 待手动启用";
    await refresh("",row.result.id);
  });
  const activate=button("启用选中权重","activate",async()=>{
    const row=await act("motion.activate",{id:weight.value});
    if(row.ok)await refresh();
  });
  const halt=button("停止","halt",()=>act("motion.stop"));
  const short=section("3 · 训练连续生成器",text("使用合成监督，可另选本项目片段参与拟合。只写新版本，完成后手动启用。"),
    example,line(train,button("取消","",()=>task&&act("task.cancel",{task}))),progress,metrics,weight,activate);
  box.append(receipt,line(halt,pause),consent,
    text("关闭「本地草稿语义」后，可单独允许本次舞台在本机分析已发送的非私密语句。停止舞台后授权失效。"),
    version,el("strong",null,"1 · 生成或绘制"),grid,
    line(text("时长（秒）"),duration,generate),channel,plot,caption,labeled("时刻",position),labeled("控制值",value),
    line(button("空白曲线","",()=>{curves=blank();draw();}),button("预览编辑","preview",async()=>{
      watch(await act("motion.preview",{points:curves,duration:+duration.value}));
    })),line(title,create),el("strong",null,"2 · 作品与时间轴"),asset,line(edit,add,play),
    queue,line(sequenceName,arrange),short);
  page.append(style,box);draw();renderList();
  return {refresh,paint,openTraining(){
    short.open=true;
    requestAnimationFrame(()=>short.scrollIntoView({block:"nearest"}));
  }};
}
