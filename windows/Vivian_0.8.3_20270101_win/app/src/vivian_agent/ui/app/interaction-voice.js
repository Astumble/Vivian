const labels={running:"训练中",paused:"已暂停",done:"待试听",failed:"失败",cancelled:"已取消",interrupted:"上次中断",cancelling:"取消中"};
const short=id=>id==="base"?"基础版":id?.slice(0,10);
export function studioPage(main,data,u){
  const {section,grid,btn,line,info,input,field,tick,select,area,send,el}=u;
  const s=data.studio,profile=section("角色与 Live2D","音色按项目和角色档案独立保存。使用鲸语中已有的角色编号，默认大肥鱼为 fish。");
  const profiles=select(s.profiles,s.selected),name=input(s.selected),binding=input(data.stage.model||s.binding);
  profile.append(field("当前音色档案",profiles),line(btn("切换档案",()=>send("voice.select",{name:profiles.value},true))),
    line(field("新建或更新档案",name),field("绑定角色编号",binding)),
    line(btn("保存绑定",()=>send("voice.select",{name:name.value,binding:binding.value},true),"ix-main","bind"),
      btn("加载绑定角色",()=>send("voice.load",{},true),"","load-role")),
    info("当前绑定 "+s.binding+" · 使用 "+short(s.active)));
  const temp=section("白藤 · 中文临时音色","仅引用本机日语参考，采用基础模型合成中文。未通过质检会保留文字。请先在语音对话中明确开启扬声器。");
  const choices=select([["baiteng-short","短版 · 4.65 秒"],["baiteng-clean","清理版 · 6.94 秒"],["baiteng-original","原版 · 7.55 秒"]],s.temporary||"baiteng-short");
  const trial=input("这是第十二份文件。"), detail=info("");
  temp.append(info(s.temporary?"当前参考 · "+s.temporary:s.reference?"当前使用已审核参考":"尚未配置参考音"),
    choices,field("中文试听句",trial),line(btn("试听参考原声",()=>send("voice.original",{name:choices.value})),
    btn("合成中文试听",()=>send("speech.say",{version:choices.value,text:trial.value}),"ix-main"),
    btn("采用本次参考",()=>{if(confirm("已试听并同意本项目采用这份临时参考？"))return send("voice.temporary",{name:choices.value,confirm:true},true);}),
    btn("恢复原档案",()=>send("voice.temporary",{name:"",confirm:true},true))),detail);
  main.append(temp);
  const imp=section("导入与切片","将有权使用的 16 位 PCM WAV 放入项目下的 VoiceInbox。单个文件不超过 10 分钟，优先在停顿处切片。");
  const folder=info(""),file=select([]),rights=tick("我有权使用此素材进行合成和训练"),denoise=tick("降噪",true),normalize=tick("调整音量",true);
  folder.style.userSelect="text";file.id="ix-source";
  rights.box.id="ix-rights";
  imp.append(line(btn("刷新收件箱",async()=>{
    const row=await send("voice.inbox");folder.textContent=row.inbox;
    file.replaceChildren(...row.files.map(f=>new Option(f,f)));
    if(!row.files.length)folder.textContent+=" · 暂无 WAV";
  },"","inbox")),folder,file,line(denoise,normalize),rights,
    line(btn("导入并切片",()=>send("voice.import",{filename:file.value,rights:rights.box.checked,denoise:denoise.box.checked,normalize:normalize.box.checked},true),"ix-main","import")));
  const clips=section("切片审核","先设置语言，再本地转录。逐段核对后确认，只有审核过的片段可用于训练。参考声音须为 3–10 秒。");
  const items=el("div","ix-stack");
  clips.append(items);main.append(grid(profile,imp),clips);
  const fields=new Map();
  for(const row of [...s.clips].reverse()){
    const box=section(short(row.id)+" · "+row.seconds+" 秒"+(row.approved?" · 已审核":" · 待审核")+(s.reference===row.id?" · 当前参考":""));
    const lang=select([["zh","中文"],["en","英语"],["ja","日语"]],row.lang),emotion=input(row.emotion),text=area(row.text,2);
    fields.set(row.id,{text,original:row.text});
    const edit=approved=>send("voice.label",{clip:row.id,text:text.value,lang:lang.value,emotion:emotion.value,approved},true);
    box.append(line(field("语言",lang),field("情绪",emotion)),field("校正文本",text),line(
      btn("试听",()=>send("voice.listen",{clip:row.id})),
      btn("本地转录",()=>send("voice.transcribe",{clip:row.id,lang:lang.value})),
      btn("保存待核",()=>edit(false)),btn("审核通过",()=>edit(true),"ix-main","clip-approve-"+row.id),
      btn("设为参考",()=>send("voice.reference",{clip:row.id},true),"","clip-ref-"+row.id)));
    items.append(box);
  }
  if(!s.clips.length)items.append(info("尚未导入切片"));
  return current=>{
    const {rendered:r,predictor:p,playback:b}=current.output;
    detail.textContent=[r?.model?r.at+" · "+r.model+" / "+r.version+" · "+r.reference+" → 中文 · "+r.ms+" ms":"本次尚无合成",
      p?.at?"预测 "+(p.model==="rule"?"规则":p.model)+" · "+p.count+" 个候选":"本次未使用预测",
      b?.at?"上次播放 "+b.at+" · "+b.route+(b.speaker?" · 外放":" · 静音"):""].filter(Boolean).join(" ｜ ");
    for(const row of current.studio.clips){
      const field=fields.get(row.id);
      if(field&&row.text!==field.original&&field.text.value===field.original){
        field.text.value=field.original=row.text;
      }
    }
  };
}

