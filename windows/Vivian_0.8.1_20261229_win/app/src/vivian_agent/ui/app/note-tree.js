// 项目文件按目录路径绑定。笔记和对话始终使用稳定的节点 ID，不按显示名查找。
import {el,toast} from "./api.js";
import {state,emit} from "./store.js";
import {studio} from "./studio.js";
import {icon} from "./desktop-icons.js";

const labels={chat:"对话",note:"笔记",script:"脚本",project:"项目"};
const glyphs={chat:"notes",note:"files",script:"script",project:"flow",dir:"folder"};
const samePath=path=>path.replaceAll("\\","/").replace(/\/$/,"").toLowerCase();

export function workspaceFiles() {
  const rows=[];
  if(state.projectPath){
    const seen=new Set();
    for(const item of [{path:state.projectPath,title:state.project},...state.catalog||[]]){
      const key=samePath(item.path);
      if(seen.has(key))continue;
      seen.add(key);
      rows.push({kind:"project",name:item.title+".flow.json",path:item.path+"\\Vivian.flow.json",
        directory:key,current:rows.length===0,folder:""});
    }
  }
  const files=state.notes.filter(n=>Object.hasOwn(labels,n.kind) && n.kind!=="project");
  const counts=new Map();
  const key=n=>[n.folder||"",n.kind,n.title].join("\0");
  for(const n of files)counts.set(key(n),(counts.get(key(n))||0)+1);
  for(const n of files.sort((a,b)=>Number(b.pinned)-Number(a.pinned))){
    rows.push({kind:n.kind,name:n.title,folder:n.folder||"",note:n,
      suffix:counts.get(key(n))>1 ? " · "+n.id.slice(-4) : ""});
  }
  return rows;
}

export function projectDirectory(path,projects){
  return projects.has(samePath(state.projectPath+"/"+path));
}

async function openProject(row,item){
  row.disabled=true;
  try{
    const result=await studio(item.current?{action:"project-file"}:{action:"open",path:item.path});
    if(!result.ok)return toast(result.error,"error");
    if(item.current)emit("open-project");
    else toast(result.warning || "已在独立窗口打开 "+item.name);
  }finally{row.disabled=false;}
}

export function treeRow(item,depth,selected,expanded){
  const {kind,name,note,path}=item;
  const dir=kind==="dir";
  const row=el("button","tree-row "+(note?"note-tree-row":dir?"dir-row":"file-row"));
  row.type="button";
  row.dataset.kind=kind;
  row.style.setProperty("--level",depth);
  if(selected){row.classList.add("sel");row.setAttribute("aria-current","true");}
  if(dir){
    row.dataset.folder=path;
    row.setAttribute("aria-expanded",String(expanded));
    row.append(icon(expanded?"down":"next"));
  }
  const glyph=glyphs[kind] || (/\.(py|m?js|ts|cmd|ps1|sh|bat|cs|c|cpp)$/i.test(name)?"script":"files");
  row.append(icon(glyph),el("span","tree-title",name+(item.suffix||"")));
  if(note){
    row.dataset.noteId=note.id;
    row.draggable=true;
    row.onclick=()=>emit("open-editor",note.id);
    if(note.pinned)row.append(el("span","badge","置顶"));
    if(note.hidden)row.append(el("span","badge","隐藏"));
  }else{
    row.dataset.path=path;
    if(kind==="project")row.onclick=()=>openProject(row,item);
    else if(!dir)row.onclick=()=>emit("open-file",path);
  }
  if(labels[kind])row.append(el("small","muted",labels[kind]));
  row.title=note?[item.folder,name].filter(Boolean).join("/")+" · "+labels[kind]:path;
  return row;
}
