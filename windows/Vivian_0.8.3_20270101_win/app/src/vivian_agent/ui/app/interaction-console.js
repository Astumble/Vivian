import {el,post} from "./api.js";
import {state} from "./store.js";
import {desktopPage} from "./interaction-windows.js";
import {studioPage,qualityPage,trainingPage} from "./interaction-voice.js";
import {inputPage,dialogPage,networkPage,homePage} from "./interaction-pages.js";
import {style} from "./interaction-style.js";

const pages=[
  ["概览",homePage],["桌面操作",desktopPage],["语音对话",inputPage],["音色素材",studioPage],
  ["训练与试听",trainingPage],["语音质检",qualityPage],["预测模型",networkPage],["交流偏好",dialogPage]
];
const api=(op,args={})=>post("/desktop/interaction",{version:1,op,args});
let panel;
export function openConsole(){
  if(!panel)panel=create();
  panel();
}

function create(){
  const root=el("dialog");
  root.id="voice-console";
  root.setAttribute("aria-label","本机交互控制台");
  const css=el("style","",style);
  const top=el("header"), title=el("div","ix-title"), nav=el("nav"), main=el("main"), foot=el("footer");
  const status=el("span","ix-current"), hint=el("span","ix-notice","默认关麦、静音。桌面只识别你选择的窗口。");
  hint.setAttribute("role","status");
  const notice=el("div","ix-floating"),flag=el("button","","返回控制台");
  flag.id="ix-return";
  flag.onclick=openConsole;
  title.append(el("strong","","本机交互"),status);
  root.append(top,nav,main,foot);
  document.head.append(css);
  document.body.append(root,notice);
  let tab=0, data={}, timer, updater, serial=0, watching=false, closeup=true;
  function flash(message,error=false){
    hint.textContent=message;
    hint.classList.toggle("ix-error",error);
  }
  function btn(text,fn,kind="",id=""){
    const b=el("button",kind,text);
    b.type="button"; if(id)b.id="ix-"+id;
    b.onclick=async e=>{
      if(b.disabled)return;
      try{
        b.disabled=true;
        await fn(e);
      }catch(err){flash(err.message,true);}
      finally{b.disabled=false;}
    };
    return b;
  }
  function line(...items){
    const node=el("div","ix-row");node.append(...items);return node;
  }
  function section(heading,description=""){
    const node=el("section","ix-box");
    node.append(el("h3","",heading));
    if(description)node.append(el("p","",description));
    return node;
  }
  function field(label,control){
    const node=el("label","ix-field");
    node.append(el("span","",label),control);return node;
  }
  function input(value="",type="text"){
    const node=el("input");node.type=type;node.value=value;return node;
  }
  function area(value,rows=3){
    const node=el("textarea");node.rows=rows;node.value=value||"";return node;
  }
  function select(entries,current){
    const node=el("select");
    for(const item of entries){
      const [v,t]=Array.isArray(item)?item:[item,item];
      node.add(new Option(t,v));
    }
    if(current!=null)node.value=current;
    return node;
  }
  function tick(text,checked=false){
    const node=el("label","ix-check");
    node.box=input("1","checkbox");node.box.checked=checked;
    node.append(node.box,el("span","",text));return node;
  }
  function grid(...items){
    const node=el("div","ix-grid");node.append(...items);return node;
  }
  function info(text){
    return el("p","ix-info",text);
  }
  function result(value){
    return el("pre","ix-code",typeof value==="string"?value:JSON.stringify(value,null,2));
  }
  function navigate(i){
    tab=i;render();main.scrollTop=0;
  }
  async function send(op,args={},redraw=false){
    const value=await api(op,args);
    if(!value.ok){flash(value.error,true);throw Error(value.error);}
    flash(({ "all.stop":"已请求全部停止并撤销桌面授权","listen.mute":"麦克风已关闭",
      "train.start":"训练已提交","voice.transcribe":"转录已提交，请稍候","predict.train":"开始训练预测网络",
      "speech.say":"已提交，质检通过后按当前声音设置播放","desktop.select":"5 秒内请切换至要选择的普通窗口",
      "dialog.send":"已发送到所选笔记，可在对话中查看"})[op]||"已更新");
    await refresh(redraw);
    return value;
  }
  function stageVisible(){
    return !!document.querySelector("#view-interaction iframe")?.getClientRects().length;
  }
  function watchStage(){
    if(!root.open||!data.running||!stageVisible()||data.desktop?.pending)return;
    watching=true;
    root.close();
    paint();
    refresh();
  }
  const ui={btn,line,section,field,input,area,select,tick,grid,info,result,el,send,flash,navigate,state,stageVisible,watchStage,
            redraw:()=>refresh(true)};
  const mute=()=>send("listen.mute",{},true),stop=()=>send("all.stop",{},true);
  const power=btn("启动",()=>send(data.running?"runtime.stop":"runtime.start",{},true),"ix-main","power");
  const quiet=btn("关麦",mute,"","mute"), pause=btn("暂停",()=>send(data.task?.paused||data.desktop?.paused?"task.resume":"task.pause",{},true),"","pause");
  const kill=btn("全部停止",stop,"ix-danger","stop");
  const close=btn("关闭",()=>root.close(),"","close");
  top.append(title,line(power,quiet,pause,kill,close));
  foot.append(hint,btn("刷新",()=>refresh(true),"","refresh"));
  const preview=el("span","ix-progress");
  const floatPause=btn("暂停",()=>send(data.task?.paused?"task.resume":"task.pause"),"","float-pause");
  const floatEnd=btn("打断",()=>send("speech.stop"),"ix-danger","float-end");
  const framing=btn("全身",()=>{closeup=!closeup;paint();},"","float-framing");
  const floatMute=btn("关麦",mute),floatStop=btn("全部停止",stop,"ix-danger");
  notice.append(preview,framing,floatPause,floatEnd,flag,floatMute,floatStop);
  pages.forEach(([name],i)=>nav.append(btn(name,()=>navigate(i),"","tab-"+i)));
  function paint(){
    const running=data.running, mic=running&&data.input.mode!=="off", wait=running&&data.desktop.pending;
    power.textContent=running?"停用交互":"启动交互";
    for(const node of [quiet,pause,kill])node.hidden=!running;
    pause.textContent=data.task?.paused||data.desktop?.paused?"继续":"暂停";
    status.textContent=running?[(mic?(data.input.open?"录音中":"按住待命"):"关麦"),
        data.output.speaker?"扬声器已开":"静音",data.stage.model||"舞台离线"].join(" · "):"未启动";
    status.classList.toggle("ix-on",!!mic);
    const granted=running&&data.desktop.grants.length>0;
    if(!running||!stageVisible()||wait)watching=false;
    const fish=watching&&data.stage?.model==="fish";
    const stage=document.getElementById("view-interaction");
    stage?.classList.toggle("ix-viewing",watching);
    stage?.classList.toggle("ix-closeup",fish&&closeup);
    framing.hidden=!fish;
    framing.textContent=closeup?"全身":"近景";
    framing.title=closeup?"切换到全身预览":"放大口型";
    notice.hidden=root.open||!(mic||wait||granted||watching||running&&data.output.playing);
    notice.classList.toggle("ix-watching",watching);
    flag.textContent=wait?"桌面待确认":mic?"麦克风已启用":granted?"桌面已授权":watching?"返回控制台":"语音播放中";
    flag.title="返回本机交互控制台";
    preview.hidden=!watching;
    floatMute.hidden=!mic;
    floatStop.hidden=watching&&!granted&&!mic;
    floatPause.hidden=!watching||!data.output?.playing||granted;
    floatEnd.hidden=!watching||!(data.output?.playing||data.output?.busy);
    if(watching){
      const audio=data.output;
      const paused=data.task?.paused;
      floatPause.textContent=paused?"继续":"暂停";
      const label=audio.playing?(paused?"已暂停":audio.speaker?"播放中":"静音预览"):
          audio.busy?"正在准备语音":audio.route==="text"?"已回退文字":audio.route==="stopped"?"已打断":"预览结束";
      preview.textContent=label+(audio.playing?" · "+audio.position.toFixed(1)+" 秒":"");
    }
    if(wait&&tab!==1)flash("桌面操作需在本机确认，请打开「桌面操作」。");
    for(const [i,b] of [...nav.children].entries()){
      b.disabled=!running;b.setAttribute("aria-pressed",String(i===tab));
    }
  }
  function render(){
    paint();main.replaceChildren();updater=null;
    if(!data.running){
      const start=section("开始使用本机交互","在这里管理桌面权限、语音和角色训练。启动后不会自动打开麦克风、外放或读取窗口。");
      start.append(line(btn("启动本机交互",()=>send("runtime.start",{},true),"ix-main","start")));
      main.append(start);
      if(data.logs?.length)main.append(info(data.logs[0].message));
      return;
    }
    updater=pages[tab][1](main,data,ui);
    if(updater)updater(data);
  }
  async function refresh(redraw=false){
    const id=++serial;
    clearTimeout(timer);
    try{
      const response=await api("state.get");
      if(id!==serial)return;
      if(!response.ok){flash(response.error,true);return;}
      const changed=response.running!==data.running;
      data=response;
      if(root.open&&(redraw||changed))render();
      else{
        paint();
        if(root.open&&updater)updater(data);
      }
    }catch(err){flash(err.message,true);}
    finally{
      const livePreview=watching&&(data.output?.busy||data.output?.playing);
      if(id===serial&&(root.open||data.running))timer=setTimeout(()=>refresh(),root.open&&data.desktop?.grants?.length?170:livePreview?260:root.open?950:1800);
    }
  }
  root.onclose=()=>{paint();};
  document.addEventListener("keydown",e=>{
    if(watching&&e.key==="Escape"&&!root.open){e.preventDefault();openConsole();}
  });
  return ()=>{
    watching=false;
    if(!root.open)root.showModal();
    if(data.desktop?.pending)tab=1;
    render();refresh(true);
  };
}
