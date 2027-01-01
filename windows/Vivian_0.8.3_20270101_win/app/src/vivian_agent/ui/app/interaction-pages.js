const routes={idle:"待机",local:"本地生成",library:"正式语音库",forecast:"预生成命中",cloud:"已授权云语音",text:"文字回退",audition:"试听",stopped:"已停止"};
const actions={silent:"保持安静",listen:"倾听",brief:"简短回应",deep:"详细回应",gesture:"只做动作",delay:"延迟",proactive:"主动交流",interrupt:"插话",pause:"暂停",cancel:"取消",resume:"继续"};
const modes={off:"已关麦",ptt:"按住说话",wake:"本地唤醒",duplex:"连续全双工"};
export function homePage(main,data,u){
  const {section,grid,btn,line,info,result,send,navigate}=u;
  const overview=section("当前项目","音色、语音库和学习记录按项目保存。关闭交互会释放设备、撤销窗口权限并停止训练。");
  const stats=result(""),activity=info(""),last=info(""),health=info("");
  stats.id="ix-stats";
  overview.append(stats,activity,last,line(btn("检查本地依赖",async()=>{
    const row=await send("doctor");
    health.textContent=row.diagnosis.available?"CPU 运行库、模型与工具文件齐全":row.diagnosis.issues.join(" · ");
  },"ix-main","doctor"),btn("查看交流偏好",()=>navigate(7))),health);
  const links=section("常用操作","先用独立练习窗口熟悉授权。正式音色需要你导入有权使用的 WAV 并审核。");
  links.append(line(btn("桌面授权",()=>navigate(1)),btn("语音对话",()=>navigate(2)),btn("管理音色",()=>navigate(3))),
    line(btn("训练与试听",()=>navigate(4)),btn("检查语音",()=>navigate(5)),btn("训练预测",()=>navigate(6))));
  const log=section("运行记录","最新记录在前。关闭交互后可重新启动以恢复本地服务。"),logs=result("");
  log.append(logs);main.append(grid(overview,links),log);
  return s=>{
    const r=s.resources;
    stats.textContent="角色绑定  "+s.studio.binding+"   ·   音色  "+s.studio.selected+
      "\n舞台  "+(s.stage.ready?"已连接":"未连接")+"   ·   动作  "+(s.stage.motion_remaining_ms?s.stage.action||"进行中":"待机")+
      "\n动作剩余  "+(s.stage.motion_remaining_ms||0)+" ms   ·   口型剩余  "+(s.stage.mouth_remaining_ms||0)+" ms"+
      "\n输入  "+({dictate:"听写",live:"实时对话"}[s.input.mode]||modes[s.input.mode])+"   ·   输出  "+routes[s.output.route]+
      "\n宿主内存  "+r.rss+" MB   ·   可用内存  "+r.available+" GB"+
      "\nCPU 累计  "+r.cpu_seconds+" 秒   ·   可用磁盘  "+r.free+" GB"+
      "\n推理进程  "+(r.tts?"合成已加载":"合成待机")+"   ·   "+(r.asr?"识别已加载":"识别待机");
    activity.textContent=(s.decision.action?actions[s.decision.action]+" · "+s.decision.reason:"等待本机交互")+
      (s.task.turn?"  /  回合 "+s.task.turn.slice(0,10):"");
    last.textContent=s.caption.slice(0,300);
    logs.textContent=s.logs.map(x=>x.at+"   "+x.message).join("\n");
  };
}

