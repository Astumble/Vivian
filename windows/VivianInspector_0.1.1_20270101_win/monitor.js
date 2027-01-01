'use strict';
window.monitorUI=(()=>{
 const el=id=>document.getElementById(id);
 const put=(element,value)=>{if(element.textContent!==value)element.textContent=value};
 const node=(tag,value='',cls='')=>{const n=document.createElement(tag);n.textContent=value;n.className=cls;return n};
 const clamp=(v,lo,hi)=>Math.min(Math.max(v,lo),Math.max(lo,hi));
 const finite=Number.isFinite,fmt=v=>Number.isInteger(v)?String(v):String(+v.toFixed(4));
 const when=t=>new Date(Math.round(t)).toTimeString().slice(0,8)+'.'+String(Math.round(t)%1000).padStart(3,'0');
 const names={all:'全部模块',rate:'事件速率',affect:'情绪估计',motion:'连续动作生成',agent:'Agent 对话',flow:'工作流',desktop:'桌面操作',search:'记忆检索',bge:'BGE 编码',
  memory:'个人映射',stage:'Live2D 动作',predict:'回复预测',capture:'设备采集',vad:'语音活动',cam:'音色一致性',asr:'中文识别',
  whisper:'Whisper',tts:'语音合成',voicefit:'音色训练',tiny:'TinyGPT'};
 const phases={pulse:'实测采样',compared:'已保存来源比较',retracted:'已撤销来源比较',sumstart:'请求会话总结',sumdone:'总结已写入',sumfailed:'总结未生成',indexed:'写入向量',layer:'编码层观测',created:'新建对话（未推理）',start:'开始',delta:'收到文字',train:'训练开始',approval:'等待审批',tool:'工具请求',result:'工具返回',
  completed:'回合完成',done:'完成',running:'运行中',interrupted:'已中断',waiting:'等待中',failed:'失败',error:'错误',
  cancelled:'已取消',skip:'无模型结果',fallback:'转入备用',step:'节点执行',update:'参数更新',stopped:'已停止'};
 const units={sample:'采样序号',mode:'采集模式',reason:'状态码',action:'动作编号',rendered:'已绘制',eid:'编码编号',layer:'编码层',tokens:'词元数',opid:'操作编号',input:'输入字数',output:'输出字数',chunk:'本段字数',calls:'工具调用',ms:'耗时 ms',count:'数量',hits:'命中',
  steps:'步骤',dimension:'维度',query:'查询编码',score:'分数',updates:'梯度步',grad:'梯度范数',loss:'损失',val:'验证损失',
  delta:'参数变化',progress:'进度',worker:'子进程',warm:'预热',fallback:'回退',network:'网络启用',
  valence:'正负倾向',arousal:'活跃度',confidence:'信号支持度',mask:'输入位',text_val:'文本倾向',face_val:'面部倾向',parent:'关联情绪编号'};
 names.llm='模型调用';
 Object.assign(units,{inTokens:'输入词元',outTokens:'输出词元',cached:'缓存命中词元'});
 const modelPhases={boot:'执行器启动',ready:'执行器就绪',submit:'提交给执行器',step:'模型步骤开始',
   reply:'模型步骤返回',attempt:'尝试未产生消息',partial:'模型步骤中断'};
 const sections=[
  {id:'talk',title:'对话与执行',hint:'模块事件',tint:'#bad0e2',keys:['agent','llm','flow','desktop']},
  {id:'vector',title:'向量与记忆',hint:'检索与编码',tint:'#dab4d7',keys:['search','bge','memory']},
  {id:'role',title:'角色与交互',hint:'情绪与动作',tint:'#e6e4a6',keys:['affect','motion','stage','predict']},
  {id:'sound',title:'语音与训练',hint:'推理与训练',tint:'#d9d9d9',keys:['capture','vad','cam','asr','whisper','tts','voicefit','tiny']}
 ];
 const channels=sections.flatMap(s=>s.keys),groups=new Map(sections.map(s=>[s.id,s]));
 const triggers={
  llm:'等待 Vivian 执行器启动及模型步骤，词元数仅在服务报告时显示',
  affect:'等待有效文本、语音或面捕信号',motion:'等待连续动作生成、回归训练或舞台回执',
  agent:'等待工作台对话回合',flow:'等待工作流执行',desktop:'等待已授权的桌面操作',
  search:'等待记忆检索',bge:'等待本机编码，普通检索可能跳过编码',memory:'等待检索产生个人映射，回退检索没有投影',
  capture:'等待听写、对话或面捕',stage:'等待动作网络推理或训练',predict:'等待回复排序或训练',vad:'等待语音活动检测',
  cam:'等待音色比对',asr:'等待中文语音识别',whisper:'等待多语种识别或中文识别回退',
  tts:'等待语音合成或预热',voicefit:'等待音色训练上报',tiny:'TinyGPT 仅在“单测与实验”上报'
 };
 const keysOf=key=>key==='all'||key==='rate'?channels:groups.get(key)?.keys||[key];
 function emptyReason(key,list,online){
  if(list.some(r=>keysOf(key).includes(r.channel)))return '时间范围外有事件，可点“回到最新”';
  if(view.mode==='lab')return specs?.[key]||!names[key]||key==='all'||key==='rate'?'尚无对应单测或实验事件':'单测与实验没有此通道';
  if(key==='tiny')return triggers.tiny;
  if(!online)return warning||'来源未连接，暂无事件';
  if(view.paused)return '已暂停显示，可点“回到最新”';
  if(key==='memory'&&list.findLast(r=>r.channel==='search')?.values.fallback)return '最近检索已回退，未提供个人映射';
  return triggers[key]||'已连接，等待模块运行';
 }
 const titleOf=key=>names[key]||groups.get(key)?.title;
 const tint=key=>sections.find(s=>s.id===key||s.keys.includes(key))?.tint||'#d1e2f1';
 const colors=['#145fbb','#038066','#b4433b','#782ea7','#1848cb','#54861f','#1767b0','#7546ac','#b17400','#be365d',
  '#206f83','#912854','#515a9d','#ba603b','#6f5430','#137c5b','#4854c4'];
 const colorOf=k=>colors[channels.indexOf(k)]||'#276faf';
 const plots=createInspectorPlots({fmt,when,names,units,colorOf});
 const modalities=v=>['文本','语音','面部'].filter((_,i)=>v.mask&(1<<i));
 const labelPhase=r=>r.channel==='llm'?modelPhases[r.phase]||r.phase:r.channel==='motion'?({train:'回归训练',step:'连续生成',result:'绘制回执'}[r.phase]||r.phase):
  r.channel==='affect'?(r.phase==='stopped'?'信号失效':'情绪估计'):phases[r.phase]||r.phase;
 const icons={
  fold:'M4 6L8 2L12 6M4 10L8 14L12 10',expand:'M4 2L8 6L12 2M4 14L8 10L12 14',
  close:'M4 4L12 12M12 4L4 12', down:'M4 6L8 10L12 6',filter:'M2 3H14L9 9V13L7 14V9Z',
  both:'M1.5 2H14.5V14H1.5ZM2 9H14M4 7L6.5 5L9 6.5L12 4M6 9V14M2 11.5H14',
  graph:'M2 2V14H14M4 10L7 6L10 8L14 3',table:'M1.5 2H14.5V14H1.5ZM2 6H14M2 10H14M6 2V14',
  max:'M2 2H14V14H2ZM2 4H14',restore:'M5 5V2H14V11H11M2 5H11V14H2ZM2 7H11',
  back:'M10 4L6 8L10 12',next:'M6 4L10 8L6 12',
  reset:'M2 7A6 6 0 0 1 13 5L14 6M14 2V6H10M14 9A6 6 0 0 1 3 11L2 10M2 14V10H6',
  zoom:'M11 7A4.5 4.5 0 1 1 2 7A4.5 4.5 0 1 1 11 7M10 10L14 14M4.5 7H8.5M6.5 5V9',
  empty:'M1 2H15V14H1ZM1 5H15M5 5V14M7 11L9 9L11 10L13 7',
  add:'M3 8H13M8 3V13'
 };
 function icon(key){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox','0 0 16 16');svg.setAttribute('aria-hidden','true');svg.setAttribute('class','thinIcon');
  const path=document.createElementNS(svg.namespaceURI,'path');path.setAttribute('d',icons[key]);svg.append(path);
  return svg;
 }
 function decorate(b,key,handler){
  b.ariaLabel=b.title;b.classList.add('tool');b.append(icon(key));b.onclick=handler;return b
 }
 function tool(title,iconKey,handler){
  const b=node('button');b.title=title;return decorate(b,iconKey,handler)
 }
 const monitor=el('monitor'),stack=el('trackStack'),marker=stack.querySelector('.dropLine');
 const rows={live:[],preview:[],lab:[]},tests={},arrivals=new WeakMap(),history=[];
 const sourceNames={live:'Vivian 工作台',preview:'独立演示',lab:'单测与实验'};
 const {connectedRows,sourceKey,processLabel}=inspectorSignals;
 const sameSource=(a,b)=>a.source===b.source&&a.pid===b.pid&&a.run===b.run&&a.link===b.link;
 const spaceEpochs=new Map();
 const active=()=>document.body.dataset.panel==='monitor';
 const session=home=>({mode:'live',filter:'',paused:null,cuts:{},tracks:[],selected:null,
  auto:home,max:null,range:null,brush:null,cursor:null,follow:0,side:'',bottom:'',scroll:0});
 let view=session(true),revision=0,seq=0,clients=[],warning='',queued=0,lastTick=0;
 let explorerVisible=true,pinned=true,lastRange=null,rulerPlot=null;
 const filtered=(source=view.mode)=>rows[source].filter(r=>arrivals.get(r)>(view.cuts[source]||0));
 const live=createInspectorLive({el,node,put,plots,when,fmt,names,phases,units,snapshot(){
  const online=clients.filter(c=>c.source==='live');
  return {clients:online,rows:connectedRows(rows.live,online),warning};
 }});
 let heldSplit=null;
 function schedule(){
  if(active()&&!queued&&!heldSplit)queued=requestAnimationFrame(()=>{queued=0;if(!heldSplit)draw()})
 }
 function redraw(){revision++;schedule()}
 function log(message){
  history.unshift([when(Date.now()),message]);
  if(history.length>80)history.length=80;
 }
 function offer(item){
  if(item.channel==='vector')return; // 只保留当前空间，不把状态快照加入事件表。
  if(!channels.includes(item.channel)||!finite(item.time)||!item.values)return;
  const dest=rows[item.source];
  if(!Array.isArray(dest))return;
  arrivals.set(item,++seq);
  dest.push(item);
  if(dest.length>1200)dest.splice(0,dest.length-1200);
  if(['failed','error','cancelled','interrupted','sumfailed'].includes(item.phase))
   log((sourceNames[item.source]||'现场')+' · '+names[item.channel]+' · '+phases[item.phase]+' · PID '+item.pid);
 }
 function discard(mode,drop){
  if(firstClick?.page.mode===mode)firstClick=null;
  rows[mode]=rows[mode].filter(r=>!drop(r));
  if(view.mode===mode)inspector.replaceChildren();
  history.length=0;
  for(const s of new Set([view,...workspace.sessions])){
   if(s.mode!==mode)continue;
   s.paused=null;s.cursor=null;s.range=null;s.brush=null;
   for(const t of s.tracks)t.discard();
  }
  revision++;
 }
 function take(e){
  live.take?.(e);
  if(e.clients){
   const nextWarning=e.error||'';
   if(nextWarning&&nextWarning!==warning)log(nextWarning);
   for(const c of clients)if(!e.clients.some(next=>sameSource(c,next))){
    spaceEpochs.delete(sourceKey(c));
    discard(c.source,r=>sameSource(c,r));
   }
   for(const c of e.clients)if(!clients.some(prev=>sameSource(c,prev))){
    log('连接 '+sourceNames[c.source]+' · '+processLabel(c));
   }
   clients=e.clients;warning=nextWarning;
   const count=clients.filter(c=>c.source==='live').length;
   put(el('linkState'),count?count+' 个进程在线':warning?warning.includes('不兼容')?'接口不兼容':'连接异常':clients.length?'仅演示在线':'等待 Vivian');
   const sources=clients.filter(c=>c.source==='live').map(processLabel).join('，');
   el('linkState').title=[warning,sources||(clients.length?'仅独立演示在线':'正在探测本机 Vivian 接口'), '点击重新探测并进入现场监测'].filter(Boolean).join(' · ');
   el('linkState').classList.toggle('online',!!clients.length);
  }
  for(const row of e.rows||[]){
   if(row.source!=='lab'&&!clients.some(c=>sameSource(c,row)))continue;
   if(row.channel==='vector'){
    const id=sourceKey(row),epoch=spaceEpochs.get(id);
    if(epoch!==undefined&&epoch!==row.values.epoch)discard(row.source,r=>sameSource(r,row));
    spaceEpochs.set(id,row.values.epoch);
    continue
   }
   if(row.channel==='agent'&&row.phase==='created'){
    spaceEpochs.delete(sourceKey(row));
    discard(row.source,r=>sameSource(r,row));
   }
   offer(row);
  }
  live.schedule();
  if(!view.paused||e.clients||view.bottom)redraw();
 }
 function clearManual(key){
  const drop=r=>r.manual===true&&(!key||r.channel===key);
  if(rows.lab.some(drop)){
   discard('lab',drop);
   redraw()
  }
  if(key)delete tests[key];else for(const k of Object.keys(tests))delete tests[k]
 }
 function manual(m){
  if(m.kind==='begin'&&m.order===1)clearManual();
  if(m.kind==='begin')tests[m.key]={start:performance.now(),id:'',seq:0,pid:0};
  const key=m.key||m.data?.key,t=tests[key];if(!t)return;
  let phase,values={};
  if(m.kind==='event'&&m.scope){
    t.id=m.scope.uid.slice(0,12);t.pid=m.scope.pid;
    const metric=m.scope.metrics||{};
    values={sample:m.scope.seq};
    for(const [name,value] of Object.entries({
     steps:metric['训练步']??m.step,loss:metric['损失']??m.loss,val:metric['验证损失']??m.val,
     grad:metric['梯度']??m.grad,delta:metric['参数改变量']??m.delta
    }))if(finite(value))values[name]=value;
    phase='step'
  }else if(m.kind==='result'){
    phase='done';values={ms:m.data.ms,count:m.data.samples,scores:m.data.bars?.map(b=>b[1]).filter(finite).slice(0,12)}
  }else if(m.kind==='failed'){phase='failed';values.ms=performance.now()-t.start}
  else return;
  offer({channel:key,source:'lab',manual:true,time:Date.now(),seq:++t.seq,pid:t.pid,run:t.id,phase,values});
  if(phase!=='step')delete tests[key];
  if(!view.paused&&view.mode==='lab')redraw()
 }

 // The same splitter works with touch, mouse, keyboard and a double-click reset.
 function split(label,vertical,getter,setter,target=node('div'),sign=1,limits=()=>[-Infinity,Infinity]){
  const prop=vertical?'clientX':'clientY';
  target.classList.add('splitter');target.title=label+'，双击复位';target.tabIndex=0;
  target.setAttribute('role','separator');target.ariaLabel=label;
  target.setAttribute('aria-orientation',vertical?'vertical':'horizontal');
  // Move only the divider while the pointer is held. Resizing every backing
  // canvas on each move otherwise invalidates the whole chart at high DPI.
  let start=null;
  function project(e){
   const diff=(e[prop]-start.at)*sign;
   return clamp(start.value+diff,start.min,start.max)
  }
  function finish(e,commit=false){
   if(!start||(e&&e.pointerId!==start.id))return;
   const value=commit?project(e):start.value;
   const before=start;
   start=null;heldSplit=null;
   target.style.removeProperty('transform');
   target.classList.remove('moving');
   if(target.hasPointerCapture(before.id))target.releasePointerCapture(before.id);
   if(commit&&e[prop]!==before.at)setter(value,false);
   schedule()
  }
  target.onpointerdown=e=>{
   if(e.button!==0||heldSplit)return;
   e.preventDefault();
   const [min,max]=limits();
   start={at:e[prop],value:getter(),id:e.pointerId,min,max};
   if(e.isTrusted)target.setPointerCapture(e.pointerId);
   heldSplit=finish;
   target.classList.add('moving')
  };
  target.onpointermove=e=>{
   if(!start||e.pointerId!==start.id)return;
   const offset=(project(e)-start.value)*sign;
   target.style.transform=vertical?'translate3d('+offset+'px,0,0)':'translate3d(0,'+offset+'px,0)'
  };
  target.onpointerup=e=>finish(e,true);
  target.onpointercancel=target.onlostpointercapture=e=>finish(e);
  target.ondblclick=()=>setter(0,true);
  target.onkeydown=e=>{
   const delta=vertical?{ArrowLeft:-1,ArrowRight:1}:{ArrowUp:-1,ArrowDown:1};
   if(e.key==='Home'||e.key==='Enter')setter(0,true);
   else if(delta[e.key])setter(getter()+delta[e.key]*sign*(e.shiftKey?40:10),false);
   else return;
   e.preventDefault()
  };
  return target;
 }

 // The timeline keeps absolute event times across plots, selections and zoom operations.
 let gesture=null,bounds={start:0,end:0},extent=null;
 function eventExtent(list){
  if(!list.length)return null;
  const start=list[0].time,end=list.at(-1).time;
  const margin=start===end?500:Math.max(5,Math.round((end-start)*.035));
  return {start:start-margin,end:end+margin}
 }
 function normalRange(list,now,connected){
  const tip=list.at(-1)?.time||now;
  const end=Math.max(tip,connected?now:tip);
  const start=Math.min(list[0]?.time||end,end-60000);
  const fit=eventExtent(list);
  bounds={start:Math.min(fit?.start??start,start,end-view.follow*1000),end:Math.max(end,fit?.end??end)};
  if(view.follow)return {start:end-view.follow*1000,end};
  if(view.mode==='lab'&&fit)return fit;
  return {start,end}
 }
 function restoreTime(){
  gesture=null;view.range=null;view.cursor=null;view.brush=null;redraw();
 }
 function resumeLatest(){
  view.paused=null;view.follow=0;
  if(view.filter&&!clients.some(c=>sourceKey(c)===view.filter))view.filter='';
  for(const t of view.tracks)t.resume();
  if(view.side==='settings')refreshPanels();
  if(!view.tracks.length)insert('all');
  view.selected?.expand();
  restoreTime();draw();
 }
 el('resumeLive').onclick=resumeLatest;
 function setWindow(start,span){
  const width=clamp(Math.round(span),10,bounds.end-bounds.start);
  const left=clamp(Math.round(start),bounds.start,bounds.end-width);
  view.range={start:left,end:left+width};view.brush=null;view.cursor=null;
  redraw()
 }
 function zoomSelection(){
  if(view.brush)setWindow(view.brush[0],view.brush[1]-view.brush[0]);
  else if(extent)setWindow(extent.start,extent.end-extent.start)
 }
 const eventTime=(e,plot)=>Math.round(plot.t(e.clientX-e.currentTarget.getBoundingClientRect().left));
 const time={
  down(e,plot){
   if(!plot||e.button!==0)return;
   e.preventDefault();
   gesture={id:e.pointerId,at:eventTime(e,plot),x:e.clientX,y:e.clientY,plot,pan:e.shiftKey,
    before:{range:view.range,brush:view.brush}};
   view.range={start:plot.start,end:plot.end};view.cursor=gesture.at;
   if(!gesture.pan)view.brush=null;
   if(e.isTrusted)e.currentTarget.setPointerCapture(e.pointerId);
   redraw();
  },
  move(e,plot){
   if(gesture&&gesture.id!==e.pointerId)return;
   const p=gesture?.plot||plot;
   if(!p)return;
   const at=eventTime(e,p);
   if(gesture){
    if(gesture.pan)setWindow(p.start+gesture.at-at,p.span);
    else{
     view.brush=Math.abs(e.clientX-gesture.x)<3?null:[Math.min(gesture.at,at),Math.max(gesture.at,at)];
     view.cursor=at;redraw();
    }
   }else if(view.cursor!==at){view.cursor=at;scheduleCursor()}
  },
  up(e){
   if(!gesture||gesture.id!==e.pointerId)return;
   const tap=!gesture.pan&&Math.hypot(e.clientX-gesture.x,e.clientY-gesture.y)<4;
   time.move(e,gesture.plot);
   if(!view.brush&&!gesture.pan)view.range=gesture.before.range;
   gesture=null;redraw();return tap;
  },
  cancel(){if(gesture)Object.assign(view,gesture.before);gesture=null;view.cursor=null;redraw()},
  leave(){if(!gesture&&view.cursor!=null){view.cursor=null;scheduleCursor()}},
  wheel(e,p){
   if(!p||!e.deltaY)return;
   e.preventDefault();
   if(e.shiftKey){setWindow(p.start+Math.sign(e.deltaY)*p.span*.12,p.span);return}
   const at=eventTime(e,p),span=clamp(p.span*Math.exp(clamp(e.deltaY,-250,250)*.0025),10,bounds.end-bounds.start);
   setWindow(at-(at-p.start)*span/p.span,span);
  },
  reset:restoreTime
 };
 const ruler=el('ruler');
 ruler.onpointerdown=e=>time.down(e,rulerPlot);ruler.onpointermove=e=>time.move(e,rulerPlot);
 ruler.onpointerup=time.up;ruler.onpointercancel=time.cancel;ruler.onpointerleave=time.leave;
 ruler.addEventListener('wheel',e=>time.wheel(e,rulerPlot),{passive:false});
 ruler.ondblclick=restoreTime;
 ruler.onkeydown=e=>{
  if(!lastRange)return;
  const {start,end}=lastRange,span=end-start;
  if(e.key==='Home'||e.key==='Escape')restoreTime();
  else if(e.key==='Enter')zoomSelection();
  else if(['+','=','-'].includes(e.key)){
   const width=span*(e.key==='-'?2:.5);
   setWindow(start+(span-width)/2,width);
  }else if(e.key==='ArrowLeft'||e.key==='ArrowRight')setWindow(start+(e.key==='ArrowLeft'?-1:1)*.1*span,span);
  else return;
  e.preventDefault()
 };
 decorate(el('resetTime'),'reset',restoreTime);decorate(el('zoomTo'),'zoom',zoomSelection);
 decorate(el('timeBack'),'reset',restoreTime);
 // 悬停只移动合成层的细线，共用原来已绘制的坐标变换。
 let cursorFrame=0;
 function scheduleCursor(){
  if(!cursorFrame)cursorFrame=requestAnimationFrame(()=>{cursorFrame=0;paintCursor()})
 }
 function paintCursor(){
  if(!active())return;
  const {cursor,brush}=view;
  function locate(element,plot){
   const visible=!!plot&&cursor!=null&&cursor>=plot.start&&cursor<=plot.end;
   if(element.hidden===visible)element.hidden=!visible;
   if(visible)element.style.transform='translateX('+Math.round(plot.x(cursor))+'px)'
  }
  for(const t of view.tracks)locate(t.cursor,t.plot);
  locate(el('rulerCursor'),rulerPlot);
  const span=brush?brush[1]-brush[0]:0;
  const text=brush?'选中 '+(span<1000?span+' ms':fmt(span/1000)+' s'):cursor!=null?when(cursor):view.range?'固定范围':'';
  put(el('pickedTime'),text);
 }
 function drawTime(range){
  rulerPlot=plots.ruler(ruler,range);
  const {start,end,brush}=range;
  paintCursor();
  put(el('rangeTime'),when(start)+' 起');
  el('timeBand').title=when(start)+' – '+when(end)+'　拖动选区，滚轮缩放，Shift 拖动平移，双击复位';
  const zoom=el('zoomTo');
  zoom.ariaLabel=zoom.title=brush?'放大所选时间段':'缩放到图表内的事件范围';
  zoom.disabled=!brush&&!extent;
  el('timeBack').disabled=!view.range&&!brush;
 }
 const actionNames=['欢迎','思考','专注','庆祝','担心','安慰','观察','静止'];
 const trackFactory=createInspectorTracks({node,tool,icon,split,plots,colorOf,keysOf,titleOf,names,phases,units,fmt,when,tint,actionNames,modalities,labelPhase,
   schedule,redraw,time,layout,draggable,focus,inspect,maximize,remove});
 function focus(t){
  if(view.selected===t)return;
  view.selected?.focused(false);
  view.selected=t;t?.focused(true);
  if(t){
   const i=view.tracks.indexOf(t);
   if(i>=0)put(document.querySelector('.dockIndex'),String(i+1));
  }
  schedule();
 }
 function maximize(t){
  view.max=view.max===t?null:t;
  focus(t);layout();
 }
 function remove(t){
  const i=view.tracks.indexOf(t);
  if(i<0)return;
  view.tracks.splice(i,1);t.el.remove();
  if(t===view.max)view.max=null;
  if(t===view.selected)focus(view.tracks[Math.min(i,view.tracks.length-1)]||null);
  view.auto=false;layout();redraw();
 }
 function insert(key,{replace=false,before=null}={}){
  if(!titleOf(key))return;
  const previous=view.selected;
  view.auto=false;
  if(replace&&previous?.key===key){previous.expand();layout();return previous}
  let index=before?view.tracks.indexOf(before):view.tracks.length;
  const t=trackFactory.create(key);
  if(replace&&previous){
   index=view.tracks.indexOf(previous);previous.el.remove();
   view.tracks.splice(index,1);
   if(view.max===previous)view.max=t;
  }else view.max=null;
  view.tracks.splice(index,0,t);focus(t);
  layout();redraw();
  t.el.scrollIntoView({behavior:'instant',block:'nearest',inline:'nearest'});
  return t;
 }
 function layout(){
  stack.querySelectorAll(':scope > .splitter').forEach(g=>g.remove());
  const showing=view.tracks.filter(t=>!view.max||view.max===t);
  el('dropHint').hidden=!!showing.length;
  el('timeBand').hidden=!showing.length;
  stack.classList.toggle('maximized',!!view.max);
  stack.classList.toggle('hasSeries',showing.some(t=>t.aggregate&&t.mode!=='table'&&!t.collapsed));
  let prev=null;
  for(const t of view.tracks){
   t.el.hidden=!!view.max&&t!==view.max;
   t.maximize(view.max===t);
   if(prev&&!t.el.hidden&&!prev.collapsed&&!t.collapsed){
    const a=prev,b=t;
    const grip=split('上下图表分隔线',false,()=>a.el.clientHeight,(height,reset)=>{
     const pair=a.el.offsetHeight+b.el.offsetHeight,min=282;
     const weight=(a.weight||1)+(b.weight||1);
     const ratio=reset ? .5 : clamp(height,min,pair-min)/pair;
     a.weight=ratio*weight;b.weight=(1-ratio)*weight;
     for(const v of [a,b])v.el.style.flexGrow=v.weight;
     schedule()
    },undefined,1,()=>[282,a.el.offsetHeight+b.el.offsetHeight-282]);
    stack.insertBefore(grip,marker);
   }
   stack.insertBefore(t.el,marker);
   if(!t.el.hidden)prev=t;
  }
  if(!showing.length)put(document.querySelector('.dockIndex'),'1');
  schedule();
 }
 let dropping=null;
 function draggable(handle,source){
  inspectorDrag(handle,{
   start(){
    dropping={...source,view};
    handle.classList.add('dragging');
    stack.classList.add('acceptDrop')
   },
   move(e){
    const r=stack.getBoundingClientRect(),y=e.clientY;
    dropping.valid=e.clientX>=r.left&&e.clientX<=r.right&&y>=r.top&&y<=r.bottom;
    marker.hidden=!dropping.valid;
    if(!dropping.valid)return;
    if(y>r.bottom-24)stack.scrollTop+=16;
    if(y<r.top+24)stack.scrollTop-=16;
    const other=view.tracks.filter(t=>t!==source.track&&!t.el.hidden);
    const next=other.find(t=>{const rect=t.el.getBoundingClientRect();return y<rect.top+rect.height/2});
    dropping.before=next;
    const at=next?.el.getBoundingClientRect().top??other.at(-1)?.el.getBoundingClientRect().bottom??y;
    marker.style.top=stack.scrollTop+clamp(at-r.top-2,1,r.height-4)+'px'
   },
   end(e){
    const d=dropping;dropping=null;
    marker.hidden=true;stack.classList.remove('acceptDrop');handle.classList.remove('dragging');
    if(!e||!d?.valid||d.view!==view||!active())return;
    firstClick=null;
    if(d.track){
     if(view.max)return;
     view.tracks.splice(view.tracks.indexOf(d.track),1);
     view.tracks.splice(d.before?view.tracks.indexOf(d.before):view.tracks.length,0,d.track);
     focus(d.track);layout();
    }else insert(d.key,{before:d.before});
   }
  });
 }

 // Explorer previews stay on the last minute, even when the main view is zoomed in.
 const entries=new Map(),previews=[];
 let firstClick=null;
 function hookItem(b,key){
  b.dataset.channel=key;b.title=titleOf(key)+'　单击切换，双击或拖动添加图表';
  b.setAttribute('aria-label',titleOf(key));
  b.onclick=e=>{
   const first=firstClick;firstClick=null;
   if(e.detail===2&&first?.key===key&&first.page===view){
    if(first.opened===view.selected){
     if(!first.previous)return;
     if(first.previous!==first.opened){
      // First click already switched the chart. Restore the previous track for a double click.
      view.tracks.splice(view.tracks.indexOf(first.opened),0,first.previous);
      put(document.querySelector('.dockIndex'),String(view.tracks.indexOf(first.opened)+1));
      view.max=null;layout();redraw();return;
     }
    }
    insert(key);return;
   }
   if(!e.detail||e.shiftKey){insert(key,{replace:!e.shiftKey});return}
   if(e.detail>1)return;
   const state=firstClick={key,page:view,previous:view.selected};
   state.opened=insert(key,{replace:true});
   setTimeout(()=>{if(firstClick===state)firstClick=null},1000);
  };
  draggable(b,{key});entries.set(key,b);
 }
 function channel(key){
  const row=node('div','','channelRow'),b=node('button','','channelItem');
  b.style.setProperty('--channel',colorOf(key));
  b.append(node('i'),node('span',titleOf(key)),node('small','—'));
  hookItem(b,key);
  const add=tool('添加 '+titleOf(key)+' 图表','add',()=>insert(key));
  row.append(b,add);return row;
 }
 for(const [i,s] of sections.entries()){
  const wrap=node('section','','graphGroup');wrap.dataset.category=s.id;
  wrap.style.setProperty('--band',s.tint);
  const top=node('div','','groupHeader');
  const toggle=node('button','','groupToggle');
  toggle.append(icon('next'),node('span',s.title),node('small'));
  const preview=node('button','','groupPreview'),mini=node('canvas');
  const title=node('span','', 'miniHead');
  title.append(node('span',s.hint),node('small','近 60 秒'));
  mini.title='按模块分行，越靠右越新。竖线表示实测事件，越高表示同一位置的事件越多。';
  preview.append(title,mini);
  hookItem(preview,s.id);
  const items=node('div','','channelList');
  items.id='channels-'+s.id;toggle.setAttribute('aria-controls',items.id);
  items.append(...s.keys.map(channel));
  const expand=tool('显示或隐藏缩略图','down',()=>{preview.hidden=!preview.hidden;state()});
  function state(){
   toggle.setAttribute('aria-expanded',String(!items.hidden));
   toggle.title=(items.hidden?'展开':'折叠')+s.title+'中的模块';
   expand.setAttribute('aria-expanded',String(!preview.hidden));
   schedule();
  }
  preview.hidden=i>1;items.hidden=true;
  toggle.onclick=()=>{items.hidden=!items.hidden;state()};
  state();top.append(toggle,expand);wrap.append(top,preview,items);el('channels').append(wrap);
  previews.push({s,mini,preview,items,state,count:toggle.lastChild});
 }
 el('channels').append(channel('all'),channel('rate'));
 el('openOverview').onclick=()=>insert('all');
 el('emptyGraph').append(icon('empty'));
 el('foldExplorer').onclick=()=>{
  const fold=previews.some(p=>!p.items.hidden||!p.preview.hidden);
  for(const p of previews){p.items.hidden=fold;p.preview.hidden=fold;p.state()}
 };
 function drawExplorer(list,now,windowRows){
  if(!explorerVisible)return;
  const byKey=new Map(channels.map(k=>[k,[]]));
  for(const r of list)byKey.get(r.channel).push(r);
  const counts=new Map();
  for(const r of windowRows)counts.set(r.channel,(counts.get(r.channel)||0)+1);
  const tally=(key,n)=>{
   const visible=keysOf(key).reduce((total,k)=>total+(counts.get(k)||0),0);
   return visible<n?visible+'/'+n:n?String(n):'';
  };
  for(const [key,b] of entries){
   const on=view.selected?.key===key;
   if(b.getAttribute('aria-pressed')!==String(on))b.setAttribute('aria-pressed',String(on));
   if(groups.has(key))continue;
   const subset=byKey.get(key)||list,last=subset.at(-1);
   b.classList.toggle('fault',['failed','error','sumfailed'].includes(last?.phase));
   put(b.lastChild,tally(key,subset.length)||'—');
   b.lastChild.title='时间范围内 / 本页保留 · '+(last?'最近 '+when(last.time):triggers[key]||'无采样');
  }
  previews.forEach(({s,preview,mini,count},i)=>{
   const lanes=s.keys.map(k=>[k,byKey.get(k)]);
   const n=lanes.reduce((sum,[,rows])=>sum+rows.length,0);
   put(count,tally(s.id,n));count.title='时间范围内 / 本页保留';
   if(!preview.hidden)plots.preview(mini,lanes,now)
  });
  const fold=previews.some(p=>!p.items.hidden||!p.preview.hidden);
  const b=el('foldExplorer');
  b.ariaLabel=b.title=fold?'折叠全部分类':'展开全部分类';
  if(b.dataset.fold!==String(fold)){b.dataset.fold=String(fold);b.replaceChildren(icon(fold?'fold':'expand'))}
 }
 function showExplorer(on){
  explorerVisible=on;
  document.body.classList.toggle('noExplorer',!on);
  el('explorer').hidden=el('explorerGrip').hidden=!on;schedule();
 }
 el('closeExplorer').onclick=()=>showExplorer(false);
 el('showExplorer').onclick=()=>showExplorer(true);
 function pin(on){
  pinned=on;
  const b=el('pinExplorer');b.setAttribute('aria-pressed',String(pinned));
  b.ariaLabel=b.title=pinned?'取消固定，操作分析区时自动收起':'固定图表资源管理器'
 }
 pin(true);
 el('pinExplorer').onclick=()=>pin(!pinned);
 el('analysisSurface').addEventListener('pointerdown',()=>{if(!pinned&&explorerVisible)showExplorer(false)});
 const sideButtons=Array.from(document.querySelectorAll('[data-tool]'));
 const footButtons=Array.from(document.querySelectorAll('[data-bottom]'));
 const inspector=el('inspectContent'),consoleBox=el('consoleEntries');
 function sizeDock(property,v,reset){
  if(reset)document.documentElement.style.removeProperty(property);
  else document.documentElement.style.setProperty(property,Math.round(v)+'px');
  schedule()
 }
 split('图表资源管理器宽度',true,()=>el('explorer').offsetWidth,
  (v,reset)=>sizeDock('--dock',clamp(v,208,Math.min(540,innerWidth*.35)),reset),el('explorerGrip'),1,
  ()=>[208,Math.min(540,innerWidth*.35)]);
 split('详细信息宽度',true,()=>el('inspectPanel').offsetWidth,
  (v,reset)=>sizeDock('--inspector',clamp(v,195,Math.min(530,innerWidth*.34)),reset),el('inspectGrip'),-1,
  ()=>[195,Math.min(530,innerWidth*.34)]);
 split('底部面板高度',false,()=>el('bottomPane').offsetHeight,
  (v,reset)=>sizeDock('--bottom',clamp(v,90,innerHeight*.45),reset),el('bottomGrip'),-1,()=>[90,innerHeight*.45]);
 function toggleTool(id,force=false){
  view.side=id&&(!force&&id===view.side)?'':id;
  refreshPanels();schedule()
 }
 function toggleBottom(id){
  view.bottom=view.bottom===id?'':id;
  refreshPanels();schedule()
 }
 for(const b of sideButtons)b.onclick=()=>toggleTool(b.dataset.tool);
 for(const b of footButtons)b.onclick=()=>toggleBottom(b.dataset.bottom);
 decorate(el('closeInspect'),'close',()=>toggleTool(''));
 decorate(el('closeBottom'),'close',()=>toggleBottom(''));
 function inspect(t,item){
  focus(t);view.cursor=null;
  t.chosen=item;
  toggleTool('details',true);
  redraw();
 }
 let detailToken=null,consoleToken='';
 function refreshPanels(){
  detailToken=null;consoleToken='';
  for(const b of sideButtons){
   const on=b.dataset.tool===view.side;
   b.setAttribute('aria-expanded',String(on));
   if(on)put(el('inspectTitle'),b.textContent);
  }
  for(const b of footButtons){
   const on=b.dataset.bottom===view.bottom;
   b.setAttribute('aria-expanded',String(on));
   if(on)put(el('bottomTitle'),b.textContent);
  }
  el('inspectGrip').hidden=el('inspectPanel').hidden=!view.side;
  el('bottomPane').hidden=!view.bottom;
  if(view.side==='settings'){
   const group=node('div','','settingsForm');
   const label=node('label','实时窗口'),select=node('select');
   select.append(...[0,10,30,60,300].map(s=>new Option(s?'最近 '+s+' 秒':'全部保留的事件',s)));
   select.value=view.follow;
   select.onchange=()=>{view.follow=Number(select.value);restoreTime()};
   label.append(select);
   const reset=node('button','回到最新');reset.onclick=resumeLatest;
   const layoutButton=node('button','还原面板布局');layoutButton.onclick=()=>command('layout');
   group.append(label,reset,layoutButton,node('h4','时间轴操作'),node('p','拖选时间段可筛选图表下方的事件。单击空白处取消选择。'),
    node('p','时间轴滚轮缩放，图内用 Ctrl + 滚轮。按住 Shift 拖动平移。双击时间轴复位。'),
    node('h4','本机数据'),node('p','每个来源最多保留 1,200 条数值事件。暂停只冻结本页显示。'),
    node('p','不接收聊天正文、凭据、录音或完整向量。'));
   inspector.replaceChildren(group)
  }
 }
 function drawDetails(){
  if(view.side!=='details')return;
  const t=view.selected,r=t?.focus;
  if(detailToken===r)return;
  detailToken=r;
  if(!r){inspector.replaceChildren(node('p','选择一条事件查看详细信息。','emptyText'));return}
  const info=node('dl');
  const field=(key,value)=>info.append(node('dt',key),node('dd',String(value)));
  field('时间',when(r.time));field('事件',labelPhase(r));
  if(r.channel==='llm'){
   field('统计来源','本地执行器 · 会话事件');
   if(r.phase==='submit')field('输入范围','提交文本，含已选上下文');
   if(r.phase==='reply')field('耗时范围','本步骤开始至返回，含执行器等待');
   if(r.group)field('关联回合',r.group);
  }
  field('来源',sourceNames[r.source]);field('PID',r.pid);field('运行',r.run||'—');field('序号',r.seq);
  if(r.group)field('回合',r.group);
  if(r.channel==='bge')field('编码用途',['未分类','记忆检索','记忆写入','意图识别'][r.values.purpose]||(r.values.query?'检索':'未分类'));
  if(r.channel==='affect'&&r.phase==='update'){
   field('信号来源',modalities(r.values).join('＋'));
   if(!(r.values.mask&5))field('正负倾向','仅语音，未测');
   field('说明','表达估计，信号支持度未经校准');
  }
  for(const [k,v] of Object.entries(r.values)){
   if(k==='mask'||k==='valence'&&!(r.values.mask&5))continue;
   if(units[k]&&finite(v))field(units[k],fmt(v))
  }
  if(r.channel==='motion'&&r.values.controls){
   const labels=['头 X','头 Y','头 Z','躯干 X','眼 X','眼 Y','嘴形','眼笑','眉内抬','闭眼量'];
   r.values.controls.forEach((v,i)=>field(labels[i]||'输出 '+(i+1),fmt(v)));
  }
  const heading=node('h4',names[r.channel]+' · '+(t.chosen?'所选事件':'最近事件'));
  const elements=[heading,info];
  if(r.values.scores?.length){
   const scores=node('dl');
   for(const [i,score] of r.values.scores.entries()){
    const base=r.values.base?.[i];
    const label=r.channel==='stage'?actionNames[i]:null;
    scores.append(node('dt',label||'#'+(i+1)),node('dd',fmt(score)+(finite(base)?' / '+fmt(base):'')))
   }
   elements.push(node('h4',r.channel==='stage'?'动作概率':r.values.base?'个人分 / 基础分':'分量得分'),scores)
   if(r.channel==='stage'&&r.values.controls?.length===3){
    const controls=node('dl');
    r.values.controls.forEach((v,i)=>controls.append(node('dt',['强度','预备时间','次动作混合'][i]),node('dd',fmt(v))));
    elements.push(node('h4','动作控制输出'),controls)
   }
  }
  if(t.chosen){
   const follow=node('button','跟随最新事件');follow.id='followLatest';
   follow.onclick=()=>{t.follow();detailToken=null;redraw()};
   elements.push(follow);
  }
  inspector.replaceChildren(...elements)
 }
 function drawConsole(){
  if(!view.bottom)return;
  const isLog=view.bottom==='console';
  const records=isLog?history:clients.map(c=>[processLabel(c),sourceNames[c.source]+' · '+c.run]);
  const token=isLog?history.length+'-'+history[0]?.join('-'):JSON.stringify(records);
  if(token===consoleToken)return;
  consoleToken=token;
  const output=records.map(([a,b])=>{const line=node('div');line.append(node('code',a),node('span',b));return line});
  if(!output.length)output.push(node('p',isLog?'暂无连接变化或异常事件。':'等待本机进程连接。','emptyText'));
  consoleBox.replaceChildren(...output)
 }

 let processKey='';
 function updateSources(connected){
  const b=el('processList');
  // A pinned process disappearing should not make another PID look like its successor.
  const offline=view.filter&&!connected.some(c=>sourceKey(c)===view.filter);
  const key=[view.mode,...connected.map(sourceKey),offline?view.filter:''].join('|');
  if(processKey!==key){
   const choices=connected.map(c=>new Option(processLabel(c)+
    (connected.some(other=>other!==c&&other.pid===c.pid)?' · 连接 '+c.link:''),sourceKey(c)));
   if(offline)choices.push(new Option('所选进程已断开',view.filter));
   b.replaceChildren(new Option(connected.length?'全部在线进程':'全部进程',''),...choices);
   processKey=key
  }
  b.value=view.filter;
  b.hidden=view.mode==='lab'||!offline&&!connected.length;
  el('sourceKind').value=view.mode;
  put(el('freeze'),view.paused?'恢复显示':'暂停显示');
  el('freeze').setAttribute('aria-pressed',String(!!view.paused));
  el('freeze').title=view.paused?'恢复显示最新事件 (F8)':'暂停显示，后台继续接收 (F8)';
 }
 function status(list,connected,windowRows,now){
  const key=view.selected?.key||'all';
  const n=list.length,latest=list.at(-1),modules=new Set(list.map(r=>r.channel));
  const focus=view.selected,keys=keysOf(key),last=list.findLast(r=>keys.includes(r.channel));
  const limited=view.paused||view.range||view.brush||view.follow||view.tracks.some(t=>t.filter||t.hidden.size||t.chosen||t.page||t.sort!=='time'||!t.descending);
  const mode=view.paused?'已暂停':view.brush?'选区':view.range?'固定时间段':view.follow?'近 '+view.follow+' 秒':
   view.mode==='lab'?'单测与实验':!connected&&n?'断开前':'当前范围';
  const label=el('windowState'),age=el('sampleAge');
  put(label,mode+' · '+windowRows.length+' / '+n+' 条');
  label.title='选区或时间窗内 / 来源及进程筛选后保留的事件数，文字筛选仅影响表格';
  label.parentElement.classList.toggle('limited',!!limited);
  const seconds=last?Math.max(0,Math.floor((now-last.time)/1000)):0;
  const elapsed=view.paused?'暂停时':view.mode==='lab'?'实验':!connected?'断开前':seconds<60?seconds+' 秒前':Math.floor(seconds/60)+' 分钟前';
  put(age,last?'最近 '+when(last.time)+' · '+elapsed:'该模块暂无采样');
  age.title=titleOf(key)+' · '+(last?names[last.channel]+' · PID '+last.pid+' · '+age.textContent:'尚未收到事件');
  const message=view.paused?'已暂停显示，后台继续接收':
   view.mode==='lab'?(n?'本机单测与实验 · 非现场':'尚无本机单测或实验事件'):
   warning||(!connected?(view.filter?'所选进程已断开，回到最新可查看在线进程':
     view.mode==='preview'?'等待独立演示进程':clients.length?'演示进程在线，可切换监测来源':'等待 Vivian 接口握手'):
     key==='tiny'?'TinyGPT 只在单测与实验中上报':
     !last?emptyReason(key,list,connected):
     !windowRows.includes(last)?'最新事件在时间范围外':focus?.filter?'事件表已按文字筛选':
     focus?.hidden.size?'部分图例已隐藏':view.range?'固定时间段':seconds>=60?'已连接，暂无新采样':'已连接，跟随最新');
  put(el('connectionNote'),message);el('connectionNote').title=message;
  el('connectionNote').classList.toggle('paused',!!view.paused);
  const lastAgent=list.findLast(r=>r.channel==='agent'&&finite(r.values.output));
  const stats=n?[n+' 条事件',modules.size+' 个模块',...(lastAgent?['输出 '+lastAgent.values.output+' 字']:[]),
   names[latest.channel]+' '+when(latest.time)]:[];
  put(el('liveStats'),stats.join('　│　'));
  const link=el('testOne');
  put(link,specs?.[key]?'进入模型单测':'查看全部单测');
  link.disabled=!data;
 }
 const strip=node('button');strip.id='expressionStrip';strip.hidden=true;
 const stripHead=node('span'),stripValue=node('span'),stripChart=node('canvas');
 stripChart.setAttribute('aria-hidden','true');
 strip.title='打开实时情绪曲线。蓝线为正负倾向，橙线为活跃度。只表示表达信号，不代表实际感受。';
 strip.append(stripHead,stripValue,stripChart);stack.before(strip);
 strip.onclick=()=>insert('affect',{replace:true});
 function drawExpression(visible,range){
  const samples=visible.filter(row=>row.channel==='affect');
  const last=samples.at(-1);
  const hidden=!last||view.mode==='lab';
  if(strip.hidden!==hidden)strip.hidden=hidden;
  if(hidden){
   if(stripHead.textContent){put(stripHead,'');put(stripValue,'');stripChart.width=0}
   return
  }
  const id=sourceKey(last),series=samples.filter(row=>sourceKey(row)===id),v=last.values;
  const multiple=series.length<samples.length;
  put(stripHead,'情绪估计 · '+(multiple?'进程 '+last.pid:modalities(v).join('＋')||'本段结束'));
  const direction=v.mask&5?fmt(v.valence):'未测';
  put(stripValue,last.phase==='stopped'?'信号失效 · 等待新输入':
   '倾向 '+direction+'　活跃 '+fmt(v.arousal));
  strip.setAttribute('aria-label',stripHead.textContent+'，'+stripValue.textContent+'，打开曲线');
  const end=range.end;
  const start=Math.max(range.start,end-12000);
  plots.expression(stripChart,series.filter(r=>r.time>=start),{start,end},true);
 }
 function draw(){
  if(!active())return;
  const connected=(view.paused?.clients||clients).filter(c=>c.source===view.mode);
  const full=view.paused?.items||filtered();
  updateSources(connected);
  const now=view.paused?.time||Date.now(),online=connected.some(c=>!view.filter||sourceKey(c)===view.filter);
  const retained=view.paused?.onlineRows??(online?connectedRows(full,connected):full);
  const pool=online?retained:full;
  const list=(view.filter?pool.filter(r=>sourceKey(r)===view.filter):pool.slice()).sort((a,b)=>a.time-b.time||a.seq-b.seq);
  if(list.length&&view.auto)insert('all');
  const natural=normalRange(list,now,online);
  const shown=new Set();
  for(const t of view.tracks){
   if(t.el.hidden||t.collapsed)continue;
   for(const key of keysOf(t.key))if(!t.hidden.has(key))shown.add(key);
  }
  extent=eventExtent(list.filter(item=>shown.has(item.channel)));
  const singles=view.tracks.some(t=>!t.el.hidden&&!t.collapsed&&t.mode!=='table'&&!t.aggregate);
  const hasLegend=stack.classList.contains('hasSeries')&&el('analysisSurface').clientWidth>=360;
  const range={...(view.range||natural),brush:view.brush,
    marker:view.selected?.chosen?.time,inset:!hasLegend&&(singles||el('analysisSurface').clientWidth<=535)?54:9};
  const {visible,selected:windowRows}=inspectorSignals.inWindow(list,range);
  drawExpression(windowRows,range);
  lastRange=range;
  drawExplorer(list,view.mode==='lab'&&list.length?list.at(-1).time:natural.end,windowRows);
  if(view.tracks.length){
   const historical=view.mode==='lab'||view.paused||view.range||view.brush;
   // 自动跟随时，上一轮的投影不能挂在新一轮检索下面。手动选中仍可回查原始事件。
   const currentMaps=new Set();
   if(!historical&&online&&view.tracks.some(t=>t.key==='memory')){
    for(const c of connected){
     const {mapping}=inspectorSignals.search(pool.filter(r=>sameSource(r,c)));
     if(mapping)currentMaps.add(mapping);
    }
   }
   for(const t of view.tracks){
    const empty=emptyReason(t.key,list,online);
    t.draw(visible,{...range,empty,currentMaps:historical?null:currentMaps},revision);
   }
   el('timeBand').style.marginRight=(stack.offsetWidth-stack.clientWidth)+'px';
   drawTime(range);
  }
  drawDetails();drawConsole();
  status(list,online,windowRows,now);
  lastTick=Math.floor(now/1000);
 }
 function resetTracks(){
  for(const t of view.tracks)t.reset();
  restoreTime();
  draw()
 }
 function activate(next,prev){
  if(next===prev){draw();return}
  if(prev?.id==='monitor')leave();
  view=next.session??=session(next.home);
  view.selected?.focused(true);
  if(view.selected)put(document.querySelector('.dockIndex'),String(view.tracks.indexOf(view.selected)+1));
  refreshPanels();layout();redraw();draw();
  stack.scrollTop=view.scroll;
 }
 function leave(){
  heldSplit?.();
  firstClick=null;
  if(gesture)time.cancel();
  view.cursor=null;
  if(view.tracks[0]?.el.isConnected)view.scroll=stack.scrollTop;
  for(const t of view.tracks)t.el.remove();
  stack.querySelectorAll(':scope > .splitter').forEach(g=>g.remove());
 }
 function command(action){
  switch(action){
   case 'all':insert('all',{replace:true});break;
   case 'freeze':el('freeze').click();break;
   case 'reset':restoreTime();break;
   case 'latest':resumeLatest();break;
   case 'clear':el('clearLive').click();break;
   case 'explorer':showExplorer(!explorerVisible);break;
   case 'details':case 'settings':toggleTool(action);break;
   case 'console':toggleBottom(action);break;
   case 'layout':
    for(const prop of ['--dock','--inspector','--bottom'])sizeDock(prop,0,true);
    view.side='';view.bottom='';view.max=null;pin(true);showExplorer(true);
    previews.forEach((p,i)=>{p.preview.hidden=i>1;p.items.hidden=true;p.state()});
    for(const t of view.tracks){
     t.weight=1;t.el.style.removeProperty('flex-grow');
     t.el.querySelector('.trackBody').style.removeProperty('--chartPct');
     t.expand();
    }
    refreshPanels();layout();break;
  }
 }
 el('processList').onchange=e=>{view.filter=e.target.value;resetTracks()};
 el('sourceKind').onchange=e=>{
  view.mode=e.target.value;view.filter='';view.paused=null;
  resetTracks();
 };
 el('freeze').onclick=()=>{
  const items=filtered();
  view.paused=view.paused?null:{items,onlineRows:connectedRows(items,clients),time:Date.now(),clients:clients.slice()};
  redraw();draw()
 };
 el('clearLive').onclick=()=>{
  discard(view.mode,()=>true);
  if(view.filter&&!clients.some(c=>sourceKey(c)===view.filter))view.filter='';
  if(view.mode==='live'){spaceEpochs.clear();live.clear?.();send('clear_live');live.schedule()}
  resetTracks()
 };
 el('testOne').onclick=()=>{
  const key=view.selected?.key||'all';
  if(specs?.[key])which=key;
  go('models')
 };
 document.addEventListener('keydown',e=>{
  if(e.defaultPrevented||!active()||e.key!=='Escape'||window.inspectorTabs.overlay||document.querySelector('dialog[open]'))return;
  if(heldSplit)heldSplit();
  else if(gesture)time.cancel();
  else if(view.brush){view.brush=null;redraw()}
  else if(view.side)toggleTool('');
  else if(view.bottom)toggleBottom('');
  else if(view.max)maximize(view.max);
 });
 window.addEventListener('blur',()=>heldSplit?.());
 window.addEventListener('resize',()=>{heldSplit?.();schedule()});
 setInterval(()=>{
  if(active()&&!view.paused&&rows[view.mode].length&&clients.some(c=>c.source===view.mode)&&Math.floor(Date.now()/1000)!==lastTick)schedule()
 },500);
 return {draw,take,manual,clearManual,activate,leave,command,drawLive:live.schedule,
  get rows(){return Object.fromEntries(Object.keys(rows).map(k=>[k,filtered(k)]))},
  get selected(){return view.selected?.key||'all'}}
})();
