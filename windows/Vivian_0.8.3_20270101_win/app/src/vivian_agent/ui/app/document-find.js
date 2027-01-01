// 文件与笔记共享一条查找栏，仅检查当前控件中的文本。退出或换源即释放索引。
import {icon,$} from "./desktop-icons.js";
import {on} from "./store.js";
import {matchText,findRange,reveal} from "./text-search.js";

// WebEngine 设置 textarea 的选区后不一定滚动。只在定位时测量换行，不改变输入和撤销记录。
function selectInEditor(editor,start,length){
  editor.focus({preventScroll:true});
  editor.setSelectionRange(start,start+length);
  if(editor.scrollHeight<=editor.clientHeight)return;
  const style=getComputedStyle(editor),probe=document.createElement("div"),hit=document.createElement("span");
  probe.setAttribute("aria-hidden","true");
  probe.style.cssText="position:fixed;left:0;top:0;visibility:hidden;pointer-events:none;contain:layout style paint";
  for(const key of ["fontFamily","fontStyle","fontSize","fontWeight","lineHeight","letterSpacing","wordSpacing",
    "wordBreak","overflowWrap","whiteSpace","tabSize","textIndent","direction"])probe.style[key]=style[key];
  probe.style.width=(editor.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight))+"px";
  const text=editor.value,end=start+length,stop=text.indexOf("\n",end);
  hit.textContent=text.slice(start,end);
  probe.append(text.slice(0,start),hit,text.slice(end,stop<0?undefined:stop));
  document.body.append(probe);
  try{
    const y=hit.getBoundingClientRect().top-probe.getBoundingClientRect().top+parseFloat(style.paddingTop);
    const height=parseFloat(style.lineHeight);
    if(y<editor.scrollTop+height||y+height>editor.scrollTop+editor.clientHeight)
      editor.scrollTop=Math.max(0,y-editor.clientHeight*.36);
  }finally{probe.remove();}
}

export function documentFind(){
  const file=$("file-preview-body"),editor=$("md-editor"),reader=$("md-preview");
  const bar=$("document-find"),query=$("document-query"),count=$("document-hits");
  const prev=$("document-prev"),next=$("document-next");
  const name="vivian-document";
  let target,trigger,matches=[],index=-1,more=false,frame=0;
  function reposition(){
    if(!target||!target.clientHeight||target===editor||index<0||frame)return;
    const match=matches[index];
    if(!match?.node.isConnected)return;
    const range=findRange(match);
    if(range)reveal(range,match.node,target);
  }
  const resize=new ResizeObserver(reposition);
  function close(focus=false){
    if(!target)return;
    const previous=target;
    resize.disconnect();
    target=null;
    cancelAnimationFrame(frame);
    frame=0;
    CSS.highlights?.delete(name);
    matches=[];
    index=-1;
    query.value=count.textContent="";
    bar.hidden=true;
    trigger.setAttribute("aria-expanded","false");
    if(focus)previous.focus({preventScroll:true});
  }
  function describe(){
    prev.disabled=next.disabled=!matches.length;
    const total=matches.length+(more?"+":"");
    count.textContent=!matches.length?(query.value?"未找到":""):index<0?total+" 处":(index+1)+" / "+total;
  }
  function go(direction){
    if(frame)scan();
    if(!matches.length)return;
    if(index<0){
      const start=editor.selectionStart;
      const first=matches.findIndex(m=>m.start>=start);
      index=direction<0?(first<=0?matches.length-1:first-1):Math.max(first,0);
    }else index=(index+direction+matches.length)%matches.length;
    const match=matches[index];
    if(target===editor){
      selectInEditor(editor,match.start,match.length);
    }else{
      const range=findRange(match);
      if(!range)return;
      if(CSS.highlights && window.Highlight)CSS.highlights.set(name,new Highlight(range));
      reveal(range,match.node,target);
    }
    describe();
  }
  function scan(){
    cancelAnimationFrame(frame);
    frame=0;
    if(!target)return;
    CSS.highlights?.delete(name);
    const raw=target===editor?editor.value:target===file?file.textContent:undefined;
    const blocks=target===reader?reader.querySelectorAll(":scope > .chat-text"):[target];
    ({matches,more}=matchText(query.value,blocks,raw));
    index=-1;
    if(matches.length&&target!==editor){index=0;go(0);}
    else describe();
  }
  function changed(e){
    if(target&&!e.isComposing&&!frame)frame=requestAnimationFrame(scan);
  }
  function show(button){
    const active=button===$("file-find")?file:editor.hidden?reader:editor;
    if(!active.clientHeight||button.disabled)return;
    if(target!==active){
      close();
      target=active;
      trigger=button;
      (target===file?file:$("editor-body")).before(bar);
      query.placeholder=target===file?"查找文件内容":target===editor?"查找正文，回车定位":"查找笔记预览";
      query.setAttribute("aria-label",query.placeholder);
      trigger.setAttribute("aria-expanded","true");
      bar.hidden=false;
      if(target!==editor)resize.observe(target);
      scan();
    }
    query.focus();
    query.select();
  }
  for(const button of [$("note-find"),$("file-find")]){
    button.append(icon("search"));
    button.onclick=()=>trigger===button&&target?close(true):show(button);
  }
  for(const [button,key,step] of [[prev,"up",-1],[next,"down",1],[$("document-close"),"close",0]]){
    button.append(icon(key));
    button.onclick=()=>step?go(step):close(true);
  }
  query.addEventListener("input",changed);
  query.addEventListener("compositionend",changed);
  editor.addEventListener("input",e=>{if(target===editor)changed(e);});
  document.addEventListener("keydown",e=>{
    if(e.defaultPrevented||e.isComposing||e.keyCode===229||e.altKey||e.metaKey||
      document.querySelector("dialog[open],#modal.on,#palette.on"))return;
    if(e.ctrlKey&&e.shiftKey&&e.key.toLowerCase()==="f"){
      const button=file.clientHeight?$("file-find"):$("note-find");
      if(!button.offsetWidth||button.disabled)return;
      show(button);
    }else if(target && (bar.contains(e.target)||e.target===target||target.contains(e.target))){
      if(e.key==="Escape")close(true);
      else if(e.key==="F3"||e.key==="Enter"&&e.target===query)go(e.shiftKey?-1:1);
      else return;
    }else return;
    e.preventDefault();
  });
  on("note-selected",()=>close());
  on("open-file",()=>close());
  on("preview-closed",()=>close());
  on("view-changed",view=>{if(view!=="notes")close();});
  return {close,reposition,refresh(node){if(node===target)scan();}};
}