export function inputPage(main,data,u){
  const {section,grid,btn,line,info,input,field,tick,area,select,send,state,flash,el}=u;
  const capture=section("语音输入","F9 或按住下方按钮说话。唤醒模式需先说唤醒词。全双工持续收音，发给主对话前需核对。");
  const mode=select(Object.entries(modes).slice(1),data.input.mode==="off"?"ptt":data.input.mode);
  const wake=input("薇薇安"),auto=tick("唤醒或按住后自动发送到下方笔记",data.flags.auto_send);
  const notes=select([["","先选择项目笔记"],...state.notes.map(n=>[n.id,n.title||n.id])],data.input.note||state.selectedNoteId||"");
  const status=info(""), draft=area(data.input.draft);
  draft.id="ix-transcript";
  const hold=btn("按住说话 · F9",()=>{},"","hold");
  hold.onpointerdown=e=>{hold.setPointerCapture(e.pointerId);send("listen.hold",{held:true});};
  hold.onlostpointercapture=()=>send("listen.hold",{held:false});
  hold.onpointerup=()=>send("listen.hold",{held:false});
  capture.append(line(field("模式",mode),field("唤醒词",wake)),field("发送到",notes),auto,
    line(btn("开启麦克风",async()=>{
      if(!confirm("仅本次开启所选麦克风模式。"+(auto.box.checked?"识别文字会直接发送给默认 Agent，可能调用已配置的模型服务。":"转录先留在本机。")))return;
      await send("listen.start",{confirm:true,mode:mode.value,wake:wake.value,note:notes.value,auto_send:auto.box.checked,confirm_send:auto.box.checked});
    },"ix-main","mic"),hold,btn("立即关麦",()=>send("listen.mute"),"ix-danger")),status,
    field("转录与纠正",draft),line(btn("确认发送",async()=>{
      if(!confirm("将当前文字交给默认 Vivian 模型，并记入所选笔记？"))return;
      await send("dialog.send",{text:draft.value,note:notes.value,confirm:true});draft.value="";
    }),btn("本机纠正或控制",()=>send("dialog.correct",{text:draft.value})),btn("清空",()=>{draft.value="";})));
  const output=section("语音输出","默认静音演练。正式语音库优先，其次为已通过质检的预测音频和 GPT-SoVITS。无合格音频时保留文字。");
  const speaker=tick("本次允许扬声器播放",data.output.speaker),read=tick("朗读主对话的最终回复",data.flags.read_aloud);
  const source=area(data.caption||"你好，今天我们一起检查声音。",4),style=input("自然"),play=info("");
  source.id="ix-tts-text";
  const cloud=tick("本次绑定已配置的同音色云服务",data.output.cloud);
  const consent=tick("本地超时或失败时，允许把本条文字发给云服务");
  const shortReplies=area("",3),remaining=info("");
  shortReplies.id="ix-reserved-lines";
  shortReplies.placeholder="每行一条，需与主对话最终回复完全一致，包括标点。";
  const allowReplies=btn("核对并授权",async()=>{
    const texts=[...new Set(shortReplies.value.split(/\r?\n/).map(t=>t.trim()).filter(Boolean))];
    if(!texts.length)throw Error("请填写要逐条授权的公开短句");
    if(!confirm("本次会话内，以下每条最终回复仅匹配一次。若本地来不及或未通过检测，可发送该条文字到已绑定的同音色服务，可能计费。将替换此前清单。\n\n"+texts.join("\n")))return;
    await send("cloud.reserve",{texts,confirm:true});shortReplies.value="";
  },"","reserve");
  const clearReplies=btn("清空未用授权",async()=>{
    await send("cloud.reserve",{texts:[],confirm:true});shortReplies.value="";
  },"","reserve-clear");
  const reserve=el("details");
  reserve.append(el("summary","","主对话的云端后备 · 逐条预授权"),
    info("需开启主对话朗读，绑定「自然」同音色服务。仅允许指定的完整回复，每条最多一次。命中本地库也会消耗这次授权。不会发送问题、录音或其他对话。"),
    field("公开短句 · 最多 24 条，每条 72 字",shortReplies),line(allowReplies,clearReplies),remaining);
  const budget=input(data.output.local_budget,"number");
  budget.min=1;budget.max=60;
  async function say(watch){
    if(watch&&!u.stageVisible()){
      flash("请在「Live2D 交互」页面打开控制台。",true);return;
    }
    if(consent.box.checked&&!confirm("仅发送这条文本给已配置的同音色服务，可能计费。确认继续？"))return;
    const allowed=consent.box.checked;
    consent.box.checked=false;
    await send("speech.say",{text:source.value,style:style.value,consent:allowed});
    if(watch&&source.isConnected)u.watchStage();
  }
  const watch=btn("看口型",()=>say(true),"","watch");
  output.append(speaker,read,line(btn("应用声音设置",async()=>{
    if(speaker.box.checked&&!data.output.speaker&&!confirm("确认本次打开扬声器？"))return;
    await send("output.set",{enabled:speaker.box.checked,confirm:true});
    await send("settings.set",{read_aloud:read.box.checked});
  })),field("要说的话",source),field("表达方式",style),
    line(btn("合成并试听",()=>say(false),"ix-main","say"),watch,btn("打断说话",()=>send("speech.stop"))),play,cloud,
    line(field("逐段本地合成时限（秒）",budget),btn("更新云服务授权",()=>send("cloud.set",{
      enabled:cloud.box.checked,confirm:true,style:style.value,local_budget:Number(budget.value)}))),consent,
    info("只发送明确授权的文字，不上传录音或训练素材。"),reserve);
  main.append(grid(capture,output));
  let previous=data.input.draft;
  return s=>{
    watch.hidden=!u.stageVisible();
    watch.disabled=!s.stage.ready||!!s.desktop.pending;
    watch.textContent=!s.stage.ready?"舞台加载中":s.output.speaker?"在舞台试听":"看口型";
    watch.title="收起控制台，按当前声音设置播放并查看角色口型";
    const pending=s.output.reserved||[];
    remaining.textContent=pending.length?"剩余 "+pending.length+" 条 · "+pending.join(" / "):"没有预授权的回复";
    clearReplies.hidden=!pending.length;
    allowReplies.disabled=!s.output.cloud||!s.flags.read_aloud||s.prefs.dnd;
    status.textContent=({live:"实时对话",dictate:"主界面听写"}[s.input.mode]||modes[s.input.mode])+" · "+(s.input.message||"设备已关");
    hold.disabled=s.input.mode!=="ptt";
    if(s.input.draft!==previous&&document.activeElement!==draft){
      previous=s.input.draft;draft.value=previous;
    }
    play.textContent=routes[s.output.route]+" · "+s.output.position.toFixed(2)+" 秒"+
      (s.output.sync?.ok?" · 已同步口型":"")+(s.output.busy?" · 处理中":"");
  };
}

