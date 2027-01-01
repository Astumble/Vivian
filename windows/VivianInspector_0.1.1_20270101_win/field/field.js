'use strict';
// 只接收本机工作台数值。显示位置在每次检索内重新编号，不能当成全局会话 ID。
const VivianField=(()=>{
 const same=(a,b)=>a.source==='live'&&b.source==='live'&&a.pid===b.pid&&a.run===b.run&&
   a.link===b.link&&a.group===b.group&&a.seq<b.seq;
 const stamp=t=>new Date(t).toTimeString().slice(0,8)+'.'+String(t%1000).padStart(3,'0');
 const purpose=v=>v.purpose??(v.query?1:0);
 function buildEncoder(rows,end){
   const v=end.values;
   if(end.channel!=='bge'||end.phase!=='done'||!v.eid||!v.count)return null;
   const parts=rows.filter(r=>r.channel==='bge'&&r.phase==='layer'&&same(r,end)&&
     r.values.eid===v.eid&&r.values.query===v.query&&r.values.opid===v.opid&&purpose(r.values)===purpose(v)).map(r=>r.values);
   if(parts.length!==4||parts.some((x,i)=>x.layer!==i+1||x.tokens!==parts[0].tokens))return null;
   const size=parts[0].tokens,n=Math.min(16,size);
   const groups=Array.from({length:n},(_,i)=>[Math.floor(i*size/n)+1,Math.floor((i+1)*size/n)]);
   const tokens=groups.map((_,i)=>String(i+1));
   const attention=parts.map(p=>Array.from({length:8},(_,head)=>tokens.map((_,i)=>{
     const offset=(head*n+i)*n;
     return p.attn.slice(offset,offset+n).map(x=>x/10000)
   })));
   return {field:true,run_id:end.run,step:end.seq,model:'BGE · '+['未分类','检索','写入','意图识别'][purpose(v)],purpose:purpose(v),groups,stamp:stamp(end.time),
     tokens,size,attention,hidden:parts.map(p=>p.hx.map((x,i)=>[x,p.hy[i]])),cos:parts.map(p=>p.cos),
     ms:v.ms,batch:v.count,query:!!v.query,eid:v.eid,opid:v.opid,metrics:[],next_token_topk:[],lens:[]}
 }
 function buildVector(rows,end){
   const v=end.values;
   if(end.channel!=='search'||end.phase!=='done'||!v.opid||!v.hits||v.fallback)return null;
   const maps=rows.filter(r=>r.channel==='memory'&&r.phase==='done'&&same(r,end)&&r.values.opid===v.opid);
   if(maps.length!==1)return null;
   const m=maps[0].values;
   if(!m.scores?.length||!m.base||m.base.length!==m.scores.length||!m.x1||!m.x0)return null;
   const xyz=(suffix,i)=>['x','y','z'].map(a=>m[a+suffix][i]);
   const nodes=m.scores.map((value,i)=>{
     const pos=xyz('1',i),prev=xyz('0',i);
     return {id:'C'+(i+1),title:'候选 '+(i+1),answer:'匿名候选，内容仅在工作台可见。',cos:value,similarity:m.base[i],
       pos,raw:m.xb?xyz('b',i):null,prev,delta:Math.hypot(...pos.map((x,j)=>x-prev[j]))}
   });
   const hits=[];
   for(const [i,score] of (v.scores||[]).entries()){
     const item=nodes[(v.ranks?.[i]??0)-1],rank=v.positions?.[i];
     if(!item||!rank)continue;
     const fragment=v.fragments?.[v.fragmentPositions?.indexOf(rank)];
     const has=Number.isFinite(fragment);
     const summary='综合分 '+score.toFixed(4)+(has?' · 片段 '+fragment.toFixed(4):'')+' · 个人 '+item.cos.toFixed(4);
     item.answer=summary;
     hits.push({id:item.id,rank,score,summary,routes:{personal:item.cos,whole:item.similarity,...(has?{fragment}:{})}})
   }
   return {field:true,nodes,hits,seq:end.seq,kind:'检索',query:'检索 #'+v.opid+' · 已隐藏原文',time:stamp(end.time),
     target:{pos:[0,0,0],raw:[0,0,0]},updates:m.updates,ms:v.ms,total:v.hits,candidates:m.count,base:!!m.xb,
     missing:v.hits-hits.length,opid:v.opid}
 }
 function buildIndex(rows,end){
   const v=end.values;
   if(end.channel!=='memory'||end.phase!=='indexed'||!v.eid||!v.base?.length)return null;
   const encoded=rows.findLast(r=>same(r,end)&&r.channel==='bge'&&r.phase==='done'&&r.values.eid===v.eid&&
     r.values.query===0&&r.values.count===v.count);
   if(!encoded)return null;
   const nodes=v.base.map((similarity,i)=>({
     id:'F'+(i+1),title:'片段 '+(i+1),answer:'与本轮整体向量的余弦 '+similarity.toFixed(4),
     similarity,raw:[v.xb[i],v.yb[i],v.zb[i]],pos:null,prev:null,delta:null,cos:null
   }));
   return {field:true,indexed:true,kind:'写入',seq:end.seq,time:stamp(end.time),query:'编码 #'+v.eid+' · 本轮写入',
     ms:encoded.values.ms,total:0,candidates:v.count,nodes,hits:[],base:true,target:{raw:[0,0,0]},
     fragments:nodes.map((n,i)=>({id:n.id,rank:i+1,score:n.similarity,routes:{whole:n.similarity},summary:n.answer}))}
 }
 const key=c=>c.pid+'/'+c.run+'/'+c.link;
 // 只保留每个在线连接本次聊天的数值。切换筛选与 PID 均从此处取数。
 function fieldSession(){
   const watermarks=new Map(),epochs=new Map();
   let buffer=[];
   function take(clients,rows){
     const active=new Set(clients.filter(c=>c.source==='live').map(key));
     for(const id of watermarks.keys())if(!active.has(id)){watermarks.delete(id);epochs.delete(id)}
     const latest=new Map(),accepted=[];
     for(const r of rows.filter(r=>r.source==='live'&&active.has(key(r))).sort((a,b)=>a.seq-b.seq)){
       const id=key(r);
       if(!Number.isSafeInteger(r.seq)||r.seq<=(watermarks.get(id)||0))continue;
       watermarks.set(id,r.seq);
       if(r.channel==='agent'&&r.phase==='created')latest.set(id,r.seq);
       if(r.channel==='vector'){
         if(epochs.has(id)&&epochs.get(id)!==r.values.epoch)latest.set(id,r.seq);
         epochs.set(id,r.values.epoch)
       }
       accepted.push(r)
     }
     const keep=r=>active.has(key(r))&&r.seq>=(latest.get(key(r))||0);
     // 与 Relay 的容量对齐。语音高频上报不能挤掉低频编码和其他模型。
     const limits=new Map(),spaces=new Set();
     buffer=buffer.concat(accepted).reverse().filter(r=>{
       if(!keep(r))return false;
       if(r.channel==='vector'){
         if(spaces.has(key(r)))return false;
         spaces.add(key(r));return true
       }
       const bucket=['bge','agent','memory','search'].includes(r.channel)?'core':r.channel;
       const count=(limits.get(bucket)||0)+1;
       limits.set(bucket,count);
       return count<=(bucket==='core'?384:192)
     }).reverse();
     return accepted.filter(keep)
   }
   return {take,rows:()=>buffer}
 }
 return {buildEncoder,buildVector,buildIndex,stamp,purpose,fieldSession,key}
})();
if(typeof module!=='undefined')module.exports=VivianField;

