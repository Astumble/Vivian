// 目录只从受限文件 API 读取。对话、笔记和脚本引用与磁盘文件共用同一棵树。
import {get,el,toast,stateBlock} from "./api.js";
import {state,on,emit} from "./store.js";
import {workspaceFiles,projectDirectory,treeRow} from "./note-tree.js";
import {$} from "./desktop-icons.js";

const expanded=new Set(), cache=new Map();
let selected="",generation=0,searchTicket=0,timer,scanning=false,incomplete=false;
const query=()=>$("tree-search").value.trim().toLowerCase();
const entries=path=>cache.get(path)?.entries||[];
const read=path=>get("/api/files?path="+encodeURIComponent(path));

export function initFileTree(){
  $("tree-search").addEventListener("input",queueSearch);
  for(const event of ["reload-files","reload","project-catalog"])on(event,refreshFileTree);
  on("folder-created",async path=>{
    emit("reveal-files");
    expandParents(path);
    await refreshFileTree();
    reveal(path);
  });
  on("view-changed",drawTree);
  on("preview-closed",()=>{selected="";drawTree();});
  on("open-file",path=>{selected=path;drawTree();});
  on("note-selected",()=>{selected="";drawTree();});
  refreshFileTree();
}

function expandParents(path){
  const parts=path.split("/");
  parts.pop();
  while(parts.length){expanded.add(parts.join("/"));parts.pop();}
}

function reveal(path){
  $("tree-list").querySelector('[data-folder="'+CSS.escape(path)+'"]')?.scrollIntoView({block:"nearest"});
}

export async function showArea(meta,revealArea=false){
  if(!revealArea || !state.projectPath || document.body.classList.contains("embed-note"))return;
  if(document.body.classList.contains("left-closed"))$("left-toggle").click();
  emit("reveal-files");
  const path=meta.agent_area?"agent_workspaces/"+meta.agent_area:"agent_workspace";
  expandParents(path);
  expanded.add(path);
  await refreshFileTree();
  if(!cache.has(path))return toast("此对话还没有可浏览的工作目录。");
  reveal(path);
}

export async function refreshFileTree(){
  const ticket=++generation;
  ++searchTicket;
  clearTimeout(timer);
  const data=await read("");
  if(ticket!==generation)return;
  if(!data.ok){
    $("tree-list").replaceChildren(stateBlock(data.offline?"offline":"error",data.error||"目录读取失败",
      {label:"重试",fn:refreshFileTree}));
    return;
  }
  const paths=new Set(expanded);
  if(data.entries.some(x=>x.path==="Scripts" && x.type==="dir"))paths.add("Scripts");
  const folders=await Promise.all([...paths].map(async path=>[path,await read(path)]));
  if(ticket!==generation)return;
  cache.clear();
  cache.set("",data);
  for(const [path,dir] of folders){
    if(dir.ok)cache.set(path,dir);
    else expanded.delete(path);
  }
  queueSearch();
}

function queueSearch(){
  const ticket=++searchTicket;
  clearTimeout(timer);
  scanning=!!query() && cache.has("");
  incomplete=false;
  drawTree();
  if(scanning)timer=setTimeout(()=>scanDirectories(ticket),240);
}

// 项目子目录由项目文件代表，脚本节点的多文件内容由专用编辑器管理。
function directoryReader(files){
  const projects=new Set(files.filter(f=>f.kind==="project").map(f=>f.directory));
  const scripts=new Set(files.filter(f=>f.kind==="script").map(f=>"Scripts/"+f.note.id));
  const linked=new Set(files.filter(f=>f.folder).map(f=>f.folder));
  const managed=item=>item.type==="dir" && !linked.has(item.path) &&
    (scripts.has(item.path)||projectDirectory(item.path,projects));
  return path=>entries(path).filter(item=>{
    if(managed(item))return false;
    if(item.path==="Scripts" && cache.has("Scripts") && !linked.has("Scripts") &&
       entries("Scripts").length && entries("Scripts").every(managed))return false;
    return true;
  }).map(item=>({...item,kind:item.type}));
}

// 只搜索名称，沿可见目录按需读取。筛选变化后丢弃旧请求。
async function scanDirectories(ticket){
  const children=directoryReader(workspaceFiles());
  const pending=[""],seen=new Set();
  while(pending.length && seen.size<64){
    const path=pending.shift();
    if(seen.has(path))continue;
    seen.add(path);
    if(!cache.has(path)){
      const data=await read(path);
      if(ticket!==searchTicket)return;
      if(!data.ok){incomplete=true;continue;}
      cache.set(path,data);
    }
    incomplete ||= !!cache.get(path)?.truncated;
    for(const item of children(path))if(item.kind==="dir")pending.push(item.path);
  }
  incomplete ||= pending.length>0;
  scanning=false;
  drawTree();
}

async function toggle(item){
  const path=item.path;
  if(query()){
    $("tree-search").value="";
    $("tree-search").dispatchEvent(new Event("input"));
    expandParents(path);
    expanded.delete(path);
  }
  if(!expanded.delete(path)){
    expanded.add(path);
    if(!cache.has(path)){
      const current=generation;
      const data=await read(path);
      if(current!==generation)return;
      if(!data.ok){expanded.delete(path);toast(data.error||"目录读取失败","error");}
      else cache.set(path,data);
    }
  }
  drawTree();
  reveal(path);
}

export function drawTree(){
  if(document.body.classList.contains("embed-note"))return;
  const host=$("tree-list"),filter=query(),files=workspaceFiles();
  const children=directoryReader(files);
  const fragment=document.createDocumentFragment();
  let matches=0;
  function append(item,depth){
    const active=state.view==="flow" ? item.current :
      selected ? item.kind==="file" && selected===item.path : item.note && item.note.id===state.selectedNoteId;
    const row=treeRow(item,depth,active,expanded.has(item.path));
    if(item.kind==="dir")row.onclick=()=>toggle(item);
    fragment.append(row);
    matches++;
  }
  function visit(path,depth){
    const items=children(path);
    for(const item of items.filter(x=>x.kind==="dir")){
      append(item,depth);
      if(expanded.has(item.path))visit(item.path,depth+1);
    }
    for(const file of files)if(file.folder===path)append(file,depth);
    for(const item of items)if(item.kind!=="dir")append(item,depth);
  }
  if(filter){
    const rows=[...files,...[...cache.keys()].flatMap(children)].filter(item=>
      item.name.toLowerCase().includes(filter) || item.note?.id.includes(filter));
    for(const item of rows.slice(0,200))append(item,0);
    if(scanning || incomplete || rows.length>200 || !matches)fragment.append(el("small","muted project-nothing",
      scanning?"正在搜索…":incomplete||rows.length>200?"仅显示部分结果，请缩小范围。":"没有匹配的文件"));
  }else visit("",0);
  host.replaceChildren(fragment);
}