export function networkPage(main,data,u){
  const {section,grid,btn,line,info,input,field,tick,result,send,navigate,area}=u;
  const net=section("轻量预测网络","手动试验，尚未证实可以加快回答。只用合成对话与明确反馈学习。候选只在回复完全一致且通过质检后使用。");
  const enabled=tick("允许空闲时预生成",data.flags.prediction), stats=result(""), predictions=result("");
  const q=input("你好"),answer=input("你好。"),style=input("自然");
  q.id="ix-query";
  net.append(enabled,line(btn("保存开关",()=>send("settings.set",{prediction:enabled.box.checked})),
    btn("训练并加载",()=>send("predict.train"),"ix-main","fit-net")),stats,field("输入一句话",q),
    line(btn("查看排序",async()=>{const r=await send("predict.rank",{query:q.value});predictions.textContent=
      r.candidates.map(x=>x.text+"  "+(x.score*100).toFixed(1)+"%").join("\n")||"没有候选";},"","rank"),
    btn("仅预生成",()=>send("predict.prepare",{query:q.value,style:style.value}),"","prepare")),predictions);
  const feedback=section("显式反馈","不读取聊天历史。保存的例子在下一次训练时使用。"),queue=result("");
  const teach=positive=>send("predict.feedback",{query:q.value,answer:answer.value,positive,confirm:true});
  feedback.append(field("候选回复",answer),field("表达方式",style),
    line(btn("确认并试听",()=>send("speech.say",{text:answer.value,style:style.value}),"ix-main","confirm-speech"),
      btn("保存为合适",()=>teach(true)),btn("保存为不合适",()=>teach(false))),
    info("预生成队列 · 最多四条"),queue);
  const batch=section("批量预制常用语","每行一句，最多 24 句，每句 1–72 字。按上方表达方式在本机生成，已有正式语音会跳过。仅加入质检候选，不自动播放或入库。");
  const lines=area(data.output.batch.defaults.join("\n"),5),progress=result("");
  lines.id="ix-lines";progress.id="ix-batch-status";
  const start=btn("开始预制",()=>send("batch.start",{texts:lines.value.split(/\r?\n/).map(t=>t.trim()).filter(Boolean),style:style.value}),"ix-main","batch-start");
  let task="",order="";
  const pending=u.select([]);pending.id="ix-batch-pending";
  const stop=btn("停止预制",()=>send("batch.stop",{task}),"ix-danger","batch-stop");
  const pause=btn("暂停预制",()=>send("batch.pause",{task}),"","batch-pause");
  const resume=btn("恢复预制",()=>send("batch.resume",{task}),"ix-main","batch-resume");
  const promote=btn("设为下一句",()=>send("batch.next",{task,text:pending.value}),"","batch-next");
  const priority=line(field("待处理顺序",pending),promote);
  const upNext=info("");upNext.id="ix-up-next";
  batch.append(field("常用语",lines),line(start,pause,resume,stop,btn("查看质检候选",()=>navigate(5),"","batch-review"),
    btn("恢复默认九句",()=>{lines.value=data.output.batch.defaults.join("\n");})),
    info("暂停会等待当前句完成质检。可调整待处理的顺序，已完成的候选会保留。"),priority,upNext,progress);
  main.append(grid(net,feedback),batch);
  const statuses={idle:"待机",running:"预制中",pausing:"当前句完成后暂停",paused:"预制已暂停",stopping:"正在停止",stopped:"已停止",failed:"失败",done:"已完成",
    cached:"已有正式语音",pass:"合格待确认",reject:"已拦截",review:"待复核",ready:"就绪",queued:"排队中",skipped:"已跳过",rejected:"已拦截"};
  return s=>{
    const n=s.output.network;
    stats.id="ix-net-report";
    stats.textContent=(n.id?"版本  "+n.id.slice(0,10)+"\n训练  "+n.training+" 条   留出测试  "+n.heldout+" 条\n"+
      (n.heldout?"网络  "+(n.accuracy*100).toFixed(1)+"%   规则  "+(n.baseline*100).toFixed(1)+"%":
        "所有测试句均已用于训练，需新增独立测试句"):"尚未训练，使用规则")+
      "\n显式反馈  "+s.output.feedback+" 条"+
      (s.output.predictor?.at?"\n最近排序  "+s.output.predictor.at+" · "+(s.output.predictor.model==="rule"?"规则":s.output.predictor.model)+" · "+s.output.predictor.count+" 个候选":"");
    const room=s.output.headroom;
    const rows=s.output.queue.map(r=>r.text+"  "+(r.state==="running"?"生成中":statuses[r.state]||r.state)).join("\n")||"队列为空";
    queue.textContent=(room?.reason?"最近预生成上限 "+room.limit+" 条 · "+room.reason+"\n":"")+rows;
    const b=s.output.batch;
    task=b.id;
    const active=["running","pausing","paused"].includes(b.status),waiting=b.pending||[];
    start.disabled=active||b.status==="stopping";stop.disabled=!active;
    pause.hidden=b.status!=="running"||!waiting.length;
    resume.hidden=!["pausing","paused"].includes(b.status);
    priority.hidden=!active||!waiting.length;
    upNext.hidden=priority.hidden;
    upNext.textContent=priority.hidden?"":"下一句 · "+waiting[0];
    const currentOrder=JSON.stringify([b.id,waiting]);
    if(order!==currentOrder){
      order=currentOrder;
      pending.replaceChildren(...waiting.map((t,i)=>new Option((i+1)+" · "+t,t)));
    }
    progress.textContent=statuses[b.status]+"  "+b.rows.length+" / "+b.total+"  "+b.current+
      b.rows.map(r=>"\n"+statuses[r.status]+"    "+r.text).join("");
  };
}

