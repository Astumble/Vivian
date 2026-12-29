(()=>{
'use strict';
const specs={
 stage:['Live2D 动作','动作选择网络','greet','从当前激活的权重计算八个动作的概率。可换场景，也可选择已有训练目录。'],
 predict:['回复预测','短句分类网络','你好','默认使用内置短句现场训练 200 步，然后预测这句话。可改用已训练的本机权重。'],
 bge:['语义检索','BGE · 中文向量','周报怎么排版？','实时编码一句话，与五条固定的合成候选进行比较。'],
 memory:['个人偏好','M01 · 个人映射','周报怎么排版？','重新建立临时记忆，实际提交一次比较。仅用合成文本，不读取个人对话。'],
 cam:['音色一致性','CAM++','2','把测试音与第 01 条合成参考音做对比。'],
 vad:['语音活动','Silero VAD','1','读取合成音的每个 32 毫秒片段，测量其语音概率。'],
 asr:['中文识别','Paraformer','1','使用本机中文识别。若自动切到备用模型，本轮将报告失败。'],
 whisper:['备用识别','Whisper medium','1','本轮单独启动本机 Whisper，自动识别样本语种并转写。'],
 tts:['语音合成','GPT-SoVITS v2','你好，今天我们来测试语音。','用合成参考音和本机基础权重生成一段新语音。只在主动点播放时发声。'],
 tiny:['训练与续写','M01 · TinyGPT','夜航日志：青松号','从初始参数训练 120 步，再按输入逐字续写。各训练帧可选六层的四个注意力头。']
};
const sceneNames={greet:'打招呼',think:'思考',work:'工作',success:'成功',failure:'失败',comfort:'安慰',idle:'空闲',quiet:'安静'};
const clips=['你好，这是一段离线测试语音','请先打开测试窗口','如果你还没有说完','刚才的内容已经取消','这里有三种模式','收到，我正在检查刚才生成的声音','请稍等一下，等绿色的指示灯亮起','这一轮演示到这里就结束了'];

const descriptions={
 stage:['角色与场景','28 个隐藏单元','8 种动作','3 个控制量'],
 predict:['短句特征','训练梯度','分类概率','拦截判断'],
 bge:['查询词元','四层注意力','隐藏状态','512 维向量'],
 memory:['本轮检索','比较反馈','个人映射','重新排序'],
 cam:['合成测试音','三块门控','卷积特征','音色相似度'],
 vad:['32 毫秒音频','隐藏状态','记忆状态','语音概率'],
 asr:['声学特征','SANM 编码','CIF 对齐','逐位置解码'],
 whisper:['梅尔频谱','编码器输出','解码序列'],
 tts:['合成参考音','GPT 语义预测','SoVITS 声学编码','波形输出'],
 tiny:['本轮训练','六层四头','损失与梯度','逐字生成']
};
const notes={
 stage:'这里只观察动作网络。场景规则可能改变最终播放的动作。',
 predict:'现场训练时每 10 步采样。已选权重直接推理，不会生成训练曲线。',
 bge:'四层张量由一次 ONNX 调用一起返回。帧序号代表层顺序，不代表每层耗时。',
 memory:'从本轮新建的合成记忆中选择第二条为更相关。前后两帧使用相同投影坐标轴。',
 cam:'两帧分别来自测试音和参考音。可切换三个门控块，查看通道在不同时刻的响应。',
 vad:'每 32 毫秒推理一次，首帧、每八帧和末帧记录状态。概率曲线保留每个时间步。',
 asr:'选择不同 SANM 编码层查看时间特征。CIF 权重反映声学帧如何累积为词元。',
 whisper:'运行库公开频谱、编码器最终输出和解码结果，未公开逐层注意力。词元编号不是概率。',
 tts:'每五步记录语义投影头。末帧显示声学编码和声码器输出。投影首选不一定等于采样结果。',
 tiny:'点击图表上方标题切换层和注意力头。时间轴只包含本轮训练及续写时采样的帧。'
};
const path=new URL('specialists.css',document.currentScript.src);
const host=document.createElement('div');
host.id='m01-specialists';document.body.appendChild(host);
const root=host.attachShadow({mode:'open'}),el=id=>root.getElementById(id);
const safe=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c]);
root.innerHTML=`<link rel="stylesheet" href="${safe(path.href)}">
<dialog aria-label="M01 特化模型观察台" id="scope">
<main>
<header><span class="mark">M01</span><h1>特化模型观察台</h1><span id="header-note">本机 CPU · 仅本轮采样</span><span class="push"></span><span id="request"></span><span id="badge"></span><button id="close">返回 ×</button></header>
<section id="controls"><select id="choose" aria-label="选择模型"></select><div class="actions" id="controls2"><span class="muted">本次输入</span><button id="launch">▶ 开始测试</button></div></section>
<section id="body"><aside>
 <div class="info"><small id="tag"></small><h2 id="model"></h2><p id="note"></p></div>
 <div id="metrics"></div>
 <div class="info" id="result"><small>本轮输出</small><div id="answer"></div><div id="dims"></div></div>
</aside>
<div id="grid">${Array.from({length:4},(_,i)=>`<section class="tile"><div class="panelhead"><b>0${i+1}</b><select aria-label="切换第${i+1}个观测量"></select><span class="shape"></span><button title="放大或还原">⤢</button></div><div class="canvas"><canvas></canvas></div><div class="footnote"></div></section>`).join('')}
<div id="wait"><div><div class="pipeline"></div><h2 id="waitTitle"></h2><p id="waitHint"></p></div></div></div></section>
<footer><span id="status"></span><button id="prior">‹</button><input type="range" id="seek" aria-label="查看本次采样" min="0" max="0"><button id="next">›</button><span id="position"></span><button id="latest">跟随最新</button></footer>
<div id="inspect" hidden></div>
</main></dialog>`;
const tiles=[...root.querySelectorAll('.tile')],dialog=el('scope'),choose=el('choose');
let sessions={},currentKey='stage',active='',hooks={},queued=false,drawn=0,drawSeq=null;
const own=()=>sessions[currentKey],now=()=>own()?.frames[own().index];
const text=(id,v)=>{el(id).textContent=v};
const fit=()=>{for(const t of tiles)t.classList.remove('big')};
function schedule(){
 if(!dialog.open||queued)return;
 queued=true;
 requestAnimationFrame(()=>{queued=false;paint()});
}
function options(){
 const prev=currentKey;
 choose.replaceChildren(...Object.entries(specs).map(([k,s])=>{
  const a=sessions[k];
  const state=a?.error?'  !':a?.result?'  ✓':k===active?'  ●':'';
  return new Option(s[0]+state,k);
 }));
 choose.value=prev;
}
function configure(){
 options();fit();drawn=0;
 const k=currentKey,[name,model,initial,description]=specs[k];
 text('tag',name);text('model',model);text('note',notes[k]);
 el('waitHint').textContent=description;
 root.querySelector('.pipeline').innerHTML=descriptions[k].map(s=>`<span>${s}</span>`).join('<i>→</i>');
 el('input')?.remove();
 const pairs=k==='stage'?Object.entries(sceneNames):['cam','vad','asr','whisper'].includes(k)?clips.map((c,i)=>[i+1,`0${i+1} · ${c}`]):null;
 const input=document.createElement(pairs?'select':'input');
 input.id='input';input.setAttribute('aria-label','本轮测试输入');
 if(pairs)input.replaceChildren(...pairs.map(([i,v])=>new Option(v,i)));
 else input.maxLength=k==='tiny'?32:k==='tts'?60:400;
 input.value=hooks.value?.(k)??own()?.value??initial;
 input.oninput=()=>{
  const v=input.value;
  hooks.changed?.(k,v);
  delete sessions[k];options();schedule();
 };
 input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)el('launch').click()};
 el('launch').before(input);
 for(const t of tiles)t.querySelector('select').replaceChildren();
 schedule();
}
function open(k){
 currentKey=active||(specs[k]?k:currentKey);
 if(!dialog.open)dialog.showModal();
 configure();
}
function seek(i,follow=false){
 const a=own();if(!a?.frames.length)return;
 a.index=Math.min(a.frames.length-1,Math.max(0,i));a.follow=follow;
 schedule();
}
function paint(){
 if(!dialog.open)return;
 const s=own(),f=now(),r=s?.result,err=s?.error,isRun=currentKey===active;
 const total=s?.frames.length||0;
 choose.disabled=!!active;
 el('input').disabled=!!active;
 el('launch').disabled=!!active&&!isRun||!active&&hooks.blocked?.(currentKey);
 text('launch',isRun?'停止测试':r?'▶ 再测一次':'▶ 开始测试');
 el('launch').classList.toggle('stop',isRun);
 const uid=s?.uid||'';
 text('request',uid?`${uid}  ·  PID ${s.pid||'…'}`:'');
 el('request').title=uid;
 text('badge',err?'未完成':r?'已完成':isRun?'实测中':'待测试');
 el('badge').classList.toggle('issue',!!err);
 el('wait').hidden=!!f&&!err;
 if(!f||err){
  text('waitTitle',err?'未取得有效的本轮数据':isRun?s.phase||'正在准备测试':'等待本轮测试');
  text('waitHint',err||hooks.blocked?.(currentKey)||specs[currentKey][3]);
 }
 el('metrics').innerHTML=Object.entries(f?.metrics||{}).map(([name,value])=>`<div><small>${safe(name)}</small><strong>${safe(value)}</strong></div>`).join('');
 el('result').hidden=!(r||isRun&&f);
 text('answer',r?.title??s?.phase??'');
 text('dims',r?`计算 ${r.ms} ms · ${r.samples} 帧`:f?`采样 +${f.ms} ms`:'');
 text('status',f?.title||err||s?.phase||'未开始');
 el('status').title=el('status').textContent;
 text('position',`${total?s.index+1:0} / ${total} 帧`);
 el('seek').max=Math.max(total-1,0);
 el('seek').value=s?.index||0;
 el('seek').disabled=total<2;
 el('prior').disabled=!total||s.index===0;el('next').disabled=!total||s.index>=total-1;
 el('latest').classList.toggle('on',!!s?.follow);el('latest').disabled=!total;
 drawn=0;drawSeq=f;
 if(!f||err)return;
 tiles.forEach((t,i)=>{
  const variants=f.panels[i],select=t.querySelector('select'),canvas=t.querySelector('canvas');
  const labels=variants.map(x=>x.name).join('|');
  if(select.dataset.menu!==labels||!select.options.length){
   const last=select.value;
   select.replaceChildren(...variants.map((v,j)=>new Option(v.name,String(j))));
   select.disabled=variants.length<2;select.dataset.menu=labels;
   select.value=+last<variants.length&&last?last:'0';
  }
  const data=variants[+select.value||0];
  const sampled=data.kind==='heat'&&(data.ri.length<data.shape[0]||data.ci.length<data.shape.at(-1));
  t.querySelector('.shape').textContent=data.shape.join(' × ');
  const foot=t.querySelector('.footnote');
  foot.textContent=(sampled?'等距抽样 · ':'')+(data.note||'悬停查看采样值');
  foot.title=foot.textContent;
  t.hit=window.drawM01Panel(canvas,data);
  if(t.hit)drawn++;
 });
}
function begin(k,value){
 active=currentKey=k;
 sessions[k]={value,frames:[],index:0,follow:true,phase:'正在启动新进程'};
 if(dialog.open)configure();
}
function event(k,e){
 const s=sessions[k];if(!s||k!==active)return;
 if(e.uid)s.uid=e.uid;
 if(e.pid)s.pid=e.pid;
 s.phase=e.phase;
 if(e.scope){
  const f=e.scope;
  if(f.uid!==s.uid||f.pid!==s.pid||f.key!==k||f.seq!==s.frames.length+1){fail(k,'采样来源或帧号不匹配');return}
  s.frames.push(f);
  if(s.follow)s.index=s.frames.length-1;
 }
 schedule();
}
function fail(k,reason){
 if(active===k)active='';
 sessions[k]={error:reason,frames:[],index:0};
 options();schedule();
}
function finish(k,result){
 const s=sessions[k];
 if(!s||s.uid!==result.uid||s.pid!==result.pid||s.frames.length!==result.samples){
  fail(k,'本轮结果与采样不匹配');return;
 }
 s.result=result;active='';options();schedule();
}
function clear(k){
 if(k){delete sessions[k];if(k===active)active='';options()}
 else{sessions={};active='';dialog.close()}
 schedule();
}
choose.onchange=()=>{
 currentKey=choose.value;hooks.select?.(currentKey);configure();
};
el('launch').onclick=()=>{
 if(active){hooks.cancel();return}
 const v=el('input').value.trim();
 if(!v){el('input').focus();text('waitHint','请先填入测试输入');return}
 hooks.start(currentKey,v);
};
el('close').onclick=()=>dialog.close();
el('prior').onclick=()=>seek(own().index-1);
el('next').onclick=()=>seek(own().index+1);
el('seek').oninput=e=>seek(+e.target.value);
el('latest').onclick=()=>seek(Infinity,true);
dialog.oncancel=e=>{if(root.querySelector('.big')){e.preventDefault();fit();schedule()}};
const tip=el('inspect');
tiles.forEach(t=>{
 const canvas=t.querySelector('canvas');
 t.querySelector('select').onchange=schedule;
 t.querySelector('button').onclick=()=>{const big=t.classList.contains('big');fit();if(!big)t.classList.add('big');schedule()};
 canvas.onpointermove=e=>{
  const v=t.hit?.(e.offsetX,e.offsetY);
  tip.hidden=!v;if(!v)return;tip.textContent=v;
  tip.style.left=Math.min(innerWidth-tip.offsetWidth-12,e.clientX+14)+'px';
  tip.style.top=Math.min(innerHeight-tip.offsetHeight-12,e.clientY+14)+'px';
 };
 canvas.onpointerleave=()=>{tip.hidden=true};
 new ResizeObserver(schedule).observe(canvas);
});
function connect(bus){
 const values={};
 hooks={start:(k,v)=>bus.test(k,v),cancel:()=>bus.stop(),value:k=>values[k],changed:(k,v)=>values[k]=v};
 bus.message.connect(raw=>{
  const e=JSON.parse(raw);
  if(e.kind==='begin')begin(e.key,e.input);
  if(e.kind==='event')event(e.key,e);
  if(e.kind==='result')finish(e.key,e.data);
  if(e.kind==='failed')fail(e.key,e.reason);
  if(e.kind==='invalidate')clear(e.key);
 });
 document.getElementById('toSpecial').onclick=()=>open(active||currentKey);
 if(new URLSearchParams(location.search).has('specialists'))open();
}
window.M01={open,close:()=>dialog.close(),root,seek,begin,event,finish,fail,clear,connect,redraw:schedule,
 bind:(h)=>hooks=h,specs,clips,sceneNames,get current(){return now()},get visible(){return dialog.open},
 get drawn(){return drawSeq===now()?drawn:0}};
})();