// Draw exactly the loss records returned by the trainer. Stages use independent axes.
function lossPlot(name,stage,values,u){
  const {section,info,el}=u;
  const box=section(name+" 损失"), samples=values.filter(v=>v.stage===stage&&Number.isFinite(v.value));
  box.id="ix-loss-"+stage;
  box.dataset.samples=String(samples.length);
  if(!samples.length){box.append(info("尚未收到该阶段的损失值。"));return box;}
  const nums=samples.map(v=>v.value),min=Math.min(...nums),max=Math.max(...nums),n=nums.length;
  const format=v=>Number(v.toPrecision(5)).toString();
  const color=stage==="sovits"?"#139785":"#6574db";
  const tag=(type,attrs={},text="")=>{
    const node=document.createElementNS("http://www.w3.org/2000/svg",type);
    for(const [k,v] of Object.entries(attrs))node.setAttribute(k,String(v));
    if(text)node.textContent=text;
    return node;
  };
  const legend="最近 "+n+" 个实测值 · 最新 "+format(nums.at(-1));
  const chart=tag("svg",{viewBox:"0 0 336 148",role:"img","aria-label":name+" 损失曲线，"+legend,width:"100%"});
  chart.style.display="block";
  const x=i=>n===1?192:74+i*244/(n-1), y=v=>max===min?63:112-98*(v-min)/(max-min);
  for(const value of new Set([max,(max+min)/2,min])){
    chart.append(tag("line",{x1:74,x2:318,y1:y(value),y2:y(value),stroke:"currentColor",opacity:.14}),
      tag("text",{x:66,y:y(value)+4,fill:"currentColor","text-anchor":"end","font-size":12},format(value)));
  }
  if(n>1)chart.append(tag("polyline",{points:nums.map((v,i)=>x(i)+","+y(v)).join(" "),
    fill:"none",stroke:color,"stroke-width":2.4,"stroke-linejoin":"round"}));
  const points=el("details"),summary=el("summary","","逐条数值"),body=el("pre","ix-code");
  points.append(summary,body);
  body.textContent=samples.map((v,i)=>{
    const label=(i+1)+(v.epoch!=null?" · 第 "+v.epoch+" 轮":"")+(v.step!=null?" · 步 "+v.step:"")+"   "+v.value;
    const dot=tag("circle",{cx:x(i),cy:y(v.value),r:n<18?3.8:1.8,fill:color});
    dot.append(tag("title",{},label));chart.append(dot);
    return label;
  }).join("\n");
  for(const i of new Set([0,Math.floor((n-1)/2),n-1])){
    chart.append(tag("text",{x:x(i),y:136,fill:"currentColor","text-anchor":"middle","font-size":12},String(i+1)));
  }
  box.append(info(legend),chart,info("横轴为本阶段记录顺序，纵轴为损失值。"),points);
  return box;
}