export function dialogPage(main,data,u){
  const {section,grid,btn,line,info,input,field,tick,send,result,select}=u;
  const pref=section("交流偏好","偏好按项目保存。免打扰优先，明确停止始终有效。");
  const mapped={initiative:"主动程度",cooldown:"冷却秒数",length:"参考字数",emotion:"情绪强度",motion:"动作幅度",pause_ms:"停顿毫秒",memory:"记忆影响",predict:"预测积极性"};
  const changes={},checks={};
  for(const [key,label] of Object.entries({dnd:"免打扰",interrupt:"允许插话",busy:"我正忙",gestures:"联动表情动作"})){
    checks[key]=tick(label,data.prefs[key]??data.flags[key]);
  }
  pref.append(line(...Object.values(checks)));
  let row;
  Object.entries(mapped).forEach(([key,label],i)=>{
    if(i%2===0){row=line();pref.append(row);}
    const node=changes[key]=input(data.prefs[key],"number");
    node.step=["length","cooldown","pause_ms"].includes(key)?"1":"0.1";
    row.append(field(label,node));
  });
  pref.append(info("强度和积极性范围 0–1。停顿 200–2000 毫秒，重新开麦生效。"),
    line(btn("保存偏好",()=>send("settings.set",Object.fromEntries([
      ...Object.entries(changes).map(([k,v])=>[k,Number(v.value)]),
      ...Object.entries(checks).map(([k,v])=>[k,v.box.checked])])),"ix-main","prefs")));
  const demo=section("本机判断","只显示判断依据，不发送给模型或写入记忆。"),text=input("请详细解释这个问题");
  const addressed=tick("正在对 Vivian 说话",true),finished=tick("已经说完",true),why=result(""),hits=info("");
  const task=select([["idle","空闲"],["done","任务完成"],["failed","任务异常"]]);
  demo.append(field("情境",task),field("内容",text),line(addressed,finished),
    line(btn("运行判断",()=>send("dialog.decide",{text:text.value,task:task.value,addressed:addressed.box.checked,finished:finished.box.checked}),"","decide")),why,
    line(btn("查找授权记忆",async()=>{
      const r=await send("memory.query",{query:text.value});
      hits.textContent=r.hits.map(h=>h.summary).join(" / ")||"无匹配项";
    })),hits,info("记忆反馈与撤销仍在原对话的记忆来源面板进行。"));
  main.append(grid(pref,demo));
  return s=>{const d=s.decision;why.id="ix-decision";why.textContent=d.action?
    actions[d.action]+" · "+d.reason+"\n授权记忆 "+d.memory_hits+" 条 · 动作 "+d.intensity.toFixed(2):"等待输入";};
}
