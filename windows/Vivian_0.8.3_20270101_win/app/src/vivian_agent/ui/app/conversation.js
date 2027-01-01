import {el,post,toast} from "./api.js";
import {findMessages} from "./chat-find.js";
import {historyLayout} from "./history-layout.js";
import {copyButton} from "./session-text.js";
import {icon} from "./desktop-icons.js";
import {on} from "./store.js";

export function conversationView(current,switchTab,hasReply) {
  const $=id=>document.getElementById(id);
  const rail=$("history-rail"), peek=$("history-peek"), host=$("chat-messages");
  const panel=$("summary-panel"), list=$("summary-list"), generate=$("summary-generate"), status=$("summary-status");
  const layout=historyLayout(host);
  const latest=$("jump-latest");
  const pending=new Set();
  const counter=$("summary-count");
  const empty=$("summary-empty");
  empty.append(icon("notes"));
  let unread=false,anchor=null,followOnFrame=false;
  latest.onclick=()=>{
    followOnFrame=false;
    anchor=pinned=null;
    host.scrollTop=host.scrollHeight;
    schedule();
  };
  let turns=[], active=-1, pinned=null, frame=0, ticket=0, version=null;
  // 不保留旧页面的元素和问答。离开时记录数字位置，回到底部即丢弃，窗口关闭后自然释放。
  const places=new Map();
  const find=findMessages(()=>{
    // 在查找栏改变视口的同一帧，用户主动跳转优先于上次记录的页尾。
    followOnFrame=false;
    places.delete(host.dataset.node);
    anchor=pinned=null;
    schedule();
  });
  function rememberPlace(){
    const id=host.dataset.node;
    if(!id || !anchor || !turns.length)return;
    places.delete(id);
    if(anchor.bottom)return;
    places.set(id,{index:anchor.index,offset:anchor.offset,count:turns.length,unread});
    if(places.size>48)places.delete(places.keys().next().value);
  }
  function resumePlace(){
    const id=host.dataset.node,place=places.get(id);
    if(!place || !host.clientHeight)return;
    places.delete(id);
    if(turns.length<place.count)return;
    const row=turns[place.index].row;
    host.scrollTop+=row.getBoundingClientRect().top-host.getBoundingClientRect().top-place.offset;
    pinned={index:place.index,top:host.scrollTop};
    unread=place.unread || turns.length>place.count;
  }
  function reset(){
    followOnFrame=false;
    rememberPlace();
    find.update(false);
    ++ticket;
    turns=[]; active=-1; anchor=pinned=version=null;
    rail.replaceChildren();
    list.replaceChildren();
    counter.textContent="";
    empty.hidden=true;
    delete status.dataset.state;
    status.textContent="";
    unread=false;
    latest.hidden=peek.hidden=rail.hidden=panel.hidden=true;
  }
  function highlight(index){
    if(index===active)return;
    const previous=rail.children[active];
    if(previous){previous.removeAttribute("aria-current");previous.tabIndex=-1;}
    active=index;
    const button=rail.children[index];
    if(!button)return;
    button.tabIndex=0;
    button.setAttribute("aria-current","true");
    if(!rail.matches(":hover,:focus-within") && (button.offsetTop<rail.scrollTop ||
        button.offsetTop+button.offsetHeight>rail.scrollTop+rail.clientHeight))
      rail.scrollTop=button.offsetTop-rail.clientHeight/2;
  }
  function visibleTurn(top,remaining){
    if(pinned && Math.abs(host.scrollTop-pinned.top)<1)return pinned.index;
    pinned=null;
    if(remaining<2 && host.scrollTop>0)return turns.length-1;
    let low=0,high=turns.length;
    while(low<high){
      const mid=(low+high)>>1;
      if(turns[mid].row.getBoundingClientRect().top>top)high=mid;
      else low=mid+1;
    }
    return Math.max(0,low-1);
  }
  function track(){
    frame=0;
    const follow=followOnFrame;
    followOnFrame=false;
    layout.measure();
    const height=host.clientHeight;
    if(!height)return;
    if(follow){
      anchor=pinned=null;
      host.scrollTop=host.scrollHeight;
    }else if(turns.length && !anchor)resumePlace();
    const width=host.clientWidth,top=host.getBoundingClientRect().top;
    // 宽度改变会让每一轮重新折行。恢复轮次相对视口的位置，不能复用绝对 scrollTop。
    if(anchor && (height!==anchor.height || width!==anchor.width)){
      const row=turns[anchor.index]?.row;
      if(anchor.bottom)host.scrollTop=host.scrollHeight;
      else if(row)host.scrollTop+=row.getBoundingClientRect().top-top-anchor.offset;
      if(pinned && pinned.index===anchor.index)pinned.top=host.scrollTop;
    }
    const remaining=host.scrollHeight-height-host.scrollTop;
    if(remaining<10)unread=false;
    latest.hidden=!turns.length || remaining<(unread?10:100);
    const label=unread?"有新消息":"回到最新";
    if(latest.textContent!==label)latest.textContent=label;
    if(!turns.length){anchor=null;return;}
    const index=visibleTurn(top+32,remaining);
    const offset=turns[index].row.getBoundingClientRect().top-top;
    anchor={width,height,index,offset,bottom:remaining<2&&!pinned};
    highlight(index);
  }
  function schedule(){if(!frame)frame=requestAnimationFrame(track);}
  host.addEventListener("scroll",schedule,{passive:true});
  window.addEventListener("resize",schedule);
  new ResizeObserver(schedule).observe(host);
  function jump(round,saved=false){
    if(!Number.isInteger(round) || round<1)return;
    if(!host.clientHeight)switchTab("chat");
    const index=saved?turns.findIndex(item=>item.round===round):round-1;
    const row=turns[index]?.row;
    if(!row || !host.clientHeight)return toast("当前会话找不到这轮问答。","warn");
    followOnFrame=false;
    places.delete(host.dataset.node);
    host.scrollTop+=row.getBoundingClientRect().top-host.getBoundingClientRect().top-18;
    pinned={index,top:host.scrollTop};
    anchor=null;
    schedule();
    highlight(index);
    peek.hidden=true;
    if(!matchMedia("(prefers-reduced-motion: reduce)").matches && document.documentElement.dataset.motion!=="false")
      row.animate([{backgroundColor:"var(--accent-weak)"},{backgroundColor:"transparent"}],{duration:850});
  }
  function preview(i){
    const item=turns[i], button=rail.children[i];
    if(!item || !button)return;
    peek.replaceChildren(el("strong","",item.question.slice(0,160)),el("p","",item.answer.slice(0,300)||"等待回复"));
    peek.hidden=false;
    const y=button.getBoundingClientRect().top-host.getBoundingClientRect().top;
    peek.style.top=Math.max(5,Math.min(y-16,host.clientHeight-peek.offsetHeight-5))+"px";
  }
  function marker(item,i){
    const button=el("button","history-mark");
    button.type="button";
    button.tabIndex=-1;
    button.setAttribute("aria-controls",host.id);
    button.setAttribute("aria-label","第 "+(i+1)+" 轮 · "+item.question.slice(0,80));
    button.onmouseenter=button.onfocus=()=>preview(i);
    button.onmouseleave=button.onblur=()=>{peek.hidden=true;};
    button.onclick=()=>jump(i+1);
    button.onkeydown=e=>{
      if(e.key==="Escape")peek.hidden=true;
      if(["ArrowUp","ArrowDown","Home","End"].includes(e.key)){
        e.preventDefault();
        const to={ArrowUp:i-1,ArrowDown:i+1,Home:0,End:turns.length-1}[e.key];
        rail.children[to]?.focus();
      }
    };
    return button;
  }
  function update(messages,added=false,follow=false){
    followOnFrame ||= follow;
    unread ||= added;
    const rows=host.querySelectorAll(":scope > .chat-msg.user");
    const next=[];
    let round=0;
    for(const message of messages){
      if(message.role==="user")next.push({question:message.text,answer:"",row:rows[next.length],
        round:message.unsaved?null:++round});
      if(message.role==="agent" && next.length)next.at(-1).answer=message.text;
    }
    // 只增减变化的刻度。保留焦点与读到的位置，跳转仍按实际保存的轮次定位。
    let first=0;
    while(first<next.length && next[first].question===turns[first]?.question)first++;
    if(first!==next.length || next.length!==turns.length){
      peek.hidden=true;
      if(active>=first)active=-1;
      if(anchor && anchor.index>=first)anchor=null;
      if(pinned && pinned.index>=first)pinned=null;
      rail.hidden=!next.length;
      while(rail.children.length>first)rail.lastElementChild.remove();
      const marks=document.createDocumentFragment();
      for(let i=first;i<next.length;i++)marks.append(marker(next[i],i));
      rail.append(marks);
    }
    const firstDraw=!turns.length;
    turns=next;
    if(firstDraw)resumePlace();
    find.update(messages.length>0);
    schedule();
  }
  function entry(item,i){
    const article=el("article","summary-entry"), header=el("header");
    article.dataset.summary=item.id;
    const time=el("time","",new Date(item.created_at).toLocaleString("zh-CN",{hour12:false}));
    time.dateTime=item.created_at;
    const back=el("button","","回到第 "+item.through+" 轮 ↗");
    back.type="button";
    back.onclick=()=>jump(item.through,true);
    header.append(el("b","",String(i+1).padStart(2,"0")),time,back);
    const foot=el("footer");
    foot.append(el("small","",item.model+" · 已总结 "+item.covered+" / "+item.total+" 轮"),copyButton(item.text,"复制总结"));
    article.append(header,el("p","",item.text),foot);
    return article;
  }
  function busy(value,loading=false){
    generate.disabled=value || loading || !hasReply();
    generate.setAttribute("aria-busy",String(value));
    const text=value?"总结中…":"生成总结";
    if(generate.textContent!==text)generate.textContent=text;
    generate.title=hasReply()?"仅总结当前会话":"先完成一轮问答";
  }
  async function refresh(create=false){
    const node=current();
    if(!node || panel.hidden || pending.has(node) || (create && !hasReply()))return;
    const own=++ticket;
    if(create){pending.add(node);busy(true);status.textContent="";empty.hidden=true;}
    const result=await post("/desktop/conversation",create?{node,action:"generate",confirm:true}:{node,action:"list"});
    if(create)pending.delete(node);
    if(node!==current() || panel.hidden || own!==ticket)return;
    busy(!!result.busy);
    if(!result.ok){
      if(!create){
        version=null;
        list.replaceChildren();
        counter.textContent="";
        generate.disabled=true;
      }
      status.dataset.state="error";
      empty.hidden=true;
      status.textContent=result.error||"读取总结失败";
      return;
    }
    const last=(result.items.at(-1)?.id || "empty")+"-"+result.items.length+"-"+hasReply()+"-"+!!result.busy;
    if(version===last)return;
    version=last;
    const count=result.items.length;
    counter.textContent=count?count+" 条":"";
    empty.hidden=!!count || !!result.busy;
    status.dataset.state=count?"ready":"empty";
    status.textContent=count?"":result.busy?"正在生成会话总结…":hasReply()?
      "还没有总结。生成后会按时间顺序保存在这里。":"还没有总结。先完成一轮问答。";
    let index=0;
    while(index<count && list.children[index]?.dataset.summary===result.items[index].id)index++;
    while(list.children.length>index)list.lastElementChild.remove();
    const additions=document.createDocumentFragment();
    for(;index<count;index++)additions.append(entry(result.items[index],index));
    list.append(additions);
    if(create)list.scrollTop=list.scrollHeight;
  }
  function showSummaries(show){
    peek.hidden=true;
    panel.hidden=!show;
    if(show){
      busy(pending.has(current()),version===null);
      refresh();
    }
  }
  generate.onclick=()=>refresh(true);
  setInterval(()=>{if(!panel.hidden&&!document.hidden&&panel.offsetWidth)refresh();},4000);
  on("conversation-command",({node,command})=>{
    if(current()!==node)return;
    if(command.op==="jump")jump(command.round,true);
    if(command.op==="summarize" && !panel.hidden)refresh();
  });
  return {reset,update,showSummaries,closeFind:find.close,layout};
}
