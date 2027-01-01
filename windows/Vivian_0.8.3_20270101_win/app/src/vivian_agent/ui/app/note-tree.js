// 项目文件按目录路径绑定。笔记和对话始终使用稳定的节点 ID，不按显示名查找。
import {el,toast} from "./api.js";
import {state,emit} from "./store.js";
import {studio} from "./studio.js";
import {icon} from "./desktop-icons.js";

const labels={chat:"会话",note:"笔记",script:"脚本",project:"流程图"};
const glyphs={chat:"notes",note:"files",script:"script",project:"flow",dir:"folder",empty:"plus"};
const samePath=path=>path.replaceAll("\\","/").replace(/\/$/,"").toLowerCase();

export function workspaceFiles(locate=folder=>folder) {
  const rows=[];
  if(state.projectPath){
    const seen=new Set();
    const root=samePath(state.projectPath);
    for(const item of [{path:state.projectPath,title:state.project},...state.catalog||[]]){
      const key=samePath(item.path);
      // 工作区内的图由实际目录列出，不能被最近项目列表拉回根目录。
      if((key===root&&state.rootHidden)||seen.has(key)||key.startsWith(root+"/"))continue;
      seen.add(key);
      rows.push(projectItem(item.path,item.title,"",key===root?"当前":"外部"));
    }
  }
  const files=state.notes.filter(n=>Object.hasOwn(labels,n.kind) && n.kind!=="project").map(note=>{
    const folder=locate(note.folder||"");
    return {kind:note.kind,name:note.title,folder,note,missing:folder!==(note.folder||"")};
  });
  const counts=new Map();
  const key=n=>[n.folder,n.kind,n.name].join("\0");
  for(const n of files)counts.set(key(n),(counts.get(key(n))||0)+1);
  // 仅对显示名编号，不更改标题或节点 ID。跳过已经存在的手写编号。
  const used=new Set(counts.keys()),numbers=new Map();
  for(const n of files){
    const k=key(n);
    let suffix="";
    if(counts.get(k)>1){
      let num=numbers.get(k)||0;
      do { suffix="（"+(++num)+"）"; } while(used.has(k+suffix));
      numbers.set(k,num);
      used.add(k+suffix);
    }
    n.suffix=suffix;
  }
  return rows.concat(files.sort((a,b)=>Number(b.note.pinned)-Number(a.note.pinned)));
}

export function projectItem(directory,title,folder,source=""){
  const primary=source==="当前";
  const current=samePath(directory)===samePath(state.activeDiagram??state.projectPath);
  const external=!!source&&!primary;
  source=current?"当前":external?source:"";
  const name=primary&&title==="workspace"?"工作区流程图":title;
  return {kind:"project",name,alias:title+".flow.json",path:directory+"\\Vivian.flow.json",
    folder,current,source,projectFolder:primary?"":external?null:directory.slice(state.projectPath.length+1).replaceAll("\\","/")};
}

export async function openProjectFile(item){
  const result=await studio({action:"open",path:item.projectFolder===""?state.projectPath:item.path});
  if(!result.ok)return toast(result.error,"error");
  emit("show-diagram",result);
}

export function treeRow(item,depth,selected,expanded){
  const {kind,name,note,path}=item;
  const dir=kind==="dir";
  const row=el("button","tree-row "+(note?"note-tree-row":dir?"dir-row":"file-row"));
  row.type="button";
  row.dataset.kind=kind;
  row.dataset.name=note?.title??name;
  if(kind==="project" && item.projectFolder!=null)row.dataset.projectFolder=item.projectFolder;
  row.dataset.parent=item.folder||"";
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
    if(item.missing)row.append(el("span","badge","原目录不可用"));
    if(note.pinned)row.append(el("span","badge","置顶"));
    if(note.hidden)row.append(el("span","badge","隐藏"));
  }else if(kind!=="empty"){
    row.dataset.path=path;
    if(kind==="project")row.onclick=async()=>{
      row.disabled=true;
      try{await openProjectFile(item);}finally{row.disabled=false;}
    };
    else if(!dir)row.onclick=()=>emit("open-file",path);
  }
  if(labels[kind])row.append(el("small","muted",item.source||labels[kind]));
  row.title=note?[note.folder,name+(item.suffix||"")].filter(Boolean).join("/")+" · "+labels[kind]:
    kind==="empty"?"在此目录新建":kind==="project"?item.alias+" · "+path:path;
  return row;
}
