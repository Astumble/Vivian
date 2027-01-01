export function desktopPage(main,data,u){
  const {el,section,grid,btn,line,info,input,field,area,tick,select,send,result,flash}=u;
  const pick=section("选择普通应用窗口","点击选择后，在 5 秒内切换到目标。仅检查当时的前台窗口。密码框、禁止区和不支持的控件会被排除。");
  const boxes=el("div","ix-stack"), windows=select([]), controls=select([]), view=el("div","ix-target");
  const level=select([["0","L0 · 只观察"],["1","L1 · 仅指导"],["2","L2 · 执行操作"]],String(data.desktop.level));
  level.id="ix-level";
  windows.id="ix-selected-window";
  const background=tick("L2 后台执行 · 仅限空白输入框、滚动与可回读按钮",data.desktop.background);
  const batch=tick("本次任务连续执行低风险步骤",data.desktop.batch),agent=tick("允许本次 Agent 使用窗口和控件编号",data.desktop.agent);
  const log=info(""), recognized=info(""),pointer=el("div","ix-pointer");
  let keys="",checks=[],snapshot=null,lastApproval,correction,previewID=0,ruleKey="",clearPreview;
  const preview=async(ocr=false)=>{
    const id=++previewID,selected=windows.value;
    const r=await send("desktop.observe",{window:selected,preview:true,ocr});
    if(id!==previewID||windows.value!==selected)return;
    clearTimeout(clearPreview);snapshot=r;
    const img=el("img");img.alt="所选窗口本地预览";img.src="data:image/png;base64,"+r.image;
    view.replaceChildren(img,pointer);
    controls.replaceChildren(...r.targets.map(t=>new Option(t.id+" · "+t["class"]+"  "+(t.label||""),t.id)));
    controls.value=r.targets.find(t=>/edit/i.test(t["class"]))?.id||r.targets[0]?.id||"";
    mark();recognized.textContent=r.ocr||"";
  };
  function mark(box){
    const rect=box||snapshot?.targets.find(t=>t.id===controls.value)?.box;
    pointer.hidden=!rect;
    if(rect&&snapshot){
      const [l,t,r,b]=rect,[w,h]=snapshot.size;
      Object.assign(pointer.style,{left:l*100/w+"%",top:t*100/h+"%",width:(r-l)*100/w+"%",height:(b-t)*100/h+"%"});
    }
  }
  controls.onchange=()=>mark();
  const reset=()=>{clearTimeout(clearPreview);previewID++;snapshot=null;controls.replaceChildren();view.replaceChildren();recognized.textContent="";};
  windows.onchange=reset;
  pick.append(line(btn("5 秒后选择",()=>send("desktop.select"),"","select-window"),
    btn("打开练习窗口",()=>send("desktop.samples"),"ix-main","samples"),
    btn("关闭练习",()=>send("desktop.close"),"","samples-close")),boxes,field("授权等级",level),background,batch,agent,
    info("勾选本次范围。L3 敏感操作始终要单独确认。模型收不到截图、文字和窗口标题。"),
    line(btn("授权所选窗口",()=>send("desktop.authorize",{windows:checks.filter(c=>c.box.checked).map(c=>c.key),
      level:Number(level.value),background:level.value==="2"&&background.box.checked,batch:batch.box.checked,agent:agent.box.checked,confirm:true}),"ix-main","grant"),
      btn("撤销全部授权",()=>{reset();return send("desktop.stop",{},true); },"ix-danger","revoke")),log);
  const frame=section("目标预览","绿色箭头是 Vivian 指针，橙框标出目标。L1 提交步骤后，15 秒内切回已授权窗口可看见目标高亮。它不会移动鼠标或点击。"),zone=input("0,0,40,40");
  const refresh=btn("刷新预览",()=>preview(),"","preview"),recognize=btn("本地文字识别",()=>preview(true));
  frame.append(field("当前窗口",windows),line(refresh,recognize),
    view,recognized,field("原生控件",controls),field("禁止区域 · 左、上、右、下",zone),
    line(btn("添加禁止区域并撤权",async()=>{await send("desktop.zone",{window:windows.value,rect:zone.value.split(/[,，]/).map(Number)});reset();})));
  const plan=section("操作步骤","后台执行直接选择控件，无需加入切换窗口。每组最多 16 步。可修改下方步骤或在语音页说「更正」撤回授权。");
  const operation=select([["switch","切换窗口"],["click","点击"],["type","输入文字"],["key","按键"],["scroll","滚动"]]);
  const text=input("你好"),key=select(["left","right","up","down","home","end","backspace","enter"]),delta=input("-1","number");
  const params=line();operation.onchange=()=>params.replaceChildren(...({type:[field("内容",text)],key:[field("按键",key)],scroll:[field("格数",delta)]}[operation.value]||[]));
  const list=area("[]",4);list.id="ix-plan";
  const add=()=>{
    const steps=JSON.parse(list.value||"[]"),action=operation.value;
    const item={window:windows.value,action};
    if(action!=="switch")item.target=controls.value;
    if(action==="type")item.text=text.value;
    if(action==="key")item.key=key.value;
    if(action==="scroll")item.amount=Number(delta.value);
    steps.push(item);list.value=JSON.stringify(steps,null,2);
  };
  const pending=el("div","ix-stack"),events=result("");
  const fill=()=>{
    if(checks.length!==2)throw Error("请先打开两个练习窗口");
    list.value=JSON.stringify(checks.flatMap((c,i)=>[{window:c.key,action:"switch"},
      {window:c.key,action:"type",target:"11",text:i?"第二段":"第一段"},
      {window:c.key,action:"click",target:"12"}]),null,2);
  };
  plan.append(line(field("动作",operation),btn("加入一步",add),btn("填入练习步骤",fill,"","sample-plan")),
    params,list,line(btn("按当前等级执行",async()=>{
      const r=await send("desktop.plan",{steps:JSON.parse(list.value)});
      events.textContent=JSON.stringify(r,null,2);
      if(r.pointers?.length)mark(r.pointers.find(p=>p.box&&p.step.window===windows.value)?.box);
    },"ix-main","execute"),btn("更正并撤权",()=>send("desktop.correct",{steps:JSON.parse(list.value)})),
    btn("清空",()=>{list.value="[]";})),events);
  const audit=section("人工确认","逐步确认只允许当前动作，拒绝即结束本组。修改目标或撤权后，旧确认会失效。");
  audit.append(pending);
  const exclusions=section("禁止访问","额外限制只保存在当前项目。更改后清空所选窗口和全部授权，内置敏感限制始终生效。");
  const kind=select([["app","应用名完全匹配"],["title","窗口标题包含"]]),pattern=input(""),rules=el("div","ix-stack");
  kind.id="ix-block-kind";pattern.id="ix-block-value";pattern.maxLength=80;
  pattern.placeholder="如 notepad.exe 或标题关键词";
  const setRule=async (kind,value,enabled)=>{
    if(!value.trim())throw Error("请先填写应用名或标题关键词");
    if(!confirm((enabled?"禁止访问":"移除额外限制")+"「"+value+"」并撤销所有窗口授权？"))return;
    reset();
    await send("desktop.exclude",{kind,value,enabled,confirm:true});
    list.value="[]";events.textContent="";
    if(enabled)pattern.value="";
  };
  exclusions.append(line(field("匹配方式",kind),field("应用名或标题关键词",pattern),
    btn("加入禁止范围",()=>setRule(kind.value,pattern.value.trim(),true),"","block-add")),rules);
  main.append(grid(pick,frame),grid(plan,audit),exclusions);
  return s=>{
    const d=s.desktop;
    const currentRules=JSON.stringify(d.exclusions||[]);
    if(currentRules!==ruleKey){
      ruleKey=currentRules;
      rules.replaceChildren(...(d.exclusions||[]).map((r,i)=>line(
        info((r.kind==="title"?"标题包含 ":"应用 ")+r.value),
        btn("移除限制",()=>setRule(r.kind,r.value,false),"","block-remove-"+i))));
      if(!rules.childElementCount)rules.append(info("尚未添加额外限制"));
    }
    if(d.correction&&correction!==d.correction.id){
      correction=d.correction.id;list.value=JSON.stringify(d.correction.steps,null,2);
      flash("已按纠正更新草稿，请核对并重新授权。");
    }
    const identity=JSON.stringify(d.windows);
    if(keys!==identity){
      keys=identity;reset();
      windows.replaceChildren(...d.windows.map(v=>new Option(v.title+" · "+v.id,v.id)));
      refresh.disabled=recognize.disabled=!windows.value;
      checks=d.windows.map(v=>{
        const c=tick(v.title+" · "+v.app+" · "+v.id+" · 禁止区 "+v.zones.length,d.grants.includes(v.id));
        c.key=v.id;return c;
      });
      boxes.replaceChildren(...checks);
    }
    log.id="ix-desk-status";
    log.textContent=d.selecting?"正在选择…":"L"+d.level+" · 已授权 "+d.grants.length+" 个窗口 · 剩余 "+d.left+" 秒 · "+d.last.status;
    const point=d.last?.pointers?.[0];
    if(point?.box&&point.step.window===windows.value&&snapshot)mark(point.box);
    if(d.last?.box&&d.last.window===windows.value&&snapshot)mark(d.last.box);
    pointer.classList.toggle("ix-complete",d.last?.status==="done"&&d.last.window===windows.value&&!!d.last.box);
    if(!d.grants.length&&snapshot){
      if(pointer.classList.contains("ix-complete")){
        clearTimeout(clearPreview);clearPreview=setTimeout(reset,210);
      }else reset();
    }
    const a=d.pending;
    if(lastApproval!==(a?.token||"")){
      lastApproval=a?.token||"";
      const approve=async allow=>{const r=await send("desktop.confirm",{token:a.token,allow});events.textContent=JSON.stringify(r,null,2);};
      if(a){
        const w=d.windows.find(w=>w.id===a.step.window);
        pending.replaceChildren(info("L"+a.risk+" · "+w?.title+" · "+a.label+" · "+a.reason),result(a.step),
          line(btn("暂缓",()=>send("task.pause")),btn(a.foreground?"允许本步切至前台":"只允许这一步",()=>approve(true),"ix-main","allow-step"),btn("拒绝",()=>approve(false),"ix-danger","deny-step")));
        if(windows.value===a.step.window)mark(a.box);
        requestAnimationFrame(()=>pending.scrollIntoView({block:"center",behavior:"instant"}));
      }else pending.replaceChildren(info("暂无待确认步骤"));
    }
  };
}
