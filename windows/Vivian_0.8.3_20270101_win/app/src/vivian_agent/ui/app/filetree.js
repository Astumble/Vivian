// 目录只从受限文件 API 读取。对话、笔记和脚本引用与磁盘文件共用同一棵树。
import {get,el,toast,stateBlock} from "./api.js";
import {state,on,emit} from "./store.js";
import {workspaceFiles,projectItem,treeRow,openProjectFile} from "./note-tree.js";
import {$,icon} from "./desktop-icons.js";

const expanded=new Set(), cache=new Map();
let selected="",generation=0,searchTicket=0,timer,scanning=false,incomplete=false;
let createdKey="",scrollToCreated=false;
const query=()=>$("tree-search").value.trim().toLowerCase();
const entries=path=>cache.get(path)?.entries||[];
const read=path=>get("/api/files?path="+encodeURIComponent(path));

export function initFileTree(){
  $("tree-search").addEventListener("input",queueSearch);
  bindTreeKeys();
  for(const event of ["reload-files","reload","project-catalog"])on(event,refreshFileTree);
  on("tree-created",({kind,folder,path,id})=>{
    emit("reveal-files");
    const parent=kind==="dir"?path:folder;
    state.workspaceFolder=parent||"";
    if(parent){expandParents(parent);expanded.add(parent);}
    createdKey=kind+":"+(kind==="project"?path+"\\Vivian.flow.json":id||path);
    scrollToCreated=true;
    void refreshFileTree();
  });
  on("workbench",drawTree);
  on("active-diagram",()=>{createdKey="";drawTree();});
  on("note-meta-updated",drawTree);
  on("tree-deleted",path=>{
    if(path===state.workspaceFolder||state.workspaceFolder?.startsWith(path+"/"))state.workspaceFolder="";
  });
  on("tree-renamed",({oldPath,path})=>{
    const moved=value=>value===oldPath || value.startsWith(oldPath+"/");
    for(const name of [...expanded])if(moved(name)){
      expanded.delete(name);
      expanded.add(path+name.slice(oldPath.length));
    }
    if(state.workspaceFolder&&moved(state.workspaceFolder))state.workspaceFolder=path+state.workspaceFolder.slice(oldPath.length);
    if(selected&&moved(selected))emit("open-file",path+selected.slice(oldPath.length));
    createdKey="";
    void refreshFileTree();
  });
  for(const event of ["view-changed","open-file","note-selected"])on(event,()=>{
    createdKey="";scrollToCreated=false;
  });
  on("view-changed",selectRow);
  on("preview-closed",()=>{selected="";selectRow();});
  on("open-file",path=>{selected=path;selectRow();});
  on("note-selected",()=>{selected="";selectRow();});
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
    viewRows.clear();
    visibleRows.clear();
    orderedRows=[];
    cache.clear();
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

// 旧笔记有时指向已隐藏、移除或改为独立项目的目录。保留根入口，决不改写原路径。
function treeFiles(){
  const known=new Map();
  return workspaceFiles(folder=>{
    let parent="";
    for(const part of folder?folder.split("/"):[]){
      const listing=cache.get(parent);
      if(!listing || listing.truncated)break;
      if(!known.has(parent))known.set(parent,new Set(listing.entries.filter(e=>e.type==="dir").map(e=>e.name)));
      if(!known.get(parent).has(part))return "";
      parent=parent?parent+"/"+part:part;
    }
    return folder;
  });
}

// 项目子目录由项目文件代表，脚本节点的多文件内容由专用编辑器管理。
function directoryReader(files){
  const scripts=new Set(files.filter(f=>f.kind==="script").map(f=>"Scripts/"+f.note.id));
  const linked=new Set(files.filter(f=>f.folder).map(f=>f.folder));
  const managed=item=>item.type==="dir" && !linked.has(item.path) &&
    scripts.has(item.path);
  return path=>entries(path).filter(item=>{
    if(managed(item))return false;
    if(item.path==="Scripts" && cache.has("Scripts") && !linked.has("Scripts") &&
       entries("Scripts").length && entries("Scripts").every(managed))return false;
    return true;
  }).map(item=>item.type==="project"
    ? projectItem(state.projectPath+"\\"+item.path.replaceAll("/","\\"),item.name,path)
    : {...item,kind:item.type,folder:path});
}

// 快速打开只取本窗口已有的名称。这里不枚举新目录，不读取文件内容或记录打开历史。
export function fileChoices(){
  const files=treeFiles(),children=directoryReader(files);
  const choices=files.map(item=>({
    label:item.name+(item.suffix||""), icon:item.kind==="project"?"flow":item.kind==="chat"?"notes":item.kind==="script"?"script":"files",
    keys:[item.folder,({project:"项目",chat:"对话",script:"脚本",note:"笔记"})[item.kind]].filter(Boolean).join(" · "),
    run:()=>item.note?emit("open-editor",item.note.id):openProjectFile(item)
  }));
  for(const path of cache.keys())for(const file of children(path)){
    if(file.kind==="project"){
      choices.push({label:file.name,icon:"flow",keys:path||"流程图",run:()=>openProjectFile(file)});
      continue;
    }
    if(file.kind!=="file")continue;
    choices.push({label:file.name,icon:"files",keys:path||"文件",run:()=>emit("open-file",file.path)});
  }
  return choices;
}

// 只搜索名称，沿可见目录按需读取。筛选变化后丢弃旧请求。
async function scanDirectories(ticket){
  const children=directoryReader(treeFiles());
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
  state.workspaceFolder=expanded.has(path)?item.folder||"":path;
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

// 仅保留展开目录和当前搜索结果中的行。数据刷新仍从 API 读取，不缓存文件内容。
let visibleRows=new Map(),viewRows=new Map(),activeRow,tabStop,orderedRows=[];
const rowKey=item=>item.kind+":"+(item.note?.id||item.path);
function getRow(item,depth,filter){
  const key=rowKey(item);
  const old=viewRows.get(key)||visibleRows.get(key);
  const location=filter ? item.folder || "" : "";
  const signature=[depth,item.name,item.folder,item.suffix,item.note?.folder,item.note?.pinned,item.note?.hidden,item.current,location].join("\0");
  const open=expanded.has(item.path);
  if(old?.signature===signature){
    if(item.kind==="dir" && old.row.getAttribute("aria-expanded")!==String(open)){
      old.row.firstElementChild.replaceWith(icon(open?"down":"next"));
      old.row.setAttribute("aria-expanded",String(open));
    }
    return old;
  }
  const row=treeRow(item,depth,false,open);
  row.tabIndex=-1;
  if(location){
    row.classList.add("located");
    row.append(el("span","tree-location",location));
    row.setAttribute("aria-label",item.name+"，所在目录 "+location);
  }
  if(item.kind==="dir")row.onclick=()=>toggle(item);
  return {row,signature};
}

function setTabStop(row){
  if(tabStop===row)return;
  if(tabStop)tabStop.tabIndex=-1;
  tabStop=row;
  if(row)row.tabIndex=0;
}

function selectRow(){
  const note=state.selectedNoteId;
  const target=state.view==="flow" ? viewRows.get("project:"+(state.activeDiagram??state.projectPath)+"\\Vivian.flow.json")
    : state.view!=="notes" ? null : selected ? viewRows.get("file:"+selected)
    : viewRows.get("chat:"+note)||viewRows.get("note:"+note)||viewRows.get("script:"+note);
  const next=(viewRows.get(createdKey)||target)?.row;
  if(activeRow!==next){
    activeRow?.classList.remove("sel");
    activeRow?.removeAttribute("aria-current");
    activeRow=next;
    activeRow?.classList.add("sel");
    activeRow?.setAttribute("aria-current","true");
  }
  const host=$("tree-list");
  if(scrollToCreated && viewRows.has(createdKey)){
    scrollToCreated=false;
    next.scrollIntoView({block:"nearest"});
    setTabStop(next);
  }
  if(!host.contains(document.activeElement))setTabStop(next || host.querySelector(".tree-row"));
}

function bindTreeKeys(){
  const host=$("tree-list"),search=$("tree-search");
  host.addEventListener("focusin",e=>{if(e.target.matches(".tree-row"))setTabStop(e.target);});
  function navigate(e){
    if(e.isComposing||e.altKey||e.ctrlKey||e.metaKey||e.shiftKey)return;
    const row=e.target.closest(".tree-row");
    const current=row?orderedRows.indexOf(row):-1;
    const down=orderedRows[current+1],up=orderedRows[current-1];
    const depth=r=>Number(r.style.getPropertyValue("--level"));
    if(e.key==="Escape" && query()){
      search.value="";
      search.dispatchEvent(new Event("input"));
      search.focus();
    }else if(!row){
      if(!["ArrowDown","Enter"].includes(e.key))return;
      const first=host.querySelector(".tree-row");
      if(e.key==="Enter")first?.click();
      else first?.focus();
    }else if(e.key==="ArrowUp")(up||search).focus();
    else if(e.key==="ArrowDown")down?.focus();
    else if(e.key==="Home")orderedRows[0]?.focus();
    else if(e.key==="End")orderedRows.at(-1)?.focus();
    else if(e.key==="ArrowRight" && row.dataset.folder){
      if(row.getAttribute("aria-expanded")==="false" || query())row.click();
      else if(down && depth(down)>depth(row))down.focus();
    }else if(e.key==="ArrowLeft"){
      if(row.getAttribute("aria-expanded")==="true" && !query())row.click();
      else if(depth(row)){
        let index=current-1;
        while(index>=0 && depth(orderedRows[index])>=depth(row))index--;
        orderedRows[index]?.focus();
      }
    }else return;
    e.preventDefault();
  }
  host.addEventListener("keydown",navigate);
  search.addEventListener("keydown",navigate);
}

function reconcile(host,rows){
  const keep=new Set(rows);
  for(const old of [...host.children])if(!keep.has(old))old.remove();
  let cursor=host.firstElementChild;
  for(const row of rows){
    if(cursor===row)cursor=cursor.nextElementSibling;
    else host.insertBefore(row,cursor);
  }
}

// 分块让 WebEngine 可以整段跳过视口外布局。保留每行的按钮、名称和原始顺序。
function paintRows(host,rows,hint){
  const focus=document.activeElement;
  const blockSize=28;
  const children=[];
  if(rows.length<=blockSize*2)children.push(...rows);
  else{
    const old=[...host.children];
    for(let i=0;i<rows.length;i+=blockSize){
      const part=rows.slice(i,i+blockSize),prior=old[children.length];
      const reuse=prior?.classList.contains("tree-block")&&prior.firstElementChild===part[0]&&
        prior.lastElementChild===part.at(-1)&&prior.style.getPropertyValue("--row-count")===String(part.length);
      const block=reuse?prior:el("div","tree-block");
      if(reuse)reconcile(block,part);
      else{
        block.style.setProperty("--row-count",part.length);
        block.append(...part);
      }
      children.push(block);
    }
  }
  if(hint){
    const prior=host.lastElementChild;
    children.push(prior?.matches(".project-nothing")&&prior.textContent===hint?
      prior:el("small","muted project-nothing",hint));
  }
  reconcile(host,children);
  if(focus!==document.activeElement && rows.includes(focus))focus.focus({preventScroll:true});
}

export function drawTree(){
  if(document.body.classList.contains("embed-note"))return;
  const host=$("tree-list"),filter=query(),files=treeFiles();
  const children=directoryReader(files);
  const next=new Map(),result=[];
  let hint="";
  const byFolder=new Map();
  for(const file of files){
    if(!byFolder.has(file.folder))byFolder.set(file.folder,[]);
    byFolder.get(file.folder).push(file);
  }
  function append(item,depth){
    const key=rowKey(item);
    if(next.has(key))return;
    const entry=getRow(item,depth,filter);
    next.set(key,entry);
    result.push(entry.row);
  }
  function visit(path,depth){
    const items=children(path);
    if(path&&cache.has(path)&&!items.length&&!byFolder.has(path))
      append({kind:"empty",folder:path,path,name:"在此新建…"},depth);
    for(const item of items.filter(x=>x.kind==="dir")){
      append(item,depth);
      if(expanded.has(item.path))visit(item.path,depth+1);
    }
    for(const file of byFolder.get(path)||[])append(file,depth);
    for(const item of items)if(item.kind!=="dir")append(item,depth);
  }
  if(filter){
    const rows=[...files,...[...cache.keys()].flatMap(children)].filter(item=>
      (item.name+(item.suffix||"")).toLowerCase().includes(filter) ||
      item.alias?.toLowerCase().includes(filter) || item.note?.id.includes(filter));
    for(const item of rows.slice(0,200))append(item,0);
    if(scanning || incomplete || rows.length>200 || !result.length)
      hint=scanning?"正在搜索…":incomplete||rows.length>200?"仅显示部分结果，请缩小范围。":"没有匹配的文件";
  }else visit("",0);
  if(!filter)visibleRows=next;
  viewRows=next;
  orderedRows=result;
  paintRows(host,result,hint);
  selectRow();
}