// 数据来自 Inspector 的只读通道。该页面没有授权训练、发消息或写记忆的桥接对象。
function initField(feed){
  document.documentElement.classList.add('fieldMode');
  const q=s=>document.querySelector(s),label=(s,t)=>q(s).textContent=t;
  const {key}=VivianField,session=VivianField.fieldSession();
  const pid=document.createElement('select');
  pid.id='fieldProcess';pid.setAttribute('aria-label','工作台进程');
  q('header nav').after(pid);
  const vectors=document.createElement('select');
  vectors.id='vectorFilter';vectors.setAttribute('aria-label','向量事件种类');
  for(const [value,name] of [['space','实时会话'],['all','写入与检索'],['search','仅检索'],['index','仅写入']])vectors.add(new Option(name,value));
  pid.after(vectors);
  const select=document.createElement('select');
  select.id='encodingFilter';select.setAttribute('aria-label','四视图编码类型');
  for(const [k,v] of [['all','全部编码'],['1','仅查询'],['2','仅写入'],['3','意图识别'],['0','未分类']])select.add(new Option(v,k));
  $('trainActions').prepend(select);
  label('#lensLabel','逐层与末层相似度');
  label('#probeLabel','词元位置');
  label('#nextLabel','所选组的关注分布');
  ['批次耗时','批次大小','观测输入','检索编号'].forEach((v,i)=>document.querySelectorAll('#predict .dataRow span')[i].firstChild.nodeValue=v);
  $('fieldReading').hidden=false;
  $('fieldReading').textContent='本机 BGE 编码 · 不包含远端 LLM 的隐藏状态。每批观测第一段，位置均分为至多 16 组。组内查询取均值，键权重求和。';
  $('prefix').value='';
  $('query').readOnly=true;
  $('query').placeholder='请在 Vivian 工作台查记忆，或发送对话触发检索';
  $('find').textContent='只读现场';
  $('status').textContent='现场 · 只读';
  $('loader').querySelector('p').textContent='对话原文和完整向量不会传入监测器';
  label('.hint','拖动旋转　·　滚轮缩放　·　点击查看匿名候选');
  label('aside .compare .row h3','比较与调整');
  $('note').textContent='现场只读。切到上方「M01 独立实验」可写入、比较和撤销。';
  $('learnDetails').disabled=true;
  // 两个入口复用原来的对话框及关闭按钮，避免初始化训练页时改绑到实验说明。
  function fieldGuide(id,title,paragraphs){
    const dialog=$(id),heading=dialog.querySelector('h2');
    heading.textContent=title;
    dialog.replaceChildren(heading,...paragraphs.map(text=>{
      const p=document.createElement('p');
      p.textContent=text;
      return p;
    }),dialog.querySelector('[data-close]'));
  }
  fieldGuide('guide','工作台现场 · 四视图与训练曲线',[
    '看现场计算，选「四视图」并选择模型。要自己输入文字试算，点「特化模型」打开 M01 独立实验。选择「语义检索」，首行写问题，下面每行写一条候选，至少两条，再点「开始测试」。返回现场请用最上方的来源选择框。',
    '记忆写入会把本轮问答切成片段。每行是同一编号的片段，第一图比较它与整轮平均向量的相似度。只有两个等长向量时，两者与平均方向的夹角相同，分数可以一样。其余三图显示相对整轮中心的三轴偏移，正负仅代表方向。',
    '默认跟随最新一次运算。选择具体模型可固定画面，使用右上角的事件筛选查看当前进程的计算。推理没有训练梯度，未上报的字段留空。新建聊天或断开连接会清空原图。',
    'BGE 四图来自同一次编码。每批只看首段，最多合并为 16 组。远端大模型没有返回内部层数据。',
    '先选编码编号，再切换层和注意力头。点矩阵的一行可查看该组关注的位置。增强弱权重只改变亮度。右下图显示选中组在各层与末层的余弦相似度。',
    '训练曲线只显示工作台上报的回复预测、Live2D 动作、连续动作回归或音色训练。发送对话不会启动这些训练。字符模型样例在「M01 独立实验」中。'
  ]);
  fieldGuide('info','工作台现场 · Vivian 向量',[
    '实时会话来自当前工作台。空间中展示当前版本整轮编码的固定三轴投影，列表按会话列出节点。只有已有编码的轮次才有位置，切换会话、更新索引和重新连接时自动同步。',
    '实时层最多接收 2,048 个会话，显示 1,024 个轮次，优先本轮召回、当前会话及最近写入。输入坐标来自工作台已有的意图编码，只在该功能启用且有真实计算时出现。',
    '检索图最多显示 64 个候选点，连线按本次检索的最终名次绘制。基础向量和个人空间分别投影到固定的三条轴上。图上距离不能替代综合分，综合分也不是概率。',
    '写入图显示实际写入的片段，只能查看基础向量。写入和检索可以分别筛选，原文留在工作台。',
    '现场只读。请在工作台比较或撤销来源，再检索查看变化。回放只查看已收到的帧。'
  ]);
  busy=false;
  let publish,epoch=0,chosen='',current='',list=[],lastSeq=0,trainKey='',trainingName='';
  const bus={field:true,metrics:[],event:{connect:fn=>publish=fn}};
  const trainingOps=new Map();
  const scope=document.createElement('div');
  scope.id='metricScope';
  scope.setAttribute('role','status');
  $('training').append(scope);
  function waitForTraining(){
    scope.replaceChildren();
    const help=document.createElement('div');
    help.className='trainingHelp';
    const text=document.createElement('span');
    text.textContent='等待训练数据。普通聊天只做推理。';
    help.append(text);
    for(const [id,title] of [['layout','查看现场四视图'],['toSpecial','特化模型 · 独立实验']]){
      if(id==='toSpecial'&&typeof feed.openSpecialists!=='function')continue;
      const button=document.createElement('button');
      button.textContent=title;
      button.onclick=()=>$(id).click();
      help.append(button);
    }
    scope.append(help);
  }
  waitForTraining();
  // The live stage reports epochs. Other optimizers report steps. Set the
  // shared captions before initTraining saves them for switching back from motion.
  $('lossChart').closest('.tile').lastElementChild.textContent='青绿为训练，紫色为验证。横轴单位见下方的轮次或步号。';
  $('gradChart').closest('.tile').lastElementChild.textContent='橙色为梯度范数。只有上报裁剪上限时才显示灰线。';
  $('deltaChart').closest('.tile').lastElementChild.textContent='同一次更新前后参数差的范数。';
  $('layerBars').closest('.tile').querySelector('.row small').textContent='当前采样';
  initTraining(bus,()=>{});
  if(typeof feed.openSpecialists==='function'){
    const button=$('toSpecial');
    button.hidden=false;
    button.title='切到 M01 独立实验，输入本轮样本查看四幅图';
    button.onclick=()=>feed.openSpecialists();
  }
  const models=initFieldModels();
  const send=e=>publish(JSON.stringify({epoch,mode:'field',...e}));
  function emptyEncoder(reason){
    epoch++;
    send({reset:true,status:reason,source:chosen?'BGE · 本机':'工作台现场'});
    $('trainStatus').textContent=chosen?'等待采样':'等待连接';
    $('modelName').textContent='BGE · 本机编码';
  }
  // 保留最新事件的空态。历史帧只用于回看，不能充当本次结果。
  let gap=null;
  function emptyVector(reason,reset=false,row=null){
    gap={reason,row};
    if(reset){historyFrames.length=0;index=0;follow=true}
    $('list').classList.remove('liveSpace');
    $('spaceOwner').hidden=true;
    $('spaceOwner').textContent='';
    $('nodeCountLabel').textContent='个节点';
    $('timeline').disabled=false;
    q('.legend span:first-child').hidden=false;
    if(!follow)return;
    stopPlay();
    index=historyFrames.length;
    $('countLabel').textContent=' 条召回';
    $('note').textContent='现场只读。仅展示本次收到的数值。';
    $('answer').title=$('key').title=$('shownQuery').title='';
    $('modeText').textContent='等待投影';
    document.querySelector('aside section:first-child h3').textContent='向量事件';
    document.querySelector('aside section:first-child .row small').textContent='';
    for(const b of document.querySelectorAll('[data-layer]'))b.disabled=true;
    $('paths').disabled=$('focus').disabled=true;
    scene.frame=null;scene.drawn=[];scene.nodes=[];scene.tip.hidden=true;scene.fx.hidden=true;
    $('loader').hidden=false;$('progress').textContent=reason;
    for(const id of ['count','hitCount','latency','vectorFPS','key','answer','historyTitle','updates','shownQuery','eventInfo','frame'])$(id).textContent='—';
    $('query').value='';$('list').textContent=reason;$('topN').textContent='—';
    $('question').textContent='等待本次检索';$('numbers').replaceChildren();$('coords').replaceChildren();
    $('timeline').max=Math.max(0,historyFrames.length-1);
    for(const id of ['pos','neg'])$(id).replaceChildren();
    // 不透明画布 reset 会变黑并丢失高分屏变换。按物理像素涂白，再还原缩放。
    const ctx=scene.ctx;
    ctx.save();
    ctx.resetTransform();
    ctx.fillStyle='#fff';
    ctx.fillRect(0,0,ctx.canvas.width,ctx.canvas.height);
    ctx.restore();
    if(row){
      const v=row.values;
      $('hitCount').textContent=v.hits??'—';
      $('latency').textContent=Number.isFinite(v.ms)?v.ms.toFixed(1):'—';
      $('shownQuery').textContent=VivianField.stamp(row.time)+' · '+reason;
    }
    controls();
  }
  function showVector(frame){
    gap=null;
    addFrame(JSON.stringify(frame))
  }
  $('latest').onclick=()=>{
    if(scene.frame?.space)return;
    stopPlay();follow=true;
    if(gap)emptyVector(gap.reason,false,gap.row);
    else show(historyFrames.length-1)
  };
  // Motion packets can come from older workbenches. Missing measurements stay
  // absent per step, including during an upgrade. A measured zero is valid.
  function motionMetric(v){
    const sample={step:v.steps,train_loss:v.loss,grad:v.grad};
    const norm=x=>Number.isFinite(x)&&x>=0;
    if(norm(v.val))sample.val_loss=v.val;
    if(norm(v.delta))sample.delta=v.delta;
    if(Array.isArray(v.layers)&&v.layers.length===2&&v.layers.every(norm))
      sample.layers=v.layers.slice();
    return sample
  }
  function motionDetail(v,sample){
    const parts=[],missing=[];
    if(Number.isFinite(v.progress))parts.push((v.progress*100).toFixed(1)+'%');
    parts.push('训练为批次均方误差');
    if(sample.val_loss!=null)parts.push('验证为更新后留出集均方误差');
    else missing.push('验证损失');
    if(sample.delta==null)missing.push('参数改变量');
    if(!sample.layers)missing.push('分层梯度');
    parts.push('各范数均含偏置');
    if(missing.length)parts.push('本步缺少'+missing.join('、'));
    return parts.join(' · ')+'。'
  }
  function train(row){
    const v=row.values,motion=row.channel==='motion';
    if(!Number.isSafeInteger(v.opid)||v.opid<1)return;
    if(motion){
      if(row.phase!=='train'||!Number.isSafeInteger(v.steps)||v.steps<1||
         !Number.isFinite(v.loss)||!Number.isFinite(v.grad))return
    }else if(!['stage','predict','voicefit'].includes(row.channel)||!['train','update'].includes(row.phase))return;
    // The motion regressor has its own counter. Inference and affect observations never start curves.
    const lane=motion?'motion':'core',prior=trainingOps.get(lane);
    if(prior&&(v.opid<prior.id||(motion&&v.opid===prior.id&&v.steps<=prior.step)))return;
    trainingOps.set(lane,{id:v.opid,step:v.steps});
    const run=[row.channel,v.opid,v.worker||0,v.chunk||0].join('/');
    if(trainKey!==run){
      trainKey=run;bus.motion=motion;bus.metrics.length=0;
      trainingName={stage:'Live2D 动作',predict:'回复预测',voicefit:'音色训练',motion:'Live2D 连续动作回归'}[row.channel];
    }
    if((motion||row.phase==='update')&&Number.isFinite(v.steps)){
      bus.metrics.push(motion?motionMetric(v):
        {step:v.steps,train_loss:v.loss,val_loss:v.val,grad:v.grad,delta:v.delta,layers:v.layers});
      if(bus.metrics.length>500)bus.metrics.shift();
    }
    const last=bus.metrics.at(-1);
    const detail=motion?motionDetail(v,last):{
      predict:'损失按样本权重计算，每 10 步采一次。梯度与改变量取本步，含输出偏置。',
      stage:'损失和梯度取本轮末批更新前的值。参数改变量取同一次更新，梯度和改变量均含偏置。工作台历史显示该轮 16 批的平均损失。',
      voicefit:({1:'SoVITS 生成器',2:'GPT'}[v.chunk]||'音色训练')+' · 梯度为裁剪前 L2 范数。'
    }[row.channel];
    scope.textContent=trainingName+' · '+VivianField.stamp(row.time)+' · '+
      (last?('第 '+last.step+(row.channel==='stage'?' 轮':' 步')+' · '+bus.metrics.length+' 次采样'):'等待首个训练采样')+
      '　'+detail+' 缺失项显示为 —。';
    $('curves').textContent=trainingName+' · 训练曲线';
    bus.refresh()
  }
  function ingest(rows){
    const space=vectors.value==='space'&&list.findLast(r=>r.channel==='vector');
    for(const r of rows){
      if(key(r)!==chosen||r.seq<=lastSeq)continue;
      lastSeq=r.seq;
      const v=r.values;
      if(r.channel==='vector'){
        if(space&&r.seq===space.seq){gap=null;showLiveSpace(r)}
      }else if(r.channel==='bge'){
        if(select.value!=='all'&&String(VivianField.purpose(v))!==select.value)continue;
        if(r.phase==='start'){
          if(labInspect.state.follow)$('trainStatus').textContent=labInspect.current?'正在编码 · 图示上一帧':'正在编码';
          if(!labInspect.current)$('waitInfo').textContent='正在等待同一次计算的四层数据';
          continue
        }
        if(r.phase==='failed'){emptyEncoder('本次 BGE 编码失败，未生成分层图。');continue}
        if(r.phase!=='done')continue;
        const frame=VivianField.buildEncoder(list,r);
        if(!frame){
          emptyEncoder(v.eid?'本次编码没有收到完整层数据。请查看现场监测中的 BGE 事件。':'工作台只上报了编码耗时。重开新版 Vivian 后再试。');
          continue
        }
        send({frame,status:frame.stamp+' · 已完成',source:'BGE 推理'});
        $('fieldReading').textContent='最新收到编码 #'+v.eid+(frame.purpose===3?
          (v.count>1?' · 初始校准，不生成会话节点。':' · 单句输入。'):'。')+
          '图中批次见下方时间轴。仅展示首段位置编号。第四图显示各层与末层的余弦。';
      }else if(r.channel==='memory'&&['compared','retracted'].includes(r.phase)){
        const message=VivianField.stamp(r.time)+(r.phase==='compared'?' · 已保存比较':' · 已撤销比较')+'。下次检索再核对位移，当前图不变。';
        $('fieldReading').textContent=message;
        $('note').textContent=message;
      }else if(vectors.value!=='space'&&r.channel==='memory'&&r.phase==='indexed'&&vectors.value!=='search'){
        const f=VivianField.buildIndex(list,r);
        if(f)showVector(f);
        else emptyVector('写入与编码批次不完整，无法安全配对',false,r);
      }else if(vectors.value!=='space'&&r.channel==='search'&&vectors.value!=='index'){
        if(r.phase==='start'){
          emptyVector('正在检索，等待工作台终排',false,r);
          continue
        }
        if(r.phase==='failed'){emptyVector('本轮检索失败',false,r);continue}
        if(r.phase!=='done')continue;
        const f=VivianField.buildVector(list,r);
        if(!f){
          const reason=v.noIndex?'尚无可检索的向量索引':v.fallback?'本次使用备用检索，未返回个人向量':!v.hits?'本次检索没有命中':'未收到与本轮对应的匿名投影';
          emptyVector(reason,false,r);
          continue
        }
        showVector(f);
      }else if(r.channel==='agent'){
        const title={sumstart:'请求会话总结',sumfailed:'总结未生成',sumdone:'总结已写入',created:'新建对话 · 尚未计算',
          start:'对话请求已发起',delta:'收到文字',completed:'本轮完成',failed:'对话失败',error:'对话异常',
          tool:'请求工具',approval:'等待审批',result:'工具已返回',cancelled:'本轮已取消',interrupted:'本轮中断'}[r.phase];
        if(title){
          $('fieldReading').textContent=VivianField.stamp(r.time)+' · '+title+(Number.isFinite(v.output)?' · 输出 '+v.output+' 字':'')+'。四图显示下方所选批次的本机 BGE 首段。远端 LLM 未上报层数据。';
        }
      }else if(['stage','predict','voicefit','motion'].includes(r.channel))train(r);
    }
  }
  let liveClients=[],connectionError='';
  function waiting(){
    if(!chosen)return connectionError||'正在探测本机 Vivian 工作台接口';
    const caps=liveClients.find(c=>key(c)===chosen)?.capabilities;
    if(caps&&!caps.includes('vectors'))return '此进程未提供会话向量，仍可查看已上报的计算事件';
    return vectors.value==='space'?'已连接，等待工作台上报当前会话向量':'此类向量事件尚未采样';
  }
  function change(){
    chosen=pid.value;lastSeq=0;trainKey='';trainingName='';trainingOps.clear();bus.motion=false;bus.metrics.length=0;
    waitForTraining();
    $('curves').textContent='训练曲线';
    bus.refresh();
    $('fieldReading').textContent='只读现场 · 每批观测第一段，按位置均分为最多 16 组。仅显示编号和统计量。远端 LLM 未提供隐藏状态。';
    emptyEncoder(chosen?'等待本机 BGE 编码。在工作台发送对话或查记忆。要训练 TinyGPT，请切换到「M01 独立实验」。':'等待 Vivian 工作台连接。打开工作台或在顶部选择「M01 独立实验」。');
    scene.home();scene.selected=null;
    emptyVector(waiting(),true);
    list=session.rows().filter(r=>key(r)===chosen);ingest(list);
    models.update(list,chosen,true);
  }
  pid.onchange=change;
  vectors.onchange=()=>{
    emptyVector(waiting(),true);
    lastSeq=0;ingest(list.filter(r=>['memory','search','vector'].includes(r.channel)));
    lastSeq=list.at(-1)?.seq||0
  };
  select.onchange=()=>{
    emptyEncoder('此类编码尚未采样。');lastSeq=0;ingest(list.filter(r=>r.channel==='bge'));
    lastSeq=list.at(-1)?.seq||0
  };
  feed.batch.connect(text=>{
    const packet=JSON.parse(text);
    const clients=packet.clients.filter(c=>c.source==='live');
    liveClients=clients;connectionError=packet.error||'';
    const options=clients.map(c=>new Option('PID '+c.pid,key(c)));
    for(const [i,c] of clients.entries()){
      options[i].title=[c.version,c.edition==='test'?'被测版':c.edition==='work'?'工作版':'',c.protocol?'接口 v'+c.protocol:''].filter(Boolean).join(' · ');
    }
    const active=new Set(clients.map(key));
    const delta=session.take(clients,packet.rows);
    const signature=clients.map(key).join('|')+'#'+(clients.length?'':connectionError);
    if(current!==signature){
      current=signature;
      pid.replaceChildren(...(options.length?options:[new Option('等待连接','')]));
      pid.disabled=options.length<2;
      if(active.has(chosen))pid.value=chosen;
      else {change();return}
    }
    const prior=list.findLast(r=>r.channel==='vector')?.values.epoch;
    if(delta.some(r=>key(r)===chosen&&((r.channel==='agent'&&r.phase==='created')||
        (r.channel==='vector'&&prior!==undefined&&prior!==r.values.epoch)))){change();return}
    list=session.rows().filter(r=>key(r)===chosen);ingest(delta);
    models.update(list,chosen);
  });
  feed.vectorsRequested?.connect(()=>{
    vectors.value='space';
    vectors.onchange();
    $('toVector').click();
  });
  feed.subscribe()
}
