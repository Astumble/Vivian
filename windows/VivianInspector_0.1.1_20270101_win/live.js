'use strict';
// 仅处理同一连接、同一进程按接收顺序排列的数值事件。投影与最终排名各用自己的序号。
const inspectorSignals=(()=>{
 const sourceKey=c=>[c.source,c.pid,c.run,c.link].join('/');
 function processLabel(client){
  const prefix=client.edition==='work'?'工作版 · ':client.edition==='test'?'被测版 · ':'';
  return prefix+(client.version?client.version+' · ':'')+'PID '+client.pid
 }
 function connectedRows(list,members){
  const current=new Set(members.map(sourceKey));
  return list.filter(r=>current.has(sourceKey(r)));
 }
 function vectorState(){
  const latest=new Map();
  let clients=[];
  function take(e){
   if(e.clients){
    clients=e.clients.filter(c=>c.source==='live');
    const active=new Set(clients.map(sourceKey));
    for(const id of latest.keys())if(!active.has(id))latest.delete(id)
   }
   for(const row of connectedRows(e.rows||[],clients)){
    const id=sourceKey(row),old=latest.get(id);
    if(row.seq<=(old?.seq||0))continue;
    if(row.channel==='agent'&&row.phase==='created'){
      latest.set(id,{seq:row.seq,floor:row.seq});continue
    }
    if(row.channel!=='vector'||row.phase!=='snapshot')continue;
    const switched=old?.values&&row.values.epoch!==old.values.epoch;
    latest.set(id,{seq:row.seq,floor:switched?row.seq:(old?.floor||0),values:row.values})
   }
  }
  return {take,clear:()=>latest.clear(),get:id=>latest.get(id)}
 }
 function inWindow(list,range){
  const visible=list.filter(r=>r.time>=range.start&&r.time<=range.end);
  const selected=range.brush?visible.filter(r=>r.time>=range.brush[0]&&r.time<=range.brush[1]):visible;
  return {visible,selected};
 }
 function newestOperation(events){
  // 编号按开始顺序递增。即使开始包丢失，也不能接回上一轮。
  const newest=events.reduce((max,r)=>Math.max(max,r.values.opid||0),0);
  return newest?events.filter(r=>r.values.opid===newest):events;
 }
 function search(rows){
  const events=newestOperation(rows.filter(r=>r.channel==='search'||r.channel==='memory'));
  const start=events.findLastIndex(r=>r.channel==='search'&&r.phase==='start');
  const latest=events.findLast(r=>r.channel==='search');
  if(!latest)return {};
  const first=start<0?latest:events[start],id=first.values.opid;
  const batch=events.slice(Math.max(0,start)).filter(r=>r.values.opid===id&&r.group===first.group);
  const end=batch.findLastIndex(r=>r.channel==='search');
  const result=batch[end];
  if(!result||result.phase!=='done'||!result.values.hits||result.values.fallback)return {result};
  // 老工作台没有操作编号。只接受有完整起止、无交叠的单次检索。
  if(id==null){
   const previous=events.slice(0,start).findLast(r=>r.channel==='search');
   if(start<0||previous?.phase==='start'||batch.filter(r=>r.channel==='search').length!==2)return {result};
  }
  const maps=batch.slice(0,end).filter(r=>r.channel==='memory'&&r.phase==='done');
  return {result,mapping:maps.length===1?maps[0]:null};
 }
 const trainingChannels=['voicefit','stage','predict'];
 function training(rows,selected){
  // 动作推理和回复排序也有 done，不能把推理的耗时或候选概率接到训练曲线上。
  const fitting=new Set();
  const events=rows.filter(r=>{
   if(!trainingChannels.includes(r.channel))return false;
   const id=[r.run,r.link,r.channel,r.values.opid].join('/');
   if(['train','update'].includes(r.phase))fitting.add(id);
   return r.channel==='voicefit'||fitting.has(id);
  });
  const channel=selected||events.at(-1)?.channel;
  const same=newestOperation(events.filter(r=>r.channel===channel));
  const start=same.findLastIndex(r=>r.phase==='train');
  const session=same.slice(Math.max(0,start));
  return {channel,latest:session.at(-1),samples:session.filter(r=>r.phase==='update')};
 }
 return {connectedRows,inWindow,search,training,sourceKey,vectorState,processLabel};
})();
if(typeof module!=='undefined')module.exports=inspectorSignals;

