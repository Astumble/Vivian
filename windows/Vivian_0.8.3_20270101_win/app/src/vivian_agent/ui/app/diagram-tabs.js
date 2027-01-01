// One persistent workspace tree. Each diagram has its own editor state and save queue.
// Only the parent can request a document key; no disk path is taken from a URL.
import {el,toast} from "./api.js";
import {state,on,emit} from "./store.js";
import {flushNote,runningNotes} from "./notes.js";
import {icon} from "./desktop-icons.js";

const $=id=>document.getElementById(id);
const norm=path=>path.replaceAll("\\","/").replace(/\/$/,"").toLowerCase();
const rootTitle=()=>state.project==="workspace"?"工作区流程图":state.project;
const tabs=new Map();
let current,strip,view,tools,studio,empty,primary,rootClosed=false;

export function initDiagramPage(setView){
  const host=window.frameElement;
  if(!host)return;
  const update=()=>host.dispatchEvent(new Event("diagram-tools"));
  const observer=new MutationObserver(update);
  observer.observe(document.querySelector(".flow-header"),{attributes:true,subtree:true,attributeFilter:["hidden","disabled"]});
  on("view-changed",update);
  document.addEventListener("keydown",e=>{
    if(e.ctrlKey&&!e.shiftKey&&!e.altKey&&!e.isComposing&&e.key.toLowerCase()==="w"){
      e.preventDefault();
      if(!e.repeat)host.dispatchEvent(new Event("diagram-close",{bubbles:true}));
    }
  });
  const selectionChanged=()=>host.dispatchEvent(new Event("diagram-focus"));
  for(const name of ["view-changed","workbench","note-selected"])on(name,selectionChanged);
  host.editor={
    get chat(){
      return state.view==="notes"&&state.notes.some(n=>n.id===state.selectedNoteId&&n.kind==="chat")
        ?state.selectedNoteId:null;
    },
    get view(){return state.view;},
    back:()=>setView("flow"),
    suspend(hidden){
      if(state.diagramSuspended===hidden)return;
      state.diagramSuspended=hidden;
      if(state.view==="flow")emit(hidden?"flow-map-closed":"flow-map-opened");
    },
    async flush(){
      if(runningNotes.size||document.querySelector("dialog[open],#modal.on"))return false;
      return await flushNote(state.selectedNoteId) && await state.flushLayout();
    }
  };
  update();
  selectionChanged();
}

function syncTools(){
  tools.replaceChildren();
  const frame=current?.frame;
  if(!frame?.editor)return;
  if(frame.editor.view!=="flow"){
    const back=el("button","btn","返回画布");
    back.onclick=()=>frame.editor.back();
    tools.append(back);
    return;
  }
  for(const [id,name,glyph] of [["note","查找节点","search"],["deliver","工作流交付","upload"],["add","添加节点","plus"]]){
    const control=frame.contentDocument.getElementById("flow-"+id);
    if(!control||control.hidden)continue;
    const proxy=el("button",id==="add"?"btn primary":"btn");
    proxy.title=name;
    proxy.setAttribute("aria-label",name);
    proxy.disabled=control.disabled;
    proxy.append(control.querySelector("svg")?.cloneNode(true)||icon(glyph),el("span",null,name));
    proxy.onclick=()=>control.click();
    tools.append(proxy);
  }
}

function draw(){
  strip.replaceChildren();
  const picker=$("flow-name"),multiple=tabs.size>1||!tabs.has(primary);
  view.classList.toggle("has-tabs",multiple);
  view.classList.toggle("child-diagram",current?.key!==primary);
  state.activeDiagram=current?.path||"";
  state.diagramSuspended=current?.key!==primary;
  strip.hidden=!multiple||!tabs.size;
  picker.textContent=multiple?"▾":state.project+"  ▾";
  picker.title=multiple?"打开流程图":state.project+" · 打开项目";
  picker.setAttribute("aria-label",picker.title);
  empty.hidden=!!current;
  for(const doc of tabs.values()){
    const item=el("div","diagram-tab");
    const tab=el("button","diagram-name",doc.title);
    tab.setAttribute("role","tab");
    tab.setAttribute("aria-selected",String(current===doc));
    tab.title=doc.title+" · "+doc.path;
    tab.onclick=()=>activate(doc);
    tab.onkeydown=e=>{
      if(!["ArrowLeft","ArrowRight","Home","End"].includes(e.key))return;
      e.preventDefault();
      const list=[...tabs.values()];
      const index=e.key==="Home"?0:e.key==="End"?list.length-1:
        (list.indexOf(doc)+(e.key==="ArrowLeft"?-1:1)+list.length)%list.length;
      activate(list[index]);
      strip.querySelector('[aria-selected="true"]')?.focus();
    };
    const close=el("button","close-diagram","×");
    close.title="关闭标签 "+doc.title+"（保留文件）";
    close.setAttribute("aria-label",close.title);
    close.onclick=()=>closeDiagram(doc).catch(err=>toast(err.message,"error"));
    item.append(tab,close);
    strip.append(item);
  }
  strip.querySelector('[aria-selected="true"]')?.parentElement.scrollIntoView({block:"nearest",inline:"nearest"});
  syncTools();
  emit("active-diagram");
}

