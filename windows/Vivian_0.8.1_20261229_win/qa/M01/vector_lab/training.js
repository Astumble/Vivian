"use strict";
function initTraining(bus,startVector){
  const state={layer:0,head:0,heads:new Set(),token:0,key:null,boost:true,links:false,
    yaw:.46,pitch:.31,zoom:1,spin:false,stats:false,follow:true};
  const frames=[],byId=id=>document.getElementById(id);
  let current=null,at=0,mode='',epoch=-1,queued=false,layout,playing,training=true,source='',totalCells=0;
  const txt=(id,value)=>byId(id).textContent=value;
  const fmt=(v,n=4)=>Number.isFinite(v)?v.toFixed(n):'—';
  const last=(arr,key)=>arr.findLast(x=>x[key]!=null)?.[key];
  const clear=(id)=>byId(id).replaceChildren();
  const element=(name,cls='',value='')=>{const e=document.createElement(name);e.className=cls;e.textContent=value;return e};
  const cells=f=>f.attention.length?(f.attention.length*f.attention[0].length*f.tokens.length**2):0;
  window.labInspect={state,frames,get current(){return current},get mode(){return mode}};
  function prob(parent,token,value,col,max=1,absolute=false){
    const row=element('div','prob'),bar=element('i');
    bar.style.setProperty('--size',100*value/Math.max(max,.000001)+'%');
    bar.style.setProperty('--bar',col);
    row.append(element('span','',token),bar,element('strong','',absolute?fmt(value):fmt(value*100,1)+'%'));
    row.title=token+'  '+fmt(value,6);parent.append(row)
  }
  function options(id,n,index){
    const el=byId(id);
    if(el.options.length!==n){el.replaceChildren();for(let i=0;i<n;i++)el.add(new Option(i+1,i))}
    el.value=index
  }
  function timeline(){
    byId('steps').max=Math.max(0,frames.length-1);byId('steps').value=at;
    byId('prior').disabled=at<=0;byId('advance').disabled=at>=frames.length-1;
    byId('tail').classList.toggle('active',state.follow);
    txt('stepLabel',frames.length?(at+1)+' / '+frames.length+' 帧':'等待采样')
  }
  function headings(){
    const running=mode==='running'||mode==='generating';
    txt('trainStart',running?'停止任务':mode==='watch'?'停止跟随':'▶　开始训练');
    byId('generate').disabled=mode!=='ready';byId('prefix').disabled=mode!=='ready';
    txt('genNote',mode==='ready'?'本地字符模型 · 最多续写 30 字':running?'模型正在运行，请稍候':'开始训练后，可用训练词表中的汉字续写。');
    txt('sourceInfo',source);byId('sourceInfo').title=source;
  }
  function event(json){
    const e=JSON.parse(json);if(e.epoch<epoch)return;
    epoch=e.epoch;
    if(e.mode)mode=e.mode;if(e.source)source=e.source;if(e.status)txt('trainStatus',e.status);
    if(e.error)msg(e.error);
    if(e.reset||e.replace){
      stop();frames.length=0;totalCells=0;state.follow=true;at=0;current=null;layout=null;
      txt('stepIndex','STEP —');txt('modelName','等待模型');txt('shape','');txt('trainFPS','');
      byId('training').classList.add('waiting');
      document.querySelectorAll('.tile.big').forEach(x=>x.classList.remove('big'));
      timeline()
    }
    if(!current)txt('waitInfo',e.error||e.status||'等待训练采样…');
    if(e.frame){
      const f=e.frame;
      if(frames.length&&(frames.at(-1).run_id!==f.run_id||frames.at(-1).step>f.step)){
        stop();frames.length=0;totalCells=0;state.follow=true
      }
      if(!frames.length){state.token=f.tokens.length-1;state.key=null;state.heads.clear()}
      frames.push(f);totalCells+=cells(f);
      while(frames.length>1&&(frames.length>180||totalCells>3500000)){
        totalCells-=cells(frames.shift());at=Math.max(0,at-1)
      }
      if(!e.batch){
        if(state.follow)jump(frames.length-1);
        else if(current!==frames[at])jump(at);
        else timeline()
      }
    }
    headings()
  }
  function jump(i){
    if(!frames.length)return;
    at=Math.min(frames.length-1,Math.max(0,i));current=frames[at];
    byId('training').classList.remove('waiting');
    const L=current.attention.length,H=current.attention[0]?.length||0,n=current.tokens.length;
    const restoreLayout=byId('layout').disabled&&L;
    byId('layout').disabled=!L;
    byId('training').classList.toggle('metricsOnly',!L);
    txt('modelName',current.model);
    txt('stepIndex','STEP '+current.step+(current.total?' / '+current.total:''));
    for(const [key,id] of [['train_loss','lossN'],['val_loss','valN'],['grad','gradN'],['delta','deltaN']])
      txt(id,fmt(last(current.metrics,key)));
    if(!L){
      txt('shape','仅训练指标');txt('tokensN','');txt('probeText','该记录只包含训练指标。');
      txt('nextTokens','未采集');txt('trainFPS','');
      if(!state.stats)page(true);
      timeline();schedule();return
    }
    state.layer=Math.min(state.layer,L-1);state.head=Math.min(state.head,H-1);
    state.token=current.text?n-1:Math.min(n-1,state.token);state.key=null;
    if(!state.heads.size||Math.max(...state.heads)>=H)state.heads=new Set(Array.from({length:H},(_,i)=>i));
    options('layer',L,state.layer);options('head',H,state.head);
    txt('shape',L+' 层  ×  '+H+' 头');
    txt('tokensN',n+' tokens');txt('after','末尾 · '+viz.visible(current.tokens[n-1]));
    clear('probeText');
    if(current.text&&current.text.length>n)byId('probeText').append(document.createTextNode(current.text.slice(0,-n)));
    current.tokens.forEach((t,i)=>{
      const b=element('span','',t);b.title='位置 '+(i+1);b.onclick=()=>select(i);byId('probeText').append(b)
    });
    clear('nextTokens');
    for(const p of current.next_token_topk)prob(byId('nextTokens'),viz.visible(p.token),p.probability,'#62dcca');
    if(!current.next_token_topk.length)txt('nextTokens','未采集');
    if(restoreLayout)page(false);
    timeline();panels();schedule();go()
  }
  function panels(){
    if(!current?.attention.length)return;
    txt('layerInfo','第 '+(state.layer+1)+' 层 · 第 '+(state.head+1)+' 头');
    clear('lens');
    if(!current.lens.length)byId('lens').append(element('div','empty-state','未采集逐层预测'));
    current.lens.forEach((group,i)=>{
      const row=element('div','logits'),btn=element('button',state.layer===i?'active':'','L '+(i+1));
      btn.onclick=()=>{state.layer=i;byId('layer').value=i;panels();schedule()};
      const bars=element('div');row.append(btn,bars);
      group.slice(0,current.lens.length<=5||byId('predictTile').classList.contains('big')?3:2).forEach((p,k)=>{
        prob(bars,viz.visible(p.token),p.probability,k?'#456d89':'#44bda9')
      });byId('lens').append(row)
    });
    clear('heads');
    current.attention[state.layer].forEach((head,i)=>{
      const b=element('button',state.links?(state.heads.has(i)?'active':''):(state.head===i?'active':''));
      const cv=element('canvas');viz.thumbnail(cv,head,state.boost);
      b.append(cv,element('span','',i+1));b.title='第 '+(i+1)+' 头';
      if(state.links)b.style.borderColor=state.heads.has(i)?viz.palette[i%6]:'#1c2a38';
      b.onclick=()=>{
        if(state.links){
          if(!state.heads.has(i))state.heads.add(i);
          else if(state.heads.size>1)state.heads.delete(i);
          state.head=state.heads.has(i)?i:[...state.heads][0]
        }else state.head=i;
        byId('head').value=state.head;panels();schedule()
      };byId('heads').append(b)
    });
    select(state.token)
  }
  function select(i,j=null){
    if(!current?.attention.length||i<0||i>=current.tokens.length)return;
    state.token=i; state.key=j;
    [...byId('probeText').children].forEach((b,k)=>b.classList.toggle('sel',k===i));
    const a=current.attention[state.layer][state.head][i],t=current.tokens;
    txt('hiddenNote',current.hidden.length?'高亮第 '+(i+1)+' 位「'+viz.visible(t[i])+'」随网络层的变化':'源记录未提供隐藏状态');
    txt('cell',state.links?'点击右侧小图开关各头 · 左列为查询词元':
      (j==null?'行 Query · 列 Key　悬停查看原始权重':(i+1)+'「'+viz.visible(t[i])+'」 → '+(j+1)+'「'+viz.visible(t[j])+'」  '+(a[j]==null?'已屏蔽':fmt(100*a[j],3)+'%')));
    clear('weights');
    a.map((v,k)=>[v,k]).filter(([v])=>v!=null).sort((a,b)=>b[0]-a[0]).slice(0,3).forEach(([v,k])=>{
      prob(byId('weights'),(k+1)+' '+viz.visible(t[k]),v,'#fa8')
    });
    schedule()
  }
  function stats(){
    const ms=current.metrics;
    viz.chart(byId('lossChart'),ms,[['train_loss','#54d8bf'],['val_loss','#b292ff']]);
    viz.chart(byId('gradChart'),ms,[['grad','#f5a467'],['clip','#7a93a9']]);
    viz.chart(byId('deltaChart'),ms,[['delta','#61baff']]);
    txt('lossValue',fmt(last(ms,'train_loss'))+' / '+fmt(last(ms,'val_loss')));
    txt('gradValue',fmt(last(ms,'grad'))+' / '+fmt(last(ms,'clip'),2));txt('deltaValue',fmt(last(ms,'delta')));
    clear('layerBars');const ls=last(ms,'layers')||[];
    if(!ls.length)byId('layerBars').append(element('div','empty-state','未采集分层梯度'));
    ls.forEach((v,i)=>prob(byId('layerBars'),'L '+(i+1),v,'#72dace',Math.max(...ls),true))
  }
  function draw(){
    queued=false;
    if(!training||!current)return;
    if(state.stats)return stats();
    viz.stack(byId('stack'),current,state);layout=viz.matrix(byId('matrix'),current,state);
    viz.hidden(byId('hiddenMap'),current,state)
  }
  function schedule(){if(!queued){queued=true;requestAnimationFrame(draw)}}
  let grab,live=false,prev=0,count=0,mark=0,due=0;
  function spin(t){
    live=false;
    if(!training||state.stats||!current?.attention.length||(!grab&&!state.spin))return;
    if(t<due){
      live=true;requestAnimationFrame(spin);return
    }
    due=Math.max(t-8,due)+8;
    if(state.spin&&!grab)state.yaw+=Math.min(60,t-prev)*.00033;
    prev=t;viz.stack(byId('stack'),current,state);count++;
    if(t-mark>=800){txt('trainFPS',(1000*count/(t-mark)).toFixed(0)+' FPS');mark=t;count=0}
    live=true;requestAnimationFrame(spin)
  }
  function go(){if(!live&&(state.spin||grab)){live=true;mark=prev=performance.now();count=0;requestAnimationFrame(spin)}}
  const stack=byId('stack');
  stack.onpointerdown=e=>{stack.setPointerCapture(e.pointerId);grab=[e.clientX,e.clientY,state.yaw,state.pitch];go()};
  stack.onpointermove=e=>{if(grab){
    state.yaw=grab[2]+(e.clientX-grab[0])*.009;
    state.pitch=Math.max(-.82,Math.min(.82,grab[3]+(e.clientY-grab[1])*.004))
  }};
  stack.onpointerup=stack.onpointercancel=()=>{grab=null;schedule();if(!state.spin)txt('trainFPS','')};
  stack.onwheel=e=>{e.preventDefault();state.zoom=Math.min(3,Math.max(.38,state.zoom*Math.exp(-e.deltaY*.001)));schedule()};
  byId('spin').onclick=()=>{state.spin=!state.spin;txt('spin',state.spin?'暂停':'旋转');txt('trainFPS','');go()};
  byId('matrix').onpointermove=byId('matrix').onclick=e=>{
    if(!layout||!current)return;
    const i=Math.floor((e.offsetY-layout.y)/layout.size),j=Math.floor((e.offsetX-layout.x)/layout.size);
    if(!layout.links&&(j<0||j>=current.tokens.length))return;
    if(state.token!==i||(!layout.links&&state.key!==j))select(i,layout.links?null:j)
  };
  for(const which of ['head','layer'])byId(which).onchange=e=>{
    state[which]=Number(e.target.value);if(which==='head')state.heads.add(state.head);
    panels();schedule()
  };
  byId('boost').onchange=e=>{state.boost=e.target.checked;panels();schedule()};
  byId('connect').onclick=()=>{state.links=!state.links;txt('connect',state.links?'热力矩阵':'多头连线');panels();schedule()};
  function full(tile){
    document.querySelectorAll('.tile.big').forEach(x=>{if(x!==tile)x.classList.remove('big')});
    if(tile)tile.classList.toggle('big');panels();schedule()
  }
  document.querySelectorAll('[data-full]').forEach(b=>b.onclick=()=>full(b.closest('.tile')));
  stack.ondblclick=()=>full(byId('stackTile'));
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&document.querySelector('.tile.big'))full(null)});
  function page(charts){
    state.stats=charts;full(null);
    byId('statsPage').hidden=!charts;document.querySelector('.board .quad').hidden=charts;
    byId('layout').classList.toggle('active',!charts);byId('curves').classList.toggle('active',charts);
    schedule();go()
  }
  byId('curves').onclick=()=>page(true);byId('layout').onclick=()=>page(false);
  byId('trainStart').onclick=()=>bus.command(['running','generating','watch'].includes(mode)?'stop':'train');
  byId('demo').onclick=()=>bus.command('demo');byId('loadTrace').onclick=()=>bus.command('file');
  byId('trainHelp').onclick=()=>byId('guide').showModal();
  byId('temperature').oninput=e=>txt('tempLabel','温度 '+Number(e.target.value)/10);
  byId('gen').onsubmit=e=>{
    e.preventDefault();if(mode!=='ready')return;
    stop();state.follow=true;
    bus.generate(byId('prefix').value,Number(byId('temperature').value)/10)
  };
  function stop(){clearInterval(playing);playing=null;txt('runPlayback','播放')}
  function back(i){stop();state.follow=false;jump(i)}
  byId('steps').oninput=e=>back(Number(e.target.value));
  byId('prior').onclick=()=>back(at-1);byId('advance').onclick=()=>back(at+1);
  byId('tail').onclick=()=>{stop();state.follow=true;jump(frames.length-1)};
  byId('runPlayback').onclick=()=>{
    if(playing)return stop();if(frames.length<2)return;
    back(at===frames.length-1?0:at);txt('runPlayback','暂停');
    playing=setInterval(()=>{if(at===frames.length-1)stop();else jump(at+1)},frames.length<=10?1050:300)
  };
  const resize=new ResizeObserver(schedule);document.querySelectorAll('.graph').forEach(g=>resize.observe(g));
  let started=false;
  function switchTab(toTrain){
    training=toTrain;scene.suspended=toTrain;scene.rates=[];
    document.body.classList.toggle('training',training);
    byId('toTrain').classList.toggle('active',training);byId('toVector').classList.toggle('active',!training);
    if(training){stopCycle();stopPlay();schedule();go()}
    else {stop();if(!started){started=true;startVector()}}
  }
  byId('toTrain').onclick=()=>switchTab(true);byId('toVector').onclick=()=>switchTab(false);
  byId('learnDetails').onclick=()=>{
    const steps=scene.frame?.learning||[];
    const table=element('table');const tr=table.insertRow();
    for(const key of ['回放步','更新前损失','更新后损失','梯度范数','参数改变量'])tr.append(element('th','',key));
    steps.forEach((v,i)=>{
      const row=table.insertRow();
      for(const x of [i+1,fmt(v.loss),fmt(v.remaining),fmt(v.grad),fmt(v.delta)])row.insertCell().textContent=x
    });
    byId('learnData').replaceChildren(steps.length?table:element('p','','当前帧没有有效比较。选择两个来源并提交比较后再看。'));
    byId('learning').showModal()
  };
  bus.event.connect(event);
  if(new URLSearchParams(location.search).has('specialists')){
    event(JSON.stringify({epoch:0,mode:'stopped',status:'等待训练',source:'本机 CPU',reset:true}));
  }else bus.command('demo');
  switchTab(!new URLSearchParams(location.search).has('vector'));
}
