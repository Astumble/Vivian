import {el,post,toast} from "./api.js";
import {on,state,noteById} from "./store.js";
import {confirmLive,receivingLive} from "./interaction-live.js";

const $=id=>document.getElementById(id);
const call=async(op,args={})=>{
  const reply=await post("/desktop/interaction",{version:1,op,args});
  if(!reply.ok)throw Error(reply.error);
  return reply;
};
const label=()=>state.selectedNoteId||"";

export function quickControls(footer){
  const input=$("chat-input"), box=el("section","voice-dock"), tools=el("div","voice-tools");
  box.setAttribute("aria-label","本机交互");
  const hint=el("span","voice-info","按住 F9 听写"), meter=el("meter"), preview=el("div","voice-result");
  const tip=el("span"), drawer=el("details"), mic=el("select"), deviceTitle=el("summary");
  const disclosure=el("span","voice-disclosure","设备与选项"), options=el("div","voice-options");
  const detail=el("div","voice-detail"),other=el("div","voice-info");
  detail.hidden=other.hidden=true;
  deviceTitle.append(hint,disclosure);
  drawer.append(deviceTitle,options);
  const setText=(node,text)=>{if(node.textContent!==text)node.textContent=text;};
  const hide=(node,hidden)=>{if(node.hidden!==hidden)node.hidden=hidden;};
  function notice(short,full="",error=false,extra=""){
    setText(hint,short);
    setText(detail,full);
    setText(other,extra);
    if(hint.title!==full)hint.title=full;
    hide(detail,!full);
    hide(other,!extra);
    drawer.toggleAttribute("data-error",error);
  }
  let local=null, current=null, composing=false, revision=0, busy=false, key=false, serial=0, polling=false;
  let pending="", quickStop=false, ptt=false, startingLive=null;
  let faceBusy=false, faceRequest=0, missingMic=false, listing=0, stopping=false;
  let issue="";
  function button(text,fn,title=text){
    const b=el("button","",text);
    b.type="button"; b.title=title; b.setAttribute("aria-label",title);
    b.onclick=()=>{issue="";return Promise.resolve().then(fn).catch(showError);};
    return b;
  }
  function showError(error){
    issue=error.message||"请检查本机交互连接";
    notice(issue,issue,true);
    if(!drawer.open)toast(error.message,"error");
  }
  const write=button("听写",()=>toggle("dictate"),"语音输入 · 再点结束或按住 F9");
  const live=button("对话",()=>toggle("live"),"实时对话");
  const liveLabel=el("span","","对话");
  live.replaceChildren(liveLabel);
  const face=button("面捕",camera,"面部感知");
  const stop=button("停止",stopAll,"全部停止并撤权");
  stop.className="voice-stop";
  tools.append(write,live,face,stop);
  meter.min=0; meter.max=1; meter.hidden=true; meter.setAttribute("aria-label","输入电平");
  mic.add(new Option("系统默认 · WinMM","-1"));
  mic.setAttribute("aria-label","麦克风");
  options.append(detail,mic,other,button("本机交互控制台",()=>import("./interaction-console.js").then(m=>m.openConsole())));
  drawer.addEventListener("keydown",event=>{
    if(event.key!=="Escape"||!drawer.open||event.isComposing||event.defaultPrevented)return;
    event.preventDefault();event.stopPropagation();
    drawer.open=false;
    deviceTitle.focus({preventScroll:true});
  });
  mic.onchange=()=>{missingMic=false;issue="";};
  drawer.ontoggle=async()=>{
    const seq=++listing;
    disclosure.textContent=drawer.open?"收起":"设备与选项";
    if(!drawer.open)return;
    options.scrollTop=0;
    try{
      await ready();
      const list=(await call("capture.devices")).devices, value=mic.value;
      if(seq!==listing||!drawer.open)return;
      issue="";
      missingMic=!list.some(x=>String(x.id)===value);
      mic.replaceChildren(...list.map(x=>new Option(x.name,x.id)));
      if(missingMic){
        const missing=new Option("原麦克风不可用，请重选",value);
        missing.disabled=true;mic.add(missing);
        issue=missing.text;
        notice(issue,issue,true);
      }
      mic.value=value;
    }catch(e){if(seq===listing)showError(e);}
  };
  const discard=()=>{pending="";preview.hidden=true;tip.textContent="";};
  const insert=button("插入此处",()=>{
    if(!writable()||composing)return toast("请先打开目标对话并完成输入法组词");
    put(pending,input.selectionStart);discard();
  });
  preview.append(tip,insert,button("丢弃",discard));discard();
  box.append(tools,meter,drawer,preview);footer.before(box);
  const writable=()=>!!label()&&!input.disabled&&input.getClientRects().length>0;
  function put(text,pos){
    input.setRangeText(text,pos,pos,"end");
    input.dispatchEvent(new Event("input"));input.focus();
    // Only a confirmed local insertion may enter the same opt-in draft path as typing.
    if(text&&input.value&&!composing)attention("1");
  }
  function remember(){return {note:label(),rev:revision,pos:input.selectionStart,ok:writable()&&!composing};}
  function review(text){pending=text;tip.textContent=text;preview.hidden=false;}
  function option(title){
    const item=el("label"), check=el("input"); check.type="checkbox";
    item.append(check,document.createTextNode(title));return {item,check};
  }
  function ask(title,description,fields){
    return new Promise(resolve=>{
      const modal=el("dialog","voice-ask");
      const close=answer=>{modal.close();modal.remove();resolve(answer);};
      const confirm=button("本次开启",()=>close(true));
      confirm.className="ix-main";
      modal.setAttribute("aria-label",title);
      modal.append(el("strong","",title),el("p","",description),...fields,
        button("取消",()=>close(false)),confirm);
      modal.oncancel=e=>{e.preventDefault(); close(false);};
      document.body.append(modal);modal.showModal();
    });
  }
  async function ready(){
    const start=()=>call("runtime.start",{capabilities:true});
    let caps;
    try{caps=await start();}
    catch(e){
      if(!e.message.includes("鲸语")||!confirm("语音与面捕需要鲸语。现在为本项目启用插件？"))throw e;
      const res=await post("/desktop/plugins",{action:"enable",id:"live2d"});
      if(!res.ok)throw Error(res.error);
      caps=await start();
    }
    return caps.meter&&caps.camera?caps:call("session.capabilities");
  }
  async function camera(){
    if(faceBusy||stopping)return;
    faceBusy=true;
    const seq=++faceRequest;
    face.setAttribute("aria-busy","true");
    try{await toggleCamera(seq);}
    finally{faceBusy=false;face.removeAttribute("aria-busy");}
  }
  async function toggleCamera(seq){
    const caps=await ready();
    if(seq!==faceRequest)return;
    if(caps.camera.active){
      const camera=await call("face.stop");
      if(seq===faceRequest)display({...caps,camera});
      return;
    }
    notice("查找摄像头…");
    const select=el("select"), result=await call("face.devices");
    if(seq!==faceRequest)return;
    for(const row of result.devices)select.add(new Option(row.name,row.id));
    if(!select.options.length)throw Error("未找到普通彩色摄像头，请检查连接和权限");
    const greet=option("允许本机主动问候"), cloud=option("允许向主模型发送简短的返回提示（可能计费）");
    const note=label();
    if(!await ask("面部感知","仅本次运行。在后台继续观察，画面留在本机。可从托盘随时关闭。"+(note?" 目标为 "+(noteById(note)?.title||note):""),[select,greet.item,...(note?[cloud.item]:[])]))return;
    if(seq!==faceRequest||note!==label())return;
    const camera=await call("face.start",{epoch:caps.epoch,device:Number(select.value),confirm:true,
      greet:greet.check.checked,remote:!!note&&cloud.check.checked,note});
    if(seq===faceRequest)display({...caps,camera});
    else await call("face.local");
  }
  const calibrate=button("面向镜头校准",()=>call("face.calibrate"));
  const quality=el("select"), smooth=option("平滑动作"), semantic=option("本地草稿语义"), stats=el("div","voice-info");
  for(const [size,title] of [[4096,"高清"],[2048,"节能"],[8192,"原图"]])quality.add(new Option(title+" · "+size,size));
  smooth.check.checked=semantic.check.checked=true;
  options.append(quality,smooth.item,semantic.item,button("应用并重载舞台",()=>call("display.set",{
    quality:Number(quality.value),smooth:smooth.check.checked,semantic:semantic.check.checked})),stats);
  options.append(calibrate);calibrate.hidden=true;
  async function stopAll(){
    if(stopping)return;
    stopping=true;
    ++serial;++faceRequest;++listing;
    startingLive?.abort();
    key=ptt=false;quickStop=true;discard();
    try{
      const res=await post("/desktop/interaction",{version:1,op:"all.stop",args:{}});
      if(!res.ok&&res.error!=="请先启动本机交互")throw Error(res.error||"停止未确认，请重试");
      current=local=null;issue="";
      hide(meter,true);hide(calibrate,true);
      for(const b of [write,live,face])pressed(b,false);
      notice(res.ok?"已请求全部停止并撤权":"本机交互未启动");
      attention("0");
    }finally{stopping=false;}
  }
  async function end(){
    if(!local){quickStop=true;return;}
    const origin=local;
    if(origin.ending)return;
    origin.ending=true;
    ++serial;
    try{
      const ended=await call("capture.end",{token:origin.token});
      if(local!==origin)return;
      if(!ended.token)local=null;
      if(ended.meter&&ended.camera)display(ended);
    }catch(error){origin.ending=false;throw error;}
  }
  async function toggle(mode,held=false){
    if(stopping)return;
    if(busy){if(mode==="dictate")quickStop=true;return;}
    if(local?.mode===mode&&!local.ending)return end();
    if(local?.ending)throw Error("正在识别上一句，请稍候");
    busy=true;quickStop=false;
    const saved=remember(), seq=++serial;
    try{
      if(mode==="dictate"&&missingMic)throw Error("原麦克风不可用，请在「设备与选项」重选");
      if(mode==="live"&&!saved.note)throw Error("请先选择实时对话的目标笔记");
      if(mode==="live"){
        live.setAttribute("aria-busy","true");
        setText(liveLabel,"准备");
      }
      const caps=await ready();
      if(seq!==serial||saved.note!==label()||quickStop||held&&!key)return;
      if(held&&caps.meter.mode==="ptt"){
        if(key){ptt=true;await call("listen.hold",{held:true});}
        return;
      }
      let res;
      if(mode==="live"){
        startingLive=new AbortController();
        res=await confirmLive({call,caps,selected:mic.value,note:saved.note,title:noteById(saved.note)?.title||saved.note,
          option,signal:startingLive.signal});
        if(!res)return;
      }else{
        res=await call("capture.begin",{epoch:caps.epoch,mode,note:saved.note,confirm:true,automatic:false,speaker:false,device:Number(mic.value)});
      }
      if(!res.token)throw Error(res.meter?.message||res.reason||"未能开始收音");
      if(seq!==serial||saved.note!==label()){await call("capture.cancel",{token:res.token});return;}
      local={...saved,mode,token:res.token,deviceLabel:res.deviceLabel};
      if(res.meter&&res.camera)display(res);
      if(quickStop||held&&!key)await end();
    }finally{
      if(mode==="live"){
        live.removeAttribute("aria-busy");
        setText(liveLabel,"对话");
      }
      busy=false;startingLive=null;
    }
  }
  function pressed(button,on){
    const value=String(!!on);
    if(button.getAttribute("aria-pressed")!==value)button.setAttribute("aria-pressed",value);
  }
  // 采集命令的回执已包含完整状态，无需等待下轮后台查询。
  function display(s){
    current=s;
    setText(stats,Object.entries(s.screens||{}).map(([k,r])=>
      (k==="pet"?"桌宠":"舞台")+" "+(r.size||[]).join("×")+" / "+(r.fps||0)+" FPS · 贴图 "+
      (Math.max(0,...(r.atlases||[]).flat())||"载入中")+" "+(r.degraded||"")).join(" ｜ "));
    const m=s.meter, cam=s.camera, active=receivingLive(s);
    const receiving=!!m.open&&m.samples>0&&!m.error;
    const waiting=!m.error&&!receiving&&(m.mode==="live"||m.open||m.mode==="dictate"&&!s.ended);
    const seeing=cam.active&&cam.receiving===true;
    const faceStatus=seeing?(cam.reliable?"面捕 · 可靠正面人脸":"摄像头已连接 · 未采到可靠正面人脸"):cam.message;
    pressed(write,m.mode==="dictate"&&receiving&&!s.ended);
    pressed(live,active);
    pressed(face,seeing);
    hide(calibrate,!seeing);
    hide(meter,!receiving);
    if(receiving)meter.value=Math.sqrt(m.level||0);
    let status;
    if(m.error)status=m.message;
    else if(waiting)status=m.opening_slow?m.message:m.open?"等待麦克风首帧":"正在连接麦克风";
    else if(receiving){
      const device=(local?.token===s.token&&local?.deviceLabel)||
        Array.from(mic.options).find(d=>Number(d.value)===m.device)?.text;
      status=[device,m.message,((m.samples||0)/16000).toFixed(1)+" 秒"].filter(Boolean).join(" · ");
    }else status=m.mode==="ptt"?"按住待命 · F9":m.mode==="dictate"?m.message:m.mode==="off"?"按住 F9 听写":"准备收音";
    const faults={1:"找不到麦克风",2:"麦克风被占用",3:"麦克风权限被拒",4:"麦克风打开失败",
      5:"输入格式不支持",6:"未收到首帧",7:"录音中断",8:"未检测到人声",9:"未识别到有效内容",
      10:"本机识别失败",12:"麦克风关闭失败",13:"采集异常"};
    const reason=m.reason||({Open:4,first_frame:6,no_samples:6,stream:7,silence:8,empty:9,asr:10})[m.error];
    const short=m.error?(faults[reason]||m.message):
      waiting?(m.opening_slow?"启动超时 · 等待系统":status):
      m.asr_wait?(receiving?"收音中 · ":"")+"本机识别 "+m.asr_wait.toFixed(1)+" 秒":
      receiving?(s.paused?"对话已暂停":active?"对话收音中":"正在收音"):
      cam.reason?"面捕失败 · "+cam.message:cam.active?faceStatus:status;
    const full=[status,s.paused?"对话已暂停 · 仍在收音":s.reason].filter(Boolean).join(" · ");
    const extra=[cam.message,s.greeting].filter(Boolean).join(" · ");
    const warning=issue|| (missingMic?"原麦克风不可用，请重选":"");
    notice(warning&&!receiving?warning:short,[warning,full===short?"":full].filter(Boolean).join(" · "),
      !!(warning||m.error||m.opening_slow||cam.reason),extra);
  }
  async function refresh(){
    if(polling)return;
    polling=true;
    try{
      if(stopping)return;
      const seq=serial, previous=local, faceSeq=faceRequest;
      const s=await post("/desktop/interaction",{version:1,op:"session.capabilities",args:{}});
      if(seq!==serial||previous!==local||faceSeq!==faceRequest)return;
      if(!s.ok){
        if(current)notice("状态未更新",s.error||"请检查本机交互连接",true);
        return;
      }
      if(s.running===false){
        hide(meter,true);hide(calibrate,true);
        for(const b of [write,live,face])pressed(b,false);
        if(current){current=local=null;discard();notice("本机交互未启动");}
        return;
      }
      if(local&&local.token!==s.token&&!busy)local=null;
      display(s);
      const m=s.meter;
      if(local&&s.token===local.token&&(s.ended||m.mode==="off"))local.ending=true;
      if(s.ready&&local?.token===s.token){
        const origin=local, {result}=await call("capture.take",{token:s.token});
        if(!result||local!==origin||origin.note!==label()||stopping||seq!==serial)return;
        if(result.kind==="dictate"&&origin.ok&&writable()&&origin.rev===revision&&!composing)
          put(result.text,origin.pos);
        else if(result.kind==="send"){
          const sent=await call("live.commit",{token:s.token,id:result.id,note:label()});
          if(sent.turn)import("./notes.js").then(n=>n.refreshVoiceTurn(origin.note));
        }else review(result.text);
        if(result.kind==="dictate")local=null;
      }else if(local?.ending&&m.error)local=null;
    }catch(e){showError(e);}
    finally{
      polling=false;
      const camera=current?.camera;
      setTimeout(refresh,current?.meter?.open||local?110:camera?.active&&!camera.receiving?220:850);
    }
  }
  function release(){
    if(!key)return;
    key=false;
    if(ptt){ptt=false;call("listen.hold",{held:false}).catch(showError);}
    else end().catch(showError);
  }
  window.addEventListener("keydown",e=>{
    if(e.key!=="F9"||e.repeat||key||e.isComposing||e.ctrlKey||e.altKey||e.metaKey)return;
    if(document.querySelector("dialog[open]:not(#voice-console)"))return;
    e.preventDefault();key=true;toggle("dictate",true).catch(showError);
  });
  window.addEventListener("keyup",e=>{if(e.key==="F9")release();});
  window.addEventListener("blur",release);
  window.addEventListener("pagehide",()=>{
    if(current||busy||local)fetch("/desktop/interaction",{method:"POST",keepalive:true,
      headers:{"content-type":"application/json"},body:JSON.stringify({version:1,op:"all.stop",args:{}})});
  });
  let pause;
  function attention(mode){
    clearTimeout(pause);
    window.prompt("Vivian.draft",mode);
    if(mode==="1"&&!composing&&input.value){
      const rev=revision;
      pause=setTimeout(()=>{
        if(!composing&&rev===revision&&input.value)window.prompt("Vivian.draft","2"+input.value.slice(-192));
      },110);
    }
  }
  input.addEventListener("input",e=>{
    revision++;
    attention(!e.isTrusted?"0":e.isComposing||composing||input.value?"1":"0");
  });
  let sceneNote=label(), sceneView=state.view, clearing=false;
  function clearScene(){
    // Opening a note synchronously selects both the view and the note.
    if(clearing)return;
    clearing=true;
    queueMicrotask(()=>{clearing=false;});
    attention("0");
    if(!stopping&&(current?.camera?.active||current?.meter?.open||local||startingLive||faceBusy))
      call("capture.clear").catch(showError);
  }
  on("note-selected",id=>{
    if((id||"")===sceneNote)return;
    sceneNote=id||"";
    clearScene();
    // A pending dialog does not own an existing console grant.
    const managed=!!current?.token&&(current.token===local?.token||!!startingLive);
    startingLive?.abort();
    ++serial;++faceRequest;issue="";discard();
    if(local&&local.note!==sceneNote){call("capture.cancel",{token:local.token}).catch(showError);local=null;}
    if(current?.camera?.active||faceBusy)call("face.local").catch(showError);
    if(current?.auto&&!managed)call("listen.mute").catch(showError);
  });
  on("view-changed",view=>{
    if(view===sceneView)return;
    sceneView=view;
    clearScene();
  });
  window.addEventListener("pagehide",()=>attention("0"));
  input.addEventListener("compositionstart",()=>{composing=true;revision++;attention("1");});
  input.addEventListener("compositionend",()=>{composing=false;attention(input.value?"1":"0");});
  refresh();
}
