import {inspectSession} from "./session-journal.js";
import {el, post, toast} from "./api.js";
import {initDelivery,selection} from "./delivery.js";
import {emit,state} from "./store.js";
import {hiveCommand} from "./api-v1.js";

export const kinds={chat:"Vivian 对话",note:"笔记",script:"脚本",hive:"蜂巢协作",tasks:"任务领取",discussion:"讨论板"};
export const studio=data=>post("/desktop/studio",data);
const $=id=>document.getElementById(id);
let config={rooms:{},key:"n"}, stats={};
export const newKey=()=>config.key;
export const roomFor=id=>config.rooms[id];
export function boardSummary(node) {
  const r=stats[roomFor(node.id)];
  return r ? kinds[node.kind]+" · "+r : "";
}
export function updateBoard(room) {
  const tasks=Object.values(room.tasks);
  stats[room.id]=tasks.filter(t=>t.state==="done").length+"/"+tasks.length+" 项 · "+room.messages.length+" 条消息";
  emit("boards-updated");
}
export async function bindRoom(node,room) {
  const res=await studio({action:"bind",node,room});
  if (!res.ok) {toast(res.error,"error");return false;}
  config.rooms[node]=room;
  emit("boards-updated");
  return true;
}
function panel(title,content) {
  const d=el("dialog","studio-panel");
  d.innerHTML='<div class="studio-top"><strong></strong><button class="btn">关闭</button></div>'+content+'<output role="alert"></output>';
  d.querySelector("strong").textContent=title;
  d.querySelector("button").onclick=()=>d.close();
  d.onclose=()=>d.remove();
  document.body.append(d);
  d.showModal();
  return d;
}
export async function load() {
  const r=await studio({action:"list"});
  if (!r.ok) return toast(r.error,"error");
  apply(r);
  return r;
}
export function apply(r) {
  state.catalog=r.entries;
  state.recentNodes=r.recentNodes;
  state.options=r.preferences;
  document.documentElement.dataset.density=r.preferences.density;
  document.documentElement.dataset.send=r.preferences.send;
  document.documentElement.dataset.motion=String(r.preferences.motion);
  document.documentElement.dataset.labels=String(r.preferences.labels);
  config=r;
  state.project=r.title;
  state.projectPath=r.path;
  document.documentElement.dataset.theme=r.theme;
  emit("project-catalog");
  $("flow-name").textContent=r.title+"  ▾";
  $("flow-name").title=r.path;
}
async function library(create) {
  const r=await load();
  if (!r) return;
  const d=panel(create?"新建项目":"打开项目",create?
    '<form><label>名称<input id="diagram" required maxlength="80" autocomplete="off" placeholder="例如，资料整理"></label><label>项目保存位置<input id="project-address" autocomplete="off" placeholder="粘贴本机文件夹路径，留空使用下方位置"></label><label>工作流模板<select id="template"><option value="">空白流程图</option><option value="analysis">数据分析 · CSV 并行汇总与校验</option><option value="code">软件开发 · 补丁和检查报告</option><option value="wiki">知识管理 · 原文与来源索引</option><option value="files">文件整理 · 清单和回滚记录</option></select></label><div id="try-template" hidden><label><input type="checkbox" id="sample">添加本地示例，便于试用</label><div id="analysis-options" hidden><label><input type="checkbox" id="analysis-review">通过校验后交蜂巢复核（需另接成员）</label><label><input type="checkbox" id="analysis-grant">为新图的两个脚本节点分别开启危险权限区</label><small>每步仍需批准。本机 Python 可以访问文件和网络。仅运行可信代码。</small></div></div><small id="diagram-path"></small><button class="btn primary">在新窗口创建</button></form>':
    '<div id="catalog"></div><button type="button" class="btn" id="previous">查找旧版流程图</button><form><label>流程图目录或 Vivian.flow.json<input id="diagram" required placeholder="粘贴完整路径"></label><button class="btn primary">打开</button></form>');
  const input=$("diagram");
  const address=create?$("project-address"):input;
  const select=el("button","btn","选择文件夹…");
  select.type="button";
  select.onclick=()=>{
    const path=window.prompt("Vivian.selectProjectFolder","");
    if(path)address.value=path;
  };
  const location=el("div","project-path");
  address.before(location);
  location.append(address,select);
  if (create) {
    $("diagram-path").textContent="将在所选位置新建独立项目子目录。留空保存到 "+r.library;
    $("template").onchange=()=>{
      const analysis=$("template").value==="analysis";
      $("try-template").hidden=!$("template").value;
      $("analysis-options").hidden=!analysis;
      $("sample").checked=analysis;
      $("analysis-grant").checked=$("analysis-review").checked=false;
    };
  }
  else {
    function list(entries) {
      for (const item of entries) {
        const here = item.path === r.path;
        const b=el("button","btn", (here?"当前 · ":item.version?"旧版 "+item.version+" · ":"打开 · ")+item.title);
        if (Number.isInteger(item.count)) b.append(" · "+item.count+" 个节点");
        b.title=item.path;
        b.onclick=()=>{
          if(item.version && !confirm("将直接打开旧版原图，编辑会写回原目录。继续打开？"))return;
          submit(item.path,!!item.default);
        };
        $("catalog").append(b,el("small","muted",item.path));
      }
    }
    list([{path:r.path,title:r.title},...r.entries.filter(item=>item.path!==r.path)]);
    $("previous").onclick=async e=>{
      const button=e.currentTarget;
      button.disabled=true;
      const result=await studio({action:"previous"});
      if(!d.open)return;
      if(result.ok)list(result.entries);
      button.textContent=result.ok?"已查找同级旧版默认库 · "+result.entries.length+" 张图":result.error;
    };
  }
  input.focus();
  d.querySelector("form").onsubmit=e=>{ e.preventDefault();submit(input.value,false); };
  async function submit(path,previous_default) {
    const button=d.querySelector("form button.primary");
    if(button.disabled)return;
    button.disabled=true;
    d.querySelector("output").textContent="正在等待新窗口加载画布…";
    const res=await studio(create?{action:"create",address:$("project-address").value,title:input.value,template:$("template").value,sample:$("sample").checked,grant:$("analysis-grant").checked,review:$("analysis-review").checked}:{action:"open",path,previous_default});
    button.disabled=false;
    if (!res.ok) return d.querySelector("output").textContent=res.error;
    d.close();
    if(res.current){emit("open-project");return;}
    await load();
    toast(res.warning || "已在新窗口打开 "+res.path);
  }
}
export async function editor(node) {
  const data={node:node.id};
  const d=panel("脚本编辑器",`<div class="code-layout"><aside></aside><section>
     <div class="studio-top"><input placeholder="相对路径，例如 src/main.py"><button class="btn" id="script-audit">轨迹</button><button class="btn" id="review-selection">审查选区</button><button id="write-file" class="btn primary">保存 Ctrl+S</button></div>
     <textarea spellcheck="false" aria-label="源码"></textarea></section></div><small></small>`);
  d.classList.add("script-studio");
  const file=d.querySelector("input"), code=d.querySelector("textarea"), status=d.querySelector("output");
  let rev="", opened="",dirty=false;
  file.oninput=code.oninput=()=>{dirty=true;status.textContent="未保存";};
  d.oncancel=e=>{if(dirty&&!confirm("放弃未保存的修改？"))e.preventDefault();};
  d.querySelector("button").onclick=()=>{if(!dirty||confirm("放弃未保存的修改？"))d.close();};
  async function show(name){
    if(dirty&&!confirm("放弃当前修改并切换文件？"))return;
    if(save.disabled)return;
    file.disabled=code.disabled=save.disabled=true;
    const res=name?await studio({...data,action:"read",file:name}):{ok:true};
    file.disabled=code.disabled=save.disabled=false;
    if(!d.open)return;
    if(!res.ok)return status.textContent=res.error;
    file.value=opened=name;
    code.value=res.content||"";rev=res.rev||"";dirty=false;
    status.textContent="";
    (name?code:file).focus();
  }
  async function list(){
    const res=await studio({...data,action:"files"});
    if(!res.ok)return status.textContent=res.error;
    d.querySelector("small").textContent=res.folder;
    d.querySelector("aside").replaceChildren(...["",...res.files].map(name=>{
      const b=el("button","btn",name||"＋ 新文件");
      b.onclick=()=>show(name);return b;
    }));
    return res.files;
  }
  const save=$("write-file");
  $("script-audit").onclick=()=>inspectSession(node.id);
  $("review-selection").onclick=async()=>{
    if(dirty||!rev||save.disabled)return status.textContent="请先保存并打开文件。";
    const start=code.selectionStart,end=code.selectionEnd;
    if(start===end)return status.textContent="请先在编辑器中选中需要修改的文字。";
    await selection({...data,file:opened,rev,start,end},code.value.slice(start,end),async()=>{
      await show(opened);status.textContent="修改已接受，交付记录已保存";
    });
  };
  save.onclick=async()=>{
    save.disabled=true;
    const name=file.value,content=code.value;
    const result=await studio({...data,action:"save",file:name,rev:name===opened?rev:"",content});
    save.disabled=false;
    if(!result.ok)return status.textContent=result.error;
    opened=name;rev=result.rev;dirty=content!==code.value||name!==file.value;
    status.textContent=dirty?"仍有未保存修改":"已保存";
    emit("reload-files");
    await list();
  };
  d.onkeydown=e=>{if(e.ctrlKey&&e.key.toLowerCase()==="s"){e.preventDefault();save.click();}};
  file.disabled=code.disabled=save.disabled=true;
  const names=await list();
  file.disabled=code.disabled=save.disabled=false;
  if(!names || !d.open)return;
  if(names.length)await show(names.includes(node.title)?node.title:names[0]);
  else if(/\.[a-z0-9]+$/i.test(node.title)){file.value=node.title;code.focus();}
  else file.focus();
}
export function studioReady() {
  if (config.path) return studio({action:"ready"});
}
export async function initStudio() {
  if(window.location.search.includes("embed=note")){
    const data=await studio({action:"list"});
    if(data.ok){state.project=data.title;state.projectPath=data.path;document.documentElement.dataset.send=data.preferences.send;}
    return;
  }
  $("flow-name").onclick=()=>library(false);
  $("new-flow").onclick=()=>library(true);

  if(!location.search.includes("shell=1"))return;
  if(!await load())return;
  initDelivery({studio,panel,editor,load});
  if(config.template==="analysis"){
    $("flow-deliver").hidden=true;
  }else if(config.template)$("flow-deliver").classList.add("primary");
  for(const room of new Set(Object.values(config.rooms))){
    const result=await hiveCommand({action:"open",room});
    if(result.ok)updateBoard(result.data.room);
  }
}
