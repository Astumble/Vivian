// 本地查找仅匹配已显示的问答正文。用 Range 标出文本，不改 DOM、不检索执行日志或记忆。
import {icon,$} from "./desktop-icons.js";
import {on} from "./store.js";
import {matchText,findRange,reveal} from "./text-search.js";

const highlight="vivian-find";

export function findMessages(beforeReveal){
  const open=$("find-chat"),bar=$("chat-find"),host=$("chat-messages");
  const input=$("find-message"),count=$("find-count"),prev=$("find-prev"),next=$("find-next");
  let matches=[],index=0,selected=null,frame=0,more=false;
  for(const [node,key] of [[open,"search"],[prev,"up"],[next,"down"],[$("find-close"),"close"]])node.append(icon(key));
  function clear(){
    selected?.classList.remove("found-message");
    selected=null;
    CSS.highlights?.delete(highlight);
  }
  function select(offset=0,scroll=true){
    clear();
    const size=matches.length;
    prev.disabled=next.disabled=!size;
    if(!size){
      count.textContent=input.value.trim()?"未找到":"";
      return;
    }
    index=(index+offset+size)%size;
    const {row,node}=matches[index],range=findRange(matches[index]);
    if(!range)return;
    selected=row;
    selected.classList.add("found-message");
    if(CSS.highlights && window.Highlight)CSS.highlights.set(highlight,new Highlight(range));
    count.textContent=(index+1)+" / "+size+(more?"+":"");
    if(scroll){
      beforeReveal();
      reveal(range,node,host);
    }
  }
  function search(jump=true){
    if(bar.hidden)return;
    const query=input.value.trim();
    const previous=matches[index];
    const bodies=host.querySelectorAll(".chat-msg:is(.user,.agent) > .chat-text");
    ({matches,more}=matchText(query,bodies));
    index=jump?0:Math.max(0,matches.findIndex(item=>item.node===previous?.node && item.start===previous.start));
    select(0,jump);
  }
  function close(focus=false){
    if(bar.hidden)return;
    clear();
    cancelAnimationFrame(frame);
    frame=0;
    matches=[];
    input.value=count.textContent="";
    bar.hidden=true;
    open.setAttribute("aria-expanded","false");
    if(focus)open.focus({preventScroll:true});
  }
  function show(){
    bar.hidden=false;
    open.setAttribute("aria-expanded","true");
    input.focus();
    input.select();
    search(false);
  }
  function update(any){
    open.hidden=!any;
    if(!any)close();
    else if(!bar.hidden)search(false);
  }
  function move(direction){
    if(frame){cancelAnimationFrame(frame);frame=0;search();}
    select(direction);
  }
  prev.onclick=()=>move(-1);
  next.onclick=()=>move(1);
  open.onclick=()=>bar.hidden?show():close(true);
  $("find-close").onclick=()=>close(true);
  input.oninput=e=>{
    if(e.isComposing || frame)return;
    frame=requestAnimationFrame(()=>{frame=0;search();});
  };
  input.addEventListener("compositionend",()=>search());
  bar.onkeydown=e=>{
    if(e.isComposing || e.keyCode===229)return;
    if(e.key==="Escape")close(true);
    else if(e.key==="Enter" && e.target===input)move(e.shiftKey?-1:1);
    else return;
    e.preventDefault();
    e.stopPropagation();
  };
  document.addEventListener("keydown",e=>{
    if(e.defaultPrevented||e.isComposing||!e.ctrlKey||!e.shiftKey||e.altKey||e.key.toLowerCase()!=="f" ||
        !open.offsetWidth || document.querySelector("dialog[open],#modal.on,#palette.on"))return;
    e.preventDefault();
    show();
  });
  on("view-changed",view=>{if(view!=="notes")close();});
  on("open-file",()=>close());
  return {close,update};
}
