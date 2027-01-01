// 房间私信和普通消息共用当前窗口的草稿。接收人随草稿切换，绝不把失效的私信退回全体。
import {el} from "./api.js";
import {bindComposer,draftBuffer,setDraft} from "./composer.js";
import {icon} from "./desktop-icons.js";

const $=key=>document.getElementById("hv-"+key);

export function hiveChat({label,command,form,button}){
  const host=$("messages"),input=$("input"),send=$("compose").querySelector("button");
  const to=$("to"),kind=$("kind"),hint=$("audience");
  const drafts=draftBuffer(input),destinations=new Map();
  let room=null,options="",sending=false,seenRoom="",rendered="",count=60;
  const nodes=new Map();

  function sync(){
    const target=to.value;
    const valid=!!room && (target==="*" || !!room.seats[target]);
    send.disabled=!valid || sending || room.status==="completed" || !input.value.trim();
    send.setAttribute("aria-busy",String(sending));
    const direct=target!=="*";
    const text=!valid?"收件人已变更，请重新选择":direct?"私信 · 仅你和"+label(target)+"可见":"全体成员可见";
    const tip=text+(room?.status==="paused"?" · 发送将继续协作":"");
    if(hint.textContent!==tip)hint.textContent=tip;
    hint.classList.toggle("hv-private",direct);
    $("compose").classList.toggle("hv-invalid",!valid);
  }

  function select(next){
    const changed=next.id!==room?.id;
    if(changed && room){
      if(input.value)destinations.set(room.id,{target:to.value,kind:kind.value});
      else destinations.delete(room.id);
    }
    const dest=changed?destinations.get(next.id):{target:to.value,kind:kind.value};
    room=next;
    const seats=Object.entries(next.seats).map(([id,s])=>[id,s.name]);
    const key=JSON.stringify(seats);
    if(changed || key!==options){
      options=key;
      to.replaceChildren(new Option("全体成员","*"),...seats.map(([id,n])=>new Option(n,id)));
      const target=dest?.target??"*";
      if(target!=="*"&&!room.seats[target]){
        const missing=new Option("重新选择接收人",target);
        missing.disabled=true;
        to.add(missing);
      }
      to.value=target;
      kind.value=dest?.kind||"message";
    }
    if(changed){
      drafts.select(room.id);
      destinations.delete(room.id);
      nodes.clear();
      host.replaceChildren();
      rendered="";
      count=60;
    }
    sync();
  }

  function rowFor(m,prior,done){
    const row=el("article","hv-message");
    row.classList.toggle("mine",m.actor==="human");
    row.dataset.message=m.seq;
    const header=el("header"),time=el("time");
    const date=new Date(m.at*1000);
    time.textContent=date.toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit",hour12:false});
    time.title=date.toLocaleString("zh-CN");
    const author=el("strong","",label(m.actor));
    header.append(author);
    if(m.to!=="*"){
      const recipient=el("span","hv-private");
      recipient.append(icon("shield"),"私信给 "+label(m.to));
      header.append(recipient);
    }else if(m.mentions?.length){
      header.append(el("span","hv-mentions",m.mentions.map(id=>"@"+label(id)).join(" ")));
    }
    if(m.kind==="question")header.append(el("span","hv-question",m.open?"提问":"已结束的提问"));
    if(m.reply_to && prior)header.append(el("small","","回复 #"+prior.seq));
    header.append(time,el("small","","#"+m.seq));
    row.append(header,el("div","hv-content",m.kind==="withdraw"?"已撤回提问":m.content));
    if(m.open && !done){
      if(m.actor==="human")row.append(button("撤回提问",()=>command("send",{kind:"withdraw",reply_to:m.id})));
      else row.append(button("回复",()=>form("回答提问",
        [["content",m.to==="*"?"回答 · 全体成员可见":"私信回答 · 仅你和"+label(m.actor)+"可见"]],
        data=>command("send",{...data,kind:"answer",reply_to:m.id}))));
    }
    return row;
  }

  function messages(){
    const rows=room.messages,done=room.status==="completed";
    const version=[room.id,room.revision,rows.length,options,done,count].join("|");
    if(version===rendered)return;
    rendered=version;
    const newer=seenRoom!==room.id;
    const follow=newer||host.scrollHeight-host.clientHeight-host.scrollTop<60;
    seenRoom=room.id;
    const byId=new Map(rows.map(m=>[m.id,m]));
    // 上翻阅读期间不淘汰首行。消息窗口向后增长，回到底部再收拢。
    const first=nodes.keys().next().value;
    const visibleStart=follow?-1:rows.findIndex(m=>m.id===first);
    let start=Math.max(0,rows.length-count);
    if(visibleStart!==-1)start=Math.min(start,visibleStart);
    const display=rows.slice(start);
    const wanted=new Set(display.map(m=>m.id));
    const more=host.querySelector(".hv-earlier");
    const anchor=nodes.get(first)?.row;
    const top=anchor?.offsetTop;
    if(start){
      const b=more||button("",()=>{count=nodes.size+60;messages();},"hv-earlier");
      b.textContent="查看更早的消息 · "+start;
      b.dataset.number=start;
      if(!more)host.prepend(b);
    }else more?.remove();
    const next=new Map();
    for(const [id,item] of nodes)if(!wanted.has(id))item.row.remove();
    let cursor=host.querySelector(".hv-message");
    if(display.length)host.querySelector(".hv-no-messages")?.remove();
    for(const m of display){
      const prior=nodes.get(m.id);
      const signature=JSON.stringify([m.open,m.kind,m.content,m.to,m.actor,m.mentions,m.reply_to,done,options]);
      const row=prior?.signature===signature?prior.row:rowFor(m,byId.get(m.reply_to),done);
      if(prior && prior.row===cursor && prior.row!==row){
        cursor.replaceWith(row);
        cursor=row.nextElementSibling;
      }else if(row!==cursor)host.insertBefore(row,cursor);
      else cursor=cursor.nextElementSibling;
      next.set(m.id,{row,signature});
    }
    for(const [id,item] of nodes)if(next.get(id)?.row!==item.row)item.row.remove();
    nodes.clear();
    next.forEach((item,id)=>nodes.set(id,item));
    if(!rows.length && !host.childElementCount)host.append(el("p","hv-no-messages","还没有消息，可以先给团队留一句话。"));
    if(follow)host.scrollTop=host.scrollHeight;
    else if(anchor?.isConnected)host.scrollTop+=anchor.offsetTop-top;
  }

  function show(next,active,done){
    select(next);
    for(const [control,selected] of [[$("board"),!active],[$("chat"),active]]){
      control.classList.toggle("selected",selected);
      control.setAttribute("aria-pressed",String(selected));
    }
    const caption="对话"+(room.messages.length?" · "+room.messages.length:"")+(room.unread?"（"+room.unread+" 未读）":"");
    if($("chat").textContent!==caption||!$("chat").firstElementChild)$("chat").replaceChildren(icon("discussion"),caption);
    $("tasks").hidden=active;
    $("filters").hidden=active||!Object.keys(room.tasks).length;
    $("discussion").hidden=!active;
    $("compose").hidden=done;
    if(active)messages();
  }

  bindComposer(input,()=>$("compose").requestSubmit());
  input.addEventListener("input",sync);
  to.onchange=kind.onchange=sync;
  $("compose").onsubmit=async event=>{
    event.preventDefault();
    sync();
    if(send.disabled)return;
    const content=input.value,target=to.value,id=room.id;
    const mentions=target==="*"?Object.keys(room.seats).filter(s=>content.includes("@"+label(s))):[];
    sending=true;
    sync();
    try{
      if(await command("send",{content,to:target,mentions,kind:kind.value}) && room.id===id){
        if(input.value===content)setDraft(input,"");
        host.scrollTop=host.scrollHeight;
      }
    }finally{sending=false;sync();}
  };
  return {show};
}