export function trainingPage(main,data,u){
  const {section,grid,btn,line,info,input,field,area,select,result,send,el}=u;
  const s=data.studio;
  const config=section("两段本地训练","使用本档案所有已审核切片。CPU 依次准备数据、训练 SoVITS 音色和 GPT 语义模型。");
  const gpt=input(2,"number"),vits=input(2,"number"),batch=input(1,"number"),meter=el("progress"),status=info(""),loss=result(""),actions=line();
  meter.max=1;
  config.append(info("已审核 "+s.clips.filter(c=>c.approved).length+" 段 · 当前参考 "+(short(s.reference)||"未选")),
    line(field("SoVITS 轮数",vits),field("GPT 轮数",gpt),field("批量",batch)),
    line(btn("开始训练",async()=>{
      if(!confirm("确认使用本档案内全部已审核切片在本机训练？"))return;
      await send("train.start",{gpt_epochs:Number(gpt.value),sovits_epochs:Number(vits.value),batch_size:Number(batch.value)});
    },"ix-main","train")),meter,status,loss,actions,
    info("暂停会等当前小步结束。取消或异常后恢复，会按原审核清单与参数重新训练。"));
  const review=section("版本试听与回退","先选定参考声音，使用相同文本分别试听。新权重不会自动启用。静音时只演练播放流程。");
  const a=select([]),b=select([]),text=area("你好，今天我们一起检查声音。"),versions=info("");
  const play=v=>send("speech.say",{text:text.value,version:v.value});
  review.append(versions,field("对比文字",text),line(field("版本 A",a),btn("试听 A",()=>play(a))),
    line(field("版本 B",b),btn("试听 B",()=>play(b))),
    line(btn("停止试听",()=>send("speech.stop")),btn("批准并启用 B",async()=>{
      if(confirm("已核对 B 的输出并确认切换？"))await send("train.activate",{version:b.value,confirm:true},true);
    },"ix-main"),btn("回退上一版",()=>send("train.activate",{},true))));
  const plots=grid();
  main.append(grid(config,review),plots);
  let versionKey="",actionKey="",plotKey="";
  return current=>{
    const p=current.studio,v=p.versions;
    if(versionKey!==JSON.stringify(v)){
      versionKey=JSON.stringify(v);
      for(const node of [a,b])node.replaceChildren(...v.map(r=>new Option(short(r.id)+(r.approved?" · 已批准":" · 候选"),r.id)));
      a.value=p.active;b.value=v.at(-1).id;
    }
    versions.textContent="使用中 "+short(p.active)+" · 上一版 "+short(p.previous)+" · "+current.output.route;
    const task=p.tasks.filter(t=>t.profile===p.selected).at(-1),r=current.resources;
    meter.value=task?.progress||0;
    status.textContent=task?task.profile+" · "+labels[task.status]+" · "+Math.round(100*task.progress)+"% · "+task.message:"尚未启动训练";
    loss.textContent="系统可用内存 "+r.available+" GB · 可用磁盘 "+r.free+" GB\n"+
      (task?"训练阶段 "+task.stage+" · 下方按阶段显示损失":"训练后显示损失变化");
    const values=task?.losses||[],revision=JSON.stringify([task?.id,values]);
    if(plotKey!==revision){
      plotKey=revision;
      plots.replaceChildren(lossPlot("SoVITS","sovits",values,u),lossPlot("GPT","gpt",values,u));
    }
    if(task&&actionKey!==task.id+task.status){
      actionKey=task.id+task.status;actions.replaceChildren();
      const control=action=>send("train.control",{task:task.id,action});
      if(task.status==="running")actions.append(btn("暂停训练",()=>control("pause")));
      if(["paused","failed","interrupted","cancelled"].includes(task.status))actions.append(btn("恢复训练",()=>control("resume")));
      if(["running","paused"].includes(task.status))actions.append(btn("取消训练",()=>control("cancel"),"ix-danger"));
    }
  };
}

