import {el} from "./api.js";

// capture.begin 先分配令牌。采集线程打开设备并收到首帧后才算开始。
export const receivingLive=s=>!!s.token&&!s.ended&&s.meter?.mode==="live"&&
  !s.meter.error&&!!s.meter.open&&s.meter.samples>0;

async function releaseAttempt(call,token,note){
  // 打开设备可能在 begin 返回之前失败。采集线程会自行撤权，并轮换 epoch。
  let fresh;
  try{fresh=await call("session.capabilities");}
  catch(error){
    if(!token)throw error;
    return call("capture.cancel",{token});
  }
  if(!token||fresh.token!==token||fresh.note!==note)return fresh;
  try{return await call("capture.cancel",{token});}
  catch(error){
    // 读取状态到提交取消之间，采集线程也可能已经停止。
    fresh=await call("session.capabilities");
    if(fresh.token===token)throw error;
    return fresh;
  }
}

export async function confirmLive({call,caps,selected,note,title,option,signal}){
  const {devices}=await call("capture.devices");
  if(signal.aborted)return null;
  const modal=el("dialog","voice-ask voice-live");
  modal.setAttribute("aria-label","实时对话");
  const mic=el("select"),info=el("div","voice-feedback");
  info.setAttribute("role","status");
  mic.setAttribute("aria-label","本次麦克风");
  for(const row of devices)mic.add(new Option(row.name,row.id));
  mic.value=selected;
  const auto=option("明确在跟 Vivian 说话时自动发送（可能计费）"),
    out=option("允许扬声器朗读中文回答");
  const cancel=el("button","","取消"),start=el("button","ix-main","本次开启");
  modal.append(el("strong","","实时对话"),
    el("p","","本次目标 · "+title+"。不确定的内容仅供核对。切换对话会停止收音。"),
    el("span","voice-label","本次麦克风"),mic,info,auto.item,out.item,cancel,start);

  function feedback(text,error=false){
    info.textContent=text;
    info.toggleAttribute("data-error",error);
  }
  function suggest(meter){
    if(meter?.reason===3||meter?.error!=="Open"||meter.device!==-1||
       mic.value!=="-1"||!devices.some(d=>d.id===-2))return false;
    mic.value="-2";
    const cause=meter.message||"WinMM 无法打开默认麦克风"+(meter.code!=null?"（错误 "+meter.code+"）":"");
    feedback(cause+"。已在本次对话选中共享模式，确认后重试。",true);
    return true;
  }
  let blocked=false;
  function lock(pending){
    mic.disabled=auto.check.disabled=out.check.disabled=pending||blocked;
    start.disabled=pending||blocked||mic.selectedIndex<0;
    start.textContent=pending?"正在连接…":"本次开启";
  }
  if(mic.selectedIndex<0)feedback(devices.length?"原麦克风已不可用，请重新选择。":"未找到麦克风，请检查连接后重新打开。",true);
  else suggest(caps.meter);
  mic.onchange=()=>{if(!mic.disabled){feedback("");lock(false);}};
  lock(false);
  document.body.append(modal);
  modal.showModal();
  return new Promise(resolve=>{
    let pending=false,cancelled=false;
    function finish(result){
      signal.removeEventListener("abort",stop);
      modal.close();modal.remove();resolve(result);
    }
    function stop(){
      cancelled=true;
      if(!pending)return finish(null);
      cancel.disabled=true;
      feedback("正在取消本次收音…");
    }
    signal.addEventListener("abort",stop,{once:true});
    cancel.onclick=stop;
    modal.oncancel=e=>{e.preventDefault();stop();};
    start.onclick=async()=>{
      if(pending||cancelled||start.disabled||mic.selectedIndex<0)return;
      pending=true;
      lock(true);
      feedback("正在等待麦克风输入…");
      let token="",result;
      try{
        result=await call("capture.begin",{epoch:caps.epoch,mode:"live",note,confirm:true,
          automatic:auto.check.checked,speaker:out.check.checked,device:Number(mic.value)});
        token=result.token;
        const deadline=performance.now()+10000;
        while(!cancelled&&token&&result.token===token&&result.note===note&&!result.ended&&
              !result.meter?.error&&result.meter?.mode==="live"){
          if(receivingLive(result))return finish({...result,deviceLabel:mic.selectedOptions[0].text});
          if(result.meter.opening_slow)feedback(result.meter.message,true);
          if(performance.now()>=deadline)throw Error("启动超时，未收到麦克风数据。请检查设备或换一个输入。");
          await new Promise(done=>setTimeout(done,140));
          if(!cancelled)result=await call("session.capabilities");
        }
        throw Error(result.meter?.error&&result.meter.message||result.reason||"本次收音已停止，请重新确认。");
      }catch(error){
        auto.check.checked=out.check.checked=false;
        try{
          caps=await releaseAttempt(call,token,note);
        }catch{
          feedback("暂时无法核对收音状态。请关闭此窗口，并在快捷栏点「停止」。",true);
          cancel.disabled=false;pending=false;blocked=true;lock(false);
          return;
        }
        if(cancelled)return finish(null);
        blocked=!caps.epoch||caps.running===false||!!caps.token;
        if(blocked)feedback(caps.token?"收音已切换，请关闭此窗口后核对。":"本机交互已停止，请重新打开实时对话。",true);
        else if(!suggest(result?.meter))feedback(error.message,true);
        pending=false;lock(false);
      }
    };
  });
}
