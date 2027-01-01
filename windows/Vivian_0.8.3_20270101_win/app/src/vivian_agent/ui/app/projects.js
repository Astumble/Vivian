import {quickControls} from "./interaction-quick.js";
import {el} from "./api.js";
import {emit,on,state} from "./store.js";
import {button,icon,$} from "./desktop-icons.js";

export function projects() {
  const tree=$("tree-pane"), views=$("rail-views");
  $("rail").querySelector(".brand").append(el("strong",null,"Vivian"));
  for(const key of ["flow","notes"]){
    const b=views.querySelector('[data-view="'+key+'"]');
    b.replaceChildren(icon(key),el("span","desk-label",key==="flow"?"工作流画布":"笔记与对话"));
    views.append(b);
  }
  views.prepend(button("chat","新聊天",()=>emit("new-chat"),"desk-item new-chat"));
  views.append(button("hive","蜂巢协作",()=>emit("open-hive"),"desk-item open-hive"));
  $("flow-hive").hidden=true;
  $("btn-edge-visibility").hidden=true;
  const query=$("tree-search");
  query.type="search";
  query.before(icon("search"));
  $("tree-new").title="新建文件 · Ctrl+Shift+J";
  $("tree-new").setAttribute("aria-label","新建文件");
  $("tree-new").replaceChildren(icon("plus"));
  const active=$("active-project");
  active.open=state.options?.files!==false;
  active.querySelector("summary").append(icon("down"));
  active.querySelector("summary").title=state.projectPath;
  const folder=$("project-folder-new");
  folder.replaceChildren(icon("folderPlus"));
  for(const [glyph,label,id] of [["folder","打开项目文件","flow-name"],["flow","新建项目文件","new-flow"]]){
    const b=button(glyph,"",()=>$(id).click(),"desk-square");
    b.title=label;
    b.setAttribute("aria-label",label);
    folder.parentElement.append(b);
  }
  const trash=button("trash","",()=>emit("open-trash"),"desk-square");
  trash.id="tree-trash";
  trash.title="工作区回收站";
  trash.setAttribute("aria-label",trash.title);
  folder.parentElement.append(trash);
  const footer=el("div","profile-footer");
  const profile=button(null,"",null,"profile-button");
  profile.id="profile-button";
  $("settings").replaceChildren(icon("settings"));
  $("settings").title="设置 · Ctrl+,";
  $("settings").setAttribute("aria-label","设置");
  footer.append(profile,$("settings"));
  tree.append(footer);
  quickControls(footer);
  let wasOpen;
  query.addEventListener("input",()=>{
    if(query.value.trim()){
      wasOpen ??= active.open;
      active.open=true;
    }else if(wasOpen!==undefined){
      active.open=wasOpen;
      wasOpen=undefined;
    }
  });
  on("reveal-files",()=>{
    if(query.value){query.value="";query.dispatchEvent(new Event("input"));}
    active.open=true;
  });
}
