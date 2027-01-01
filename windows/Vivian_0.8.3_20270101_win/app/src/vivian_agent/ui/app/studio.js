import {pickProject} from "./project-picker.js";
import {openSource} from "./source-editor.js";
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
  state.catalog=r.entries.filter(entry=>!entry.unlisted);
  state.recentNodes=r.recentNodes;
  state.options=r.preferences;
  document.documentElement.dataset.density=r.preferences.density;
  document.documentElement.dataset.send=r.preferences.send;
  document.documentElement.dataset.motion=String(r.preferences.motion);
  document.documentElement.dataset.labels=String(r.preferences.labels);
  config=r;
  state.project=r.title;
  state.projectPath=r.path;
  state.rootHidden=!!r.rootHidden;
  document.documentElement.dataset.theme=r.theme;
  $("flow-name").textContent=r.title+"  ▾";
  $("flow-name").title=r.title+" · 打开项目";
  emit("project-catalog");
}
const library=create=>pickProject(create,{panel,load,studio});
export async function editor(node) {
  return openSource(node,panel,studio,selection);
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