export function qualityPage(main,data,u){
  const {section,grid,btn,line,info,input,field,send,el}=u;
  const thresholds=section("语音入库标准","所有检测都通过后才可人工确认入库。修改阈值后，旧记录需要重新质检。");
  const fields={},mapping={snr:"最低信噪比 dB",clip:"最大削波比",min_db:"最低音量 dB",max_db:"最高音量 dB",
    similarity:"最低声学相似度",speaker:"CAM++ 最低分",pause:"最长停顿秒数"};
  const form=line();
  for(const [k,name] of Object.entries(mapping)){
    const control=fields[k]=input(data.limits[k],"number");control.step="any";form.append(field(name,control));
  }
  thresholds.append(form,line(btn("保存标准",()=>send("settings.set",Object.fromEntries(
    Object.entries(fields).map(([k,v])=>[k,Number(v.value)]))),"ix-main","thresholds")));
  const list=el("div","ix-stack"),count=info("");
  const query=input("", "search"),filter=u.select([["all","全部"],["approved","仅正式"],["pending","仅未批"],["review","仅存疑"]]);
  query.id="ix-search";query.maxLength=200;query.placeholder="输入原文片段";filter.id="ix-filter";
  count.id="ix-match-count";
  const job=info(""),cancel=btn("停止重新生成",()=>send("batch.stop",{task:cancel.dataset.task}),"ix-danger","regen-stop");
  let key="",page=0,revision=0,criteria={query:"",status:"all"},active=false;
  const change=async target=>{
    const id=++revision;
    const result=await send("library.page",{page:target,...criteria});
    if(id===revision){
      if(target&&target*24>=result.total)return change(Math.max(0,Math.ceil(result.total/24)-1));
      page=target;
      show(result.rows,result.total);
    }
  };
  const apply=()=>{
    criteria={query:query.value.trim(),status:filter.value};
    return change(0);
  };
  const find=btn("搜索",apply,"ix-main","find");
  const reset=btn("重置",()=>{query.value="";filter.value="all";return apply();},"","reset-search");
  query.onkeydown=e=>{if(e.key==="Enter"&&!e.isComposing){e.preventDefault();find.click();}};
  filter.onchange=()=>find.click();
  const prev=btn("上一页",()=>change(page-1),"","prev"),next=btn("下一页",()=>change(page+1),"","next");
  const search=section("当前角色的语音","先筛选再分页，每页至多 24 条。重新生成会按原文和表达方式在本机另建候选，原记录保留。");
  search.append(line(field("搜索原文",query),field("审批状态",filter),find,reset),
    line(btn("最新候选",()=>change(0)),prev,count,next),line(job,cancel));
  main.append(thresholds,search,list);
  function show(rows,total){
    prev.hidden=!page;next.hidden=total==null?rows.length<24:total<=(page+1)*24;
    count.textContent="第 "+(page+1)+" 页"+(total==null?"":" · 共 "+total+" 条");
    list.replaceChildren();
    if(!rows.length)list.append(info(criteria.query||criteria.status!=="all"?"没有符合条件的语音。":"尚无候选。可在「语音对话」「预测模型」或「训练与试听」生成。"));
    for(const row of rows){
      const q=row.quality,stage=row.approved?(Object.keys(data.limits).every(k=>q.limits?.[k]===data.limits[k])?
        "已入库":"阈值已变 · 请复查"):({pass:"合格待确认",reject:"已拦截",review:"待复核"}[q.status]);
      const [role,binding,version]=JSON.parse(row.scope);
      const box=section(stage+" · "+role+" / "+short(version)+" · "+row.style,row.text);
      const buttons=line(btn("人工试听",()=>send("library.listen",{item:row.id})),
        btn("重新质检",()=>send("library.check",{item:row.id})),
        btn("重新生成",()=>send("library.regenerate",{item:row.id}),"","regenerate-"+row.id));
      buttons.lastElementChild.disabled=active;
      if(q.status==="pass"&&!row.approved)buttons.append(btn("确认正式入库",async()=>{
        await send("library.approve",{item:row.id,confirm:true});await change(page);
      },"ix-main","approve-"+row.id));
      box.append(info("转录  "+(q.transcript||"缺少证据")+" · "+(q.issues.join("，")||"检测通过")),
        info("音量 "+q.db+" dB · 信噪比 "+q.snr+" dB · 削波 "+q.clip+" · 停顿 "+q.pause+" 秒 · 内容 "+q.content),
        info("声学相似度 "+(q.similarity??"未知")+" · CAM++ "+(q.speaker?.score??"未知")+" · 局部杂音 "+(q.noise_check?.burst_ms??"未知")+" ms"),buttons);
      list.append(box);
    }
  }
  return s=>{
    const b=s.output.batch;
    active=["running","paused","pausing","stopping"].includes(b.status);
    cancel.hidden=!(b.regeneration&&active);
    cancel.dataset.task=b.id;
    const phase={running:"本机重新生成中",stopping:"正在停止",stopped:"已停止",done:"已生成，请检查新候选",failed:"生成失败，请查看日志"};
    job.textContent=b.regeneration?(phase[b.status]||"")+(b.current?" · "+b.current:""):active?"正在批量预制，结束后可重新生成。":"";
    for(const control of list.querySelectorAll('[id^="ix-regenerate-"]'))control.disabled=active;
    const fresh=JSON.stringify([s.library,s.limits,s.studio.selected]);
    if(key===fresh)return;
    key=fresh;
    data.limits=s.limits;
    change(page).catch(e=>u.flash(e.message,true));
  };
}