function mount(doc){
  const frame=doc.frame=el("iframe","diagram-frame");
  frame.title=doc.title+" · 流程图";
  frame.addEventListener("diagram-focus",()=>{
    if(current===doc&&state.view==="flow")emit("inspector-selection");
  });
  frame.addEventListener("diagram-tools",()=>{
    if(doc===current)syncTools();
  });
  frame.onload=()=>{
    if(!frame.isConnected)return;
    frame.editor?.suspend(frame.hidden||state.view!=="flow");
    if(doc===current)syncTools();
  };
  frame.src="/?shell=1&diagram="+encodeURIComponent(doc.tab)+"#flow";
  view.append(frame);
}

function activate(doc,navigate=true){
  if(current!==doc && current?.key===primary)emit("flow-map-closed");
  current=doc;
  state.workspaceFolder=doc?.path&&doc.key.startsWith(primary+"/")?doc.path.slice(state.projectPath.length+1).split(/[\\/]/).slice(0,-1).join("/"):"";
  if(doc?.tab&&!doc.frame)mount(doc);
  for(const entry of tabs.values()){
    if(!entry.frame)continue;
    entry.frame.hidden=entry!==doc;
    entry.frame.editor?.suspend(entry!==doc);
  }
  draw();
  if(navigate)emit("open-project");
  else if(doc?.key===primary&&state.view==="flow")emit("flow-map-opened");
  if(navigate&&doc?.frame?.editor?.view==="notes")doc.frame.editor.back();
}

function show(result){
  const key=norm(result.path);
  if(result.current&&state.rootHidden)return toast("请先从回收站还原工作区流程图。");
  if(key===primary)rootClosed=false;
  if(!tabs.has(key)){
    if(!result.current&&!result.tab)return toast("无法连接流程图标签，请重新打开。","error");
    tabs.set(key,{...result,key,title:result.current?rootTitle():result.title});
  }
  activate(tabs.get(key));
  if(result.warning)toast(result.warning,"warn");
}

async function closeDiagram(doc,navigate=true){
  if(doc.closing)throw Error("正在关闭流程图，请稍候。");
  doc.closing=true;
  try{
    if(doc.frame){
      if(doc.frame.editor && !await doc.frame.editor.flush())
        throw Error("请先完成图内编辑、保存或运行中的任务。");
      const response=await studio({action:"close-tab",tab:doc.tab});
      if(!response.ok)throw Error(response.error);
      doc.frame.remove();
    }
    const list=[...tabs.values()],index=list.indexOf(doc);
    tabs.delete(doc.key);
    if(doc.key===primary)rootClosed=true;
    if(current===doc)activate(list[index+1]||list[index-1],navigate);
    else draw();
  }finally{doc.closing=false;}
}

// Close the affected views before a directory move. Never touch sibling paths.
export async function releaseDiagrams(relative){
  const key=norm(state.projectPath+(relative?"/"+relative:""));
  for(const doc of [...tabs.values()]){
    if(doc.key===key||(relative&&doc.key.startsWith(key+"/")))await closeDiagram(doc,false);
  }
}

export function initDiagramTabs(request){
  studio=request;
  state.diagramSelection=()=>current?.tab?{tab:current.tab,note:current.frame?.editor?.chat??null}:null;
  primary=norm(state.projectPath);
  view=$("view-flow");
  strip=el("div");
  strip.id="diagram-tabs";
  strip.setAttribute("role","tablist");
  strip.setAttribute("aria-label","已打开的流程图");
  $("flow-name").before(strip);
  tools=el("div","diagram-tools");
  $("flow-note").before(tools);
  empty=el("div","diagram-empty");
  const create=el("button","btn primary","新建流程图");
  create.onclick=()=>$("new-flow").click();
  empty.append(el("h2",null,"选择一张流程图"),el("p","muted","从左侧工作区打开，或在这里新建。"),create);
  view.append(empty);
  function catalog(){
    if(!state.rootHidden&&!tabs.has(primary)&&!rootClosed){
      tabs.set(primary,{path:state.projectPath,title:rootTitle(),key:primary});
    }
    if(tabs.has(primary))tabs.get(primary).title=rootTitle();
    if(state.rootHidden)tabs.delete(primary);
    for(const item of state.catalog||[]){
      const entry=tabs.get(norm(item.path));
      if(entry&&entry.key!==primary)entry.title=item.title;
    }
    if(!current||!tabs.has(current.key))current=tabs.values().next().value;
    if(state.rootHidden)rootClosed=false;
    draw();
  }
  catalog();
  new ResizeObserver(()=>{
    const active=strip.querySelector('[aria-selected="true"]')?.parentElement;
    if(!active||!strip.clientWidth)return;
    const item=active.getBoundingClientRect(),box=strip.getBoundingClientRect();
    if(item.right>box.right)strip.scrollLeft+=item.right-box.right;
    else if(item.left<box.left)strip.scrollLeft-=box.left-item.left;
  }).observe(strip);
  on("project-catalog",catalog);
  on("diagram-renamed",({path,name})=>{
    const doc=tabs.get(norm(state.projectPath+"/"+path));
    if(doc){doc.title=name;if(doc.frame)doc.frame.title=name+" · 流程图";draw();}
  });
  on("show-diagram",show);
  on("close-diagram",()=>{
    if(current)closeDiagram(current).catch(error=>toast(error.message,"error"));
  });
  view.addEventListener("diagram-close",()=>emit("close-diagram"));
  on("view-changed",name=>{
    current?.frame?.editor?.suspend(name!=="flow");
    if(name==="flow")strip.querySelector('[aria-selected="true"]')?.scrollIntoView({inline:"nearest",block:"nearest"});
  });
}