function createInspectorLive({el,node,put,plots,when,fmt,names,phases,units,snapshot}){
 const source=el('signalProcess'),channel=el('trainSource'),field=el('trainField');
 const space=el('mappingPlot'),count=el('projectionCount'),projection=plots.projection(space,count);
 const camera={yaw:.55,pitch:-.38,zoom:1};
 const valid=Number.isFinite;
 const vectors=inspectorSignals.vectorState();
 let lastSource='',lastProcess='',fields='',queued=0;
 const active=()=>document.body.dataset.panel==='labSpace'&&el('experimentBar').hidden;
 function schedule(){
  if(active()&&!queued)queued=requestAnimationFrame(()=>{queued=0;if(active())draw()});
 }
 for(const select of [source,channel,field])select.onchange=schedule;
 window.addEventListener('resize',schedule);
 space.onpointerdown=e=>{if(e.button===0)projection.down(e)};
 space.onpointermove=projection.move;
 space.onpointerup=space.onpointercancel=space.onlostpointercapture=projection.release;
 space.ondblclick=projection.reset;
 space.addEventListener('wheel',e=>{e.preventDefault();projection.wheel(e)},{passive:false});
 function empty(id,message){
  const canvas=el(id+'Plot'),overlay=el(id+'Empty');
  if(message&&overlay.textContent!==message)overlay.replaceChildren(node('span',message));
  canvas.hidden=!!message;overlay.hidden=!message;
  if(message)canvas.getContext('2d').clearRect(0,0,canvas.width,canvas.height);
 }
 function drawTraining(list,offline){
  const model=inspectorSignals.training(list,channel.value);
  const {latest,samples}=model;
  const labels={...units,score:'目标平均概率',progress:'进度 (%)'};
  const keys=['loss','grad','score','progress','steps'].filter(k=>samples.some(r=>valid(r.values[k])));
  const token=[model.channel,...keys].join('|');
  if(fields!==token){
   const selected=field.value;
   field.replaceChildren(...(keys.length?keys.map(k=>new Option(labels[k],k)):[new Option('等待指标','')]));
   field.disabled=!keys.length;
   if(keys.includes(selected))field.value=selected;
   fields=token;
  }
  const key=field.value;
  const phase={train:'开始计算',update:'最近更新',done:'计算结束',failed:'计算异常'};
  const label=model.channel?names[model.channel]+' · ':'';
  put(el('trainStatus'),offline||(latest?label+(phase[latest.phase]||phases[latest.phase])+' '+when(latest.time):'暂无训练事件'));
  const readout=el('trainValues');
  const last=samples.at(-1)?.values||{};
  const metrics=[['步骤',last.steps],['损失',last.loss],['梯度范数',last.grad],
   model.channel==='predict'?['目标平均概率',last.score]:['进度',valid(last.progress)?fmt(last.progress*100)+'%':null]];
  readout.replaceChildren(...metrics.flatMap(([k,v])=>[node('dt',k),node('dd',valid(v)?fmt(v):v??'—')]));
  const points=samples.filter(r=>valid(r.values[key]));
  // 不跨音色子进程连接两套模型的损失或步数。
  const worker=key!=='progress'&&model.channel==='voicefit'?last.worker:null;
  const curve=(worker?points.filter(r=>r.values.worker===worker):points)
   .map(r=>key==='progress'?{...r,values:{progress:r.values.progress*100}}:r).sort((a,b)=>a.time-b.time);
  const notice=offline?'暂无训练数据':(!latest?'等待'+(model.channel?names[model.channel]:'工作台训练')+'上报':
   !curve.length?'本次计算尚无该指标':'');
  empty('train',notice);
  if(!curve.length){
   put(el('trainCaption'),'支持音色训练、Live2D 动作和回复预测 · 推理不计入训练');
   return;
  }
  const a=curve[0].time,b=curve.at(-1).time,pad=a===b?500:0;
  plots.line(el('trainPlot'),curve,key,{start:a-pad,end:b+pad},'#116bb7');
  put(el('trainCaption'),labels[key]+' · '+curve.length+' 个采样 · '+when(a)+' – '+when(b)+(worker?' · PID '+worker:''));
 }
 function drawVector(list,offline){
  const current=vectors.get(source.value),state=current?.values;
  if(current)list=list.filter(r=>r.seq>=current.floor);
  const operations=state?list.filter(r=>state.state>=3&&state.state<=7&&r.values.opid===state.opid):list;
  const {mapping,result}=inspectorSignals.search(operations);
  const bge=list.findLast(r=>r.channel==='bge');
  const v=bge?.values;
  put(el('encodeState'),!bge?'BGE · 暂无编码':'BGE '+(v.dimension?v.dimension+' 维 · ':'')+
   (bge.phase==='done'&&valid(v.ms)?fmt(v.ms)+' ms':phases[bge.phase])+' · '+when(bge.time));
  const values=result?.values||{},hits=values.hits,done=result?.phase==='done';
  const pending=offline?'暂无检索数据':(!result?'等待工作台检索':!done?(result.phase==='start'?'正在检索':'检索未完成'):
   hits===0?'本次检索无命中':'');
  const fallback=values.fallback?'回退检索':'检索';
  const caption=state?(state.state===8?'索引暂不可读':
    (state.active?'会话 '+state.active:'未选会话')+' · '+state.chats.length+' 个会话 · '+
    state.nodes.filter(n=>n.length===8).length+' 个已编码节点'):'';
  put(el('searchState'),[caption,result?fallback+' · '+phases[result.phase]+' '+when(result.time):''].filter(Boolean).join(' · '));
  const coords=mapping?.values;
  const mapNote=offline?'暂无个人投影':pending||(values.fallback?'已回退，本次无个人投影':
    !coords?.x1?.length?'本次未收到可关联的三维投影':'');
  empty('mapping',mapNote);
  if(mapNote){
   projection.clear();put(count,'');
  }else projection.draw(coords,camera);
  put(el('mappingCaption'),mapNote?'只绘制当前检索的个人候选':
   '查询点为橙色 · 紫线为位移 · 梯度步 '+(coords.updates??'—')+' · 拖动旋转');
  const scores=done&&hits>0?values.scores?.slice(0,hits)||[]:[];
  const note=pending||(!scores.length?'本次未上报得分':'');
  empty('hit',note);
  put(el('hitCount'),done&&valid(hits)?hits+' 条命中'+(valid(values.ms)?' · '+fmt(values.ms)+' ms':''):'');
  if(!note)plots.bars(el('hitPlot'),scores.slice(0,8).map((x,i)=>['第 '+(i+1)+' 名',x,null,'#137867']));
  put(el('hitCaption'),(scores.length?'显示前 '+Math.min(8,scores.length)+' 名 · ':'')+'与个人投影编号相互独立');
 }
 function draw(){
  const {clients,rows,warning}=snapshot();
  const token=clients.map(inspectorSignals.sourceKey).join('|')+'#';
  if(lastSource!==token){
   const previous=source.value;
   source.replaceChildren(...(clients.length?clients.map(c=>new Option(inspectorSignals.processLabel(c),inspectorSignals.sourceKey(c))):[new Option('无在线进程','')]));
   if(clients.some(c=>inspectorSignals.sourceKey(c)===previous))source.value=previous;
   source.disabled=clients.length<2;lastSource=token;
  }
  if(lastProcess!==source.value){
   Object.assign(camera,{yaw:.55,pitch:-.38,zoom:1});projection.release();
   lastProcess=source.value;
  }
  const list=rows.filter(r=>inspectorSignals.sourceKey(r)===source.value);
  const offline=source.value?'':(warning||'等待 Vivian 连接');
  const last=list.at(-1);
  put(el('signalStatus'),offline||(last?'已连接 · 最近事件 '+names[last.channel]+' '+when(last.time):'已连接 · 等待数值事件'));
  drawTraining(list,offline);
  drawVector(list,offline);
 }
 return {schedule,take:vectors.take,clear:vectors.clear};
}
