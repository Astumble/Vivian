'use strict';
window.createInspectorTracks=function(api){
 const {node,tool,split,plots,colorOf,keysOf,titleOf,names,phases,units,fmt,when}=api;
 const number=Number.isFinite,failed=r=>['failed','error','cancelled'].includes(r.phase);
 const columns=[['time','时间'],['channel','模块'],['phase','事件'],['pid','PID'],['ms','耗时 (ms)'],['values','数值'],['seq','序号']];
 const {actionNames}=api;
 function valueText(r){
  const parts=Object.entries(r.values).filter(([k,v])=>k!=='ms'&&k!=='mask'&&units[k]&&number(v)&&
   !(k==='valence'&&!(r.values.mask&5))).map(([k,v])=>units[k]+' '+fmt(v));
  if(r.channel==='affect'&&r.phase==='update'){
   parts.unshift(api.modalities(r.values).join('＋')+(!(r.values.mask&5)?' · 倾向未测':''))
  }
  if(r.channel==='motion'&&r.phase==='result')parts.unshift(r.values.rendered?'已绘制':'未确认绘制');
  if(r.channel==='capture'){
   const reason=['正常','设备不可用','设备占用','权限被拒绝','启动失败','格式不支持','未收到首帧','采集中断','无人声','未识别到内容','本机识别失败','面捕不可用','设备关闭失败','其他采集错误'];
   parts.unshift(['','听写','对话','面捕'][r.values.mode]+' · '+(reason[r.values.reason]||'原因未上报'));
  }
  if(r.channel==='stage'&&r.phase==='result')parts.unshift((actionNames[r.values.action]||'动作')+(r.values.rendered?' · 已绘制':' · 未确认绘制'));
  if(r.values.scores?.length&&r.phase!=='pulse')parts.push('最高分 '+fmt(Math.max(...r.values.scores)));
  return parts.join('　')||'—';
 }
 function create(key){
  const el=node('section','','analysisTrack');
  el.ariaLabel=titleOf(key);
  el.dataset.channelKey=key;
  el.style.setProperty('--band',api.tint(key));
  const t={key,el,mode:'both',max:false,collapsed:false,filter:'',sort:'time',descending:true,chosen:null,
    camera:{yaw:.55,pitch:-.38,zoom:1},hidden:new Set(),page:0};
  const head=node('div','','trackHead'),caption=node('b',titleOf(key));
  const toggle=tool('折叠图表','down',()=>{
   t.collapsed=!t.collapsed;
   el.classList.toggle('rolled',t.collapsed);
   toggle.setAttribute('aria-expanded',String(!t.collapsed));
   toggle.title=toggle.ariaLabel=t.collapsed?'展开图表':'折叠图表';
   api.layout();
  });
  toggle.classList.add('roll');toggle.setAttribute('aria-expanded','true');
  const title=node('span','','metricTitle'),scale=node('small'),stamp=node('span','','sampleStamp');
  const grip=node('span','','handle');grip.title='拖动标题调整图表顺序';
  head.title='拖动标题调整图表顺序，双击最大化';
  api.draggable(head,{track:t});
  const count=node('span','','rowCount');
  head.append(toggle,caption,grip,title,scale,stamp,node('span','','grow'));
  const search=tool('筛选事件','filter',()=>{
   if(!filterBar.hidden)return clear();
   if(t.mode==='graph')setMode('both');
   else if(t.collapsed)toggle.click();
   filterBar.hidden=false;search.setAttribute('aria-pressed','true');
   input.focus();api.schedule();
  });
  search.setAttribute('aria-pressed','false');
  head.append(search);
  const modeButtons=[];
  function setMode(mode){
   t.mode=mode;el.dataset.display=mode;
   for(const b of modeButtons)b.setAttribute('aria-pressed',String(b.dataset.layout===mode));
   if(t.collapsed)toggle.click();
   else api.layout();
  }
  for(const [mode,label] of [['both','图表和表格'],['graph','仅图表'],['table','仅表格']]){
   const b=tool(label,mode,()=>setMode(mode));
   b.dataset.layout=mode;modeButtons.push(b);head.append(b);
  }
  const max=tool('最大化图表','max',()=>{if(t.collapsed)toggle.click();api.maximize(t)});
  const close=tool('关闭图表','close',()=>api.remove(t));
  head.append(max,close);
  head.ondblclick=e=>{if(!e.target.closest('button'))max.click()};
  const filterBar=node('div','','trackFilter'),input=node('input');
  filterBar.hidden=true;input.type='search';input.placeholder='筛选模块、事件、进程或数值';
  input.ariaLabel='筛选当前图表的事件';
  input.oninput=()=>{t.filter=input.value.trim().toLowerCase();t.page=0;t.chosen=null;api.redraw()};
  function clear(){
   input.value='';input.oninput();filterBar.hidden=true;
   search.setAttribute('aria-pressed','false');search.focus();
  }
  filterBar.append(input,tool('清除并关闭筛选','close',clear));
  input.onkeydown=e=>{if(e.key==='Escape'){e.preventDefault();clear()}};
  const body=node('div','','trackBody'),top=node('div','','trackTop'),series=node('div','','series');
  const primary=node('div','','primaryChart'),canvas=node('canvas'),legend=node('div','','chartFoot');
  canvas.tabIndex=0;canvas.ariaLabel=titleOf(key)+'图表';
  t.cursor=node('i','','timeCursor');t.cursor.hidden=true;t.cursor.setAttribute('aria-hidden','true');
  primary.append(canvas,legend,t.cursor);
  const detail=node('div','','metricPlot'),bar=node('canvas'),subtitle=node('span'),stat=node('small'),barLegend=node('div','','chartFoot');
  const subhead=node('div','','subhead');subhead.append(subtitle,stat);
  detail.append(subhead,bar,barLegend);
  top.append(series,primary,detail);
  const grid=node('div','','eventTable'),labelRow=node('div','','tableColumns'),rows=node('div','','eventRows');
  rows.ariaLabel='实时事件';rows.tabIndex=0;
  const projection=plots.projection(canvas,scale);
  canvas.onpointerdown=e=>{
   if(e.button!==0)return;
   if(t.spatial)projection.down(e);
   else api.time.down(e,t.plot);
  };
  canvas.onpointermove=e=>t.spatial?projection.move(e):api.time.move(e,t.plot);
  canvas.onpointerup=e=>{
   if(t.spatial)return projection.release();
   if(!api.time.up(e))return;
   const box=canvas.getBoundingClientRect();
   const item=plots.nearest(t.plot,e.clientX-box.left,e.clientY-box.top,t.chosen);
   if(item){
    t.reveal=item;
    select(item);
   }
  };
  canvas.onpointercancel=()=>{projection.release();api.time.cancel()};
  canvas.onlostpointercapture=()=>projection.release();
  canvas.onpointerleave=api.time.leave;
  canvas.addEventListener('wheel',e=>{
   if(!t.spatial&&!e.ctrlKey)return;
   e.preventDefault();
   if(t.spatial)projection.wheel(e);
   else api.time.wheel(e,t.plot)
  },{passive:false});
  canvas.ondblclick=()=>t.spatial?projection.reset():api.time.reset();
  const vertical=split('图表与表格的分隔线',false,()=>top.clientHeight,(y,reset)=>{
   // Percentages in the first grid row refer to the whole grid, including its gutter.
   const height=Math.max(1,body.clientHeight);
   const value=reset?50:Math.max(134,Math.min(height-86,y))/height*100;
   body.style.setProperty('--chartPct',value+'%');api.schedule();
  },undefined,1,()=>[134,body.clientHeight-86]);
  for(const [field,label] of columns){
   const b=node('button',label);b.dataset.field=field;b.title='按'+label+'排序';
   b.onclick=()=>{
    t.descending=t.sort===field?!t.descending:field==='time'||field==='seq'||field==='ms';
    t.sort=field;t.page=0;rows.scrollTop=0;api.redraw()
   };
   labelRow.append(b);
  }
  const prev=tool('上一页','back',()=>{t.page--;rows.scrollTop=0;api.redraw()});
  const next=tool('下一页','next',()=>{t.page++;rows.scrollTop=0;api.redraw()});
  const pageLabel=node('span');
  const pagination=node('div','','pageLine');pagination.append(count,node('span','','grow'),prev,pageLabel,next);
  grid.append(labelRow,rows,pagination);body.append(top,vertical,grid);
  el.append(head,filterBar,body);
  el.onpointerdown=()=>api.focus(t);
  el.onfocusin=()=>api.focus(t);
  el.dataset.display='both';modeButtons[0].setAttribute('aria-pressed','true');
  t.focused=active=>{
   el.classList.toggle('is-current',active);
   for(const [id,ref] of Object.entries({traffic:canvas,detailsPlot:bar,lineTitle:title,lineScale:scale,
     currentTitle:subtitle,currentScale:stat,legendLine:legend,legendDetails:barLegend,streamRows:rows,lastStamp:stamp})){
    if(active)ref.id=id;else ref.removeAttribute('id')
   }
  };
  t.expand=()=>{if(t.collapsed)toggle.click()};
  t.maximize=on=>{
   if(t.max!==on)max.replaceChildren(api.icon(on?'restore':'max'));
   t.max=on;max.setAttribute('aria-pressed',String(on));
   max.title=max.ariaLabel=on?'还原图表':'最大化图表';
  };
  t.reset=()=>{t.chosen=t.reveal=null;t.page=0;t.plot=null;rows.scrollTop=0};
  t.discard=()=>{
   t.reset();t.focus=null;tableToken=null;
   table([]);series.replaceChildren();
   for(const c of el.querySelectorAll('canvas'))c.width=c.width;
   stamp.textContent='0 条';
  };
  t.follow=()=>{t.reset();t.sort='time';t.descending=true};
  t.resume=()=>{
   t.follow();t.filter=input.value='';filterBar.hidden=true;
   search.setAttribute('aria-pressed','false');t.hidden.clear();
  };
  const fields=new WeakMap();
  function cells(item){
   if(!fields.has(item))fields.set(item,{time:when(item.time),channel:names[item.channel],phase:api.labelPhase(item),
     pid:item.pid,ms:number(item.values.ms)?fmt(item.values.ms):'—',values:valueText(item),seq:item.seq});
   return fields.get(item)
  }
  function select(item){
   api.focus(t);t.chosen=item;api.inspect(t,item);
  }
  const cachedRows=new WeakMap();
  function eventRow(item){
   let b=cachedRows.get(item);
   if(!b){
    const f=cells(item);
    b=node('button','','eventRow');
    for(const [field] of columns)b.append(node('span',String(f[field])));
    b.style.setProperty('--channel',colorOf(item.channel));
    if(failed(item))b.classList.add('bad');
    b.onclick=()=>select(item);b.title=f.values+' · '+item.run+' / #'+item.seq+(item.group?' · 回合 '+item.group:'');
    cachedRows.set(item,b);
   }
   const active=t.chosen===item;
   b.classList.toggle('picked',active);
   if(b.ariaPressed!==String(active))b.setAttribute('aria-pressed',String(active));
   return b;
  }
  const nothing=node('div','暂无事件记录','rowEmpty');
  let painted=[];
  function table(items){
   let visible=items;
   if(t.filter)visible=visible.filter(row=>Object.values(cells(row)).join(' ').toLowerCase().includes(t.filter));
   const field=t.sort,direction=t.descending?-1:1;
   const value=row=>field==='ms'?row.values.ms:row[field]??cells(row)[field];
   visible=visible.slice().sort((a,b)=>{
    const x=value(a),y=value(b);
    if(x==null||y==null)return x==null?(y==null?0:1):-1;
    if(x===y)return direction*(a.time-b.time||a.seq-b.seq);
    return direction*(x<y?-1:1);
   });
   const pages=Math.max(1,Math.ceil(visible.length/50));
   const target=t.reveal?visible.indexOf(t.reveal):-1;
   if(target>=0)t.page=Math.floor(target/50);
   t.page=Math.min(Math.max(0,t.page),pages-1);
   const start=50*t.page,batch=visible.slice(start,start+50);
   const nextRows=batch.length?batch.map(eventRow):[nothing];
   if(batch.length===0)nothing.textContent=t.filter&&items.length?'文字筛选排除了所有事件，可点“回到最新”':
    t.hidden.size?'有图例被隐藏，可点“回到最新”':t.empty||'此时间段内没有事件';
   if(painted.length!==nextRows.length||nextRows.some((b,i)=>painted[i]!==b)){
    for(const b of painted)if(!nextRows.includes(b))b.remove();
    nextRows.forEach((b,i)=>{if(rows.children[i]!==b)rows.insertBefore(b,rows.children[i]||null)});
    painted=nextRows;
   }
   for(const b of labelRow.children){
    const sort=field===b.dataset.field?(t.descending?'descending':'ascending'):'none';
    if(b.getAttribute('aria-sort')!==sort)b.setAttribute('aria-sort',sort);
   }
   pagination.hidden=pages===1;
   count.textContent=visible.length+' 条事件';
   pageLabel.textContent=(t.page+1)+' / '+pages;prev.disabled=!t.page;next.disabled=t.page+1===pages;
   if(target>=0){
    const selected=nextRows[target-start].getBoundingClientRect(),box=rows.getBoundingClientRect();
    if(selected.top<box.top||selected.bottom>box.bottom)
     rows.scrollTop+=selected.top-box.top-(box.height-selected.height)/2;
   }
   t.reveal=null;
  }

  const aggregate=t.aggregate=keysOf(key).length>1&&key!=='rate';
  top.classList.toggle('multi',aggregate);
  series.onscroll=api.schedule;
  function drawLegend(entries){
   if(!series.childElementCount){
    for(const [k] of entries){
     const b=node('button','');
     b.append(node('i'),node('span',names[k]),node('small'));
     b.style.setProperty('--channel',colorOf(k));b.dataset.series=k;
     b.onclick=()=>{t.hidden.has(k)?t.hidden.delete(k):t.hidden.add(k);t.chosen=null;t.page=0;api.redraw()};
     b.title='显示或隐藏 '+names[k];series.append(b)
    }
   }
   for(let i=0;i<entries.length;i++){
    const [k,a]=entries[i],b=series.children[i];
    const on=String(!t.hidden.has(k));
    if(b.getAttribute('aria-pressed')!==on)b.setAttribute('aria-pressed',on);
    if(b.lastChild.textContent!==String(a.length))b.lastChild.textContent=a.length;
   }
  }
  let lastStats='';
  function drawStats(values,n){
   const rows=[['事件数',n]];
   if(values.length)rows.push(['平均值',fmt(values.reduce((x,y)=>x+y,0)/values.length)],['峰值',fmt(Math.max(...values))]);
   const token=rows.join('|');
   if(token===lastStats)return;
   lastStats=token;
   series.replaceChildren(...rows.map(([label,v])=>{
    const b=node('div',label,'statLine');b.append(node('b',v));return b
   }))
  }
  const visibleMetric=(item,field)=>field!=='ms'||item.phase!=='start';
  function plotData(items,range,entries,focus,inRange){
   const stale=key==='memory'&&focus&&!t.chosen&&range.currentMaps&&!range.currentMaps.has(focus)&&focus.phase==='done';
   const values=stale?{}:focus?.values||{};
   const field=key==='affect'?'arousal':plots.metric(key,items.slice(-75));
   const spatial=key==='memory'&&values.x1?.length>0;
   if(t.spatial&&!spatial)projection.clear();
   t.spatial=spatial;
   canvas.style.cursor=spatial?'grab':'crosshair';
   t.plot=null;
   let bars=[],heading='',captionText='',percent=false;
   if(aggregate||key==='rate'){
    const totals=range.brush?entries.map(([k,events])=>[k,events.filter(r=>r.time>=range.brush[0]&&r.time<=range.brush[1])]):entries;
    const lanes=entries.map(([k,a])=>[k,t.hidden.has(k)?[]:a]);
    const active=totals.filter(([k,a])=>a.length&&!t.hidden.has(k));
    if(aggregate){
     drawLegend(totals);
    title.textContent='按模块和时间';
    scale.textContent=active.length+' 个活动模块';
    legend.textContent='事件分布  /  '+when(range.start)+' – '+when(range.end);
     t.plot=plots.activity(canvas,lanes,range,series.scrollTop);
     if(t.plot?.clusters.length){
      legend.textContent='数字为重叠事件数，重复点击逐条查看 · '+when(range.start)+' – '+when(range.end);
     }
     canvas.title=legend.textContent;
    }else{
     drawStats([],inRange.length);
     title.textContent='事件速率';
     t.plot=plots.rate(canvas,items,range);
     scale.textContent='事件 / 秒';
     legend.textContent='按 '+(t.plot?.binSeconds||1)+' 秒统计　'+when(range.start)+' – '+when(range.end);
    }
    bars=active.map(([k,a])=>[names[k],a.length,null,colorOf(k)]).sort((a,b)=>b[1]-a[1]).slice(0,7);
    heading='模块活动';captionText=(range.brush?'所选时间段':'当前时间段')+' · 事件数'+(active.length>7?'前 7 名':'');
   }else{
    drawStats(inRange.filter(row=>number(row.values[field])&&visibleMetric(row,field)).map(r=>r.values[field]),inRange.length);
    if(key==='affect'){
     title.textContent='情绪估计';
     scale.textContent=values.mask?api.modalities(values).join('＋'):'无当前信号';
     legend.textContent='蓝 · 正负倾向　橙 · 活跃度　缺测处断开';
     canvas.title='表达信号估计，语音强弱不代表正负倾向。选择单一进程可排除其他来源。';
     t.plot=plots.expression(canvas,items,range);
    }else if(spatial){
     title.textContent='本次检索 · 三维投影';
     legend.textContent='拖动旋转 · 滚轮缩放 · 紫色为位移';
     projection.draw(values,t.camera);
    }else if(field){
     const valid=items.filter(row=>number(row.values[field])&&visibleMetric(row,field));
     title.textContent=units[field];
     scale.textContent=valid.length?'峰值 '+fmt(Math.max(...valid.map(r=>r.values[field]))):'';
     legend.textContent=units[field]+' · '+when(range.start)+' – '+when(range.end);
     t.plot=plots.line(canvas,items,field,range,colorOf(key));
    }else{
     title.textContent='事件分布';scale.textContent='';
     legend.textContent=when(range.start)+' – '+when(range.end);
     t.plot=plots.activity(canvas,[[key,items]],{...range,inset:54});
     if(t.plot?.clusters.length)legend.textContent='数字为重叠事件数，重复点击逐条查看';
    }
    if(key==='affect'){
     bars=[['正负倾向',values.mask&5?values.valence:null,null,'#1468b5'],
      ['活跃度',values.arousal,null,'#ad590e'],['信号支持度',values.confidence,null,'#087970']].filter(([,n])=>number(n));
     heading='表达信号估计';captionText=values.mask?'支持度未校准，条长为绝对值':'等待有效信号';
    }else if(key==='motion'&&values.controls?.length){
     const names=['头 X','头 Y','头 Z','躯干 X','眼 X','眼 Y','嘴形','眼笑','眉内抬','闭眼量'];
     bars=values.controls.map((n,i)=>[names[i]||'控制量 '+(i+1),n,null,colorOf(key)]);
     heading='生成控制量';captionText='归一化输出 · 条长为绝对值';
    }else if(values.scores?.length){
     percent=key==='stage'||key==='predict';
     bars=values.scores.slice(0,8).map((v,i)=>[key==='stage'?actionNames[i]:'候选 '+(i+1),v,values.base?.[i],colorOf(key)]);
     if(focus.phase==='pulse'){
      const captions={vad:['h 均方根','c 均方根'],whisper:['平均对数概率','压缩率']};
      bars=values.scores.map((v,i)=>[(captions[key]||['平均绝对值','绝对峰值'])[i],v,null,colorOf(key)]);
     }
     heading=focus.phase==='pulse'?'实测统计量':key==='stage'?'动作概率':key==='memory'&&values.base?'个人与基础相似度':'候选得分';
     captionText=values.base?'条长为绝对值 · 紫线为基础分数':'当前事件';
    }else{
     bars=Object.entries(values).filter(([k,v])=>units[k]&&number(v)&&k!=='worker').slice(0,7).map(([k,v])=>[units[k],v,null,colorOf(key)]);
     heading=stale?'暂无本轮投影':'本次采样';captionText=stale?'可点历史事件回看':focus?when(focus.time)+' · '+(phases[focus.phase]||focus.phase):'等待采样';
    }
   }
   subtitle.textContent=heading;barLegend.textContent=captionText;stat.textContent=bars.length?bars.length+' 项':'';
   plots.bars(bar,bars,percent);
  }
  let tableToken=null;
  t.draw=(allRows,range,revision)=>{
   if(t.el.hidden)return;
   t.empty=range.empty;
   const keys=keysOf(key),groups=new Map(keys.map(k=>[k,[]])),items=[];
   const entries=Array.from(groups.entries());
   for(const r of allRows){
    if(!groups.has(r.channel))continue;
    groups.get(r.channel).push(r);
    if(!t.hidden.has(r.channel))items.push(r);
   }
   const inRange=range.brush?items.filter(r=>r.time>=range.brush[0]&&r.time<=range.brush[1]):items;
   if(t.chosen&&!inRange.includes(t.chosen))t.chosen=null;
   const focus=t.chosen||inRange.at(-1);
   t.focus=focus;
   const stampText=inRange.length+' 条'+(focus?'  ·  '+when(focus.time):'');
   if(stamp.textContent!==stampText)stamp.textContent=stampText;
   if(t.collapsed)return;
   if(t.mode!=='table')plotData(items,range,entries,focus,inRange);
   if(t.mode!=='graph'){
    const token=[revision,inRange.length,inRange[0]?.seq,inRange.at(-1)?.seq,t.sort,t.descending,t.page,t.filter,
      t.chosen?.run,t.chosen?.seq,...t.hidden].join(':');
    if(t.reveal||token!==tableToken){table(inRange);tableToken=token}
   }
  };
  return t;
 }
 return {create,valueText};
};
