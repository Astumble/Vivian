// 蜂巢只显示宿主按阅读者过滤后的投影。
import {inspectSession} from "./session-journal.js";
import {roomFor, bindRoom, updateBoard, kinds} from "./studio.js";
import { el, post, toast } from "./api.js";
import { hiveCommand } from "./api-v1.js";
import { registerPanel } from "./panels.js";
import { state, on, emit } from "./store.js";
import {renderTasks} from "./task-list.js";
import {initViews,renderViews} from "./hive-views.js";

const $ = key => document.getElementById("hv-" + key);
const status = { running:"协作中", paused:"已暂停", waiting:"等待处理", review:"复核中", completed:"已完成" };
const policies = { fixed:"固定成员", invite:"仅限邀请", approval:"审批组队", auto:"自主组队" };
const stages = { open:"待认领", doing:"进行中", asking:"等待回答", done:"已完成" };
const dock=document.getElementById("hive-dock");
let linked, managed={}, calls={}, opening=0, unavailable=false, source;
export async function openHive(node,requested,origin) {
  if(busy || dock.open)return;
  const attempt = ++opening;
  linked=node;
  source=origin;
  const rid=requested||roomFor(node?.id);
  document.getElementById("dock-name").textContent=node?kinds[node.kind]+"  /  "+node.title:"流程图  /  蜂巢";
  document.getElementById("dock-bind").hidden=!node;
  if (node && !rid || rid && room?.id !== rid) room = null;
  draw();
  dock.showModal();
  $("details").open = (!node || node.kind === "hive") && !!rid;
  await listRooms(!node && !rid);
  if(attempt!==opening || !dock.open)return;
  if(rid){
    if(!await command("open",{room:rid})) toast("原房间不可用，请选择或新建协作房间。","warn");
  }
  if(attempt!==opening || !dock.open)return;
  chat=node?.kind==="discussion";
  renderViews(room,true);
  draw();
  clearTimeout(timer);
  timer=setTimeout(loop,2200);
}
async function connect(id) {
  const data=await post("/desktop/seats",{action:"status",room:room.id});
  if(!data.ok || !Object.keys(data.clients).length)return fail("AGENT_NOT_FOUND");
  form("启动 "+label(id)+" · 替换原绑定",[
    ["client","外部 Agent 将接收房间目标及任务，可能产生费用。外部 CLI 使用本机配置和权限，Claude 禁用工具。",data.clients],
    ["budget","本次最多调用次数（含复核，1–30）",null,"3"],
    ["mode","Codex 的执行权限 · 独立目录 Agents/"+room.id+"/"+id,{"read":"只读","write":"工作区可写"}]
  ],async fields=>{
    const res=await post("/desktop/seats",{action:"start",room:room.id,seat:id,client:fields.client,
      budget:fields.budget,writable:fields.mode==="write",confirm:true});
    if(!res.ok){$("validation").textContent=res.error;return false;}
    await command("open",{room:room.id});return true;
  });
}
let room, busy = false, chat = false, timer, submit;
const label = id => id === "human" ? "我" : room.seats[id]?.name || "全体";
const roster = () => Object.fromEntries(Object.entries(room.seats).map(([id,s])=>[id,s.name]));

function button(title, fn, cls = "btn") {
  const control = el("button", cls, title);
  control.type = "button";
  control.onclick = fn;
  return control;
}

function fail(code) {
  const messages = {REQUEST_CONFLICT:"任务已变化，请刷新后再操作。", PERMISSION_DENIED:"请检查急停、成员权限和独立作答限制。",
    INVALID_ARGUMENT:"请检查重复成员、名额、内容或任务依赖。", SCHEMA_VALIDATION_FAILED:"请检查字段长度或内容。"};
  const node = $($("dialog").open ? "validation" : "error");
  node.textContent = messages[code] || "操作未完成。请刷新并检查本机服务。";
  node.hidden = false;
}

async function command(action, fields = {}) {
  if (busy) return false;
  busy = true;
  $("error").hidden = true;
  $("validation").textContent = "";
  const input = {action, request:crypto.randomUUID(), ...fields};
  if (room && !["create","open"].includes(action)) input.room = room.id;
  try {
    const result = await hiveCommand(input);
    if (!result.ok) { fail(result.error?.code); return false; }
    const switching = room?.id !== result.data.room.id;
    if (switching) {
      chat = false;
      $("details").open = !linked || linked.kind === "hive";
      setDraft($("input"), "");
      $("to").replaceChildren();
    }
    room = result.data.room;
    updateBoard(room);
    if(linked && action==="create"){
      await bindRoom(linked.id,room.id);
    }
    const status=await post("/desktop/seats",{action:"status",room:room.id});
    managed=status.leases||{};
    calls=status.calls||{};
    unavailable=!status.ok;
    if (switching) await listRooms(false);
    if (linked?.kind==="discussion" && switching) chat=true;
    return true;
  } finally {
    busy = false;
    draw();
  }
}

async function listRooms(open = true) {
  const result = await hiveCommand({action:"list"});
  if (!result.ok) return fail(result.error?.code);
  const list = result.data.rooms;
  const items = list.map(r => {
    const b = button(r.goal, () => command("open", {room:r.id}), "hv-room");
    b.title = r.goal;
    b.classList.toggle("selected", r.id === room?.id);
    return b;
  });
  $("rooms").replaceChildren(...items);
  if (open && list.length) await command("open",{room:room?.id || list[0].id});
  else draw();
}

function draw() {
  renderViews(room);
  const audit=document.getElementById("room-audit");
  audit.hidden=!room;
  audit.onclick=()=>inspectSession(room.id,true);
  const bind = document.getElementById("dock-bind");
  bind.disabled = !room || roomFor(linked?.id) === room.id;
  bind.textContent = room && bind.disabled ? "已关联" : "关联当前房间";
  $("empty").querySelector("h2").textContent = linked ? "此节点尚未关联房间" : "暂无协作房间";
  $("empty").querySelector("p").textContent = linked ? "新建房间，或从左侧选择已有房间后点击「关联当前房间」。" :
    "从左侧新建房间，接入成员后即可协作。";
  $("empty").hidden = !!room;
  $("active").hidden = !room;
  if (!room) {
    $("label").textContent="蜂巢协作";
    $("state").textContent="";
    $("pause").hidden=true;
    return;
  }
  const tasks = Object.values(room.tasks);
  const count = tasks.filter(t=>t.state === "done").length;
  const paused = room.status === "paused", done = room.status === "completed";
  $("state").textContent = status[room.status] + " · " + count + " / " + tasks.length;
  $("label").textContent = room.goal;
  $("pause").hidden = done;
  $("pause").textContent = paused ? "继续协作" : "全部暂停";
  const allow = room.mode === "divide" && !paused;
  $("invite").hidden = !allow || done;
  $("add").hidden = !allow;
  $("details-title").textContent = "成员与分工 · " + Object.keys(room.seats).length + " 人" +
    (done ? "" : "　接入本机 Agent");
  const bound = Object.values(room.seats).filter(s=>s.provider==="mcp").length;
  const info = el("div","hv-info",
    bound ? "已绑定 " + bound + " 个席位。CLI 需在本次窗口中启动。重启或暂停后请重新授权。" :
    "等待本机 MCP 会话绑定。当前可以添加任务或留言，未绑定席位不会被分配任务。");
  const bar = el("progress"); bar.max = tasks.length || 1; bar.value = count;
  const meta = el("div","hv-bar");
  meta.append(el("small",null,(room.mode === "divide" ? "分工做" : "独立作答") + " · " + policies[room.policy]),
              el("small",null,"房间 " + room.id));
  if (allow && !done) meta.append(button("调整组队",changePolicy));
  const bindings=state.notes.filter(n=>roomFor(n.id)===room.id || (source?.room===room.id && source.node===n.id));
  for(const node of bindings){
    meta.append(button("定位图中节点 · "+node.title,()=>{
      dock.close();
      emit("locate-board",node.id);
    }));
  }
  if(!bindings.length)meta.append(el("small","muted","未固定关联画布节点，派单不会自动建图"));
  if(unavailable)meta.append(el("small","warn","席位状态读取失败，请刷新或查看轨迹。"));
  $("context").replaceChildren(meta, info, bar);
  drawSeats(tasks);
  drawTasks(tasks, allow);
  drawMessages(done);
  $("alerts").replaceChildren();
  if (room.summary) $("alerts").append(el("p","hv-summary","复核完成　" + room.summary));
  if (room.status === "review") $("alerts").append(el("p","hv-summary","等待 " + label(room.reviewer) + " 复核"));
  for (const [key,item] of Object.entries(room.requests || {})) {
    const box = el("div","hv-bar",label(item.actor) + " 希望邀请 " + item.profile.name);
    box.append(button("同意",()=>command("approve",{target:key})), button("拒绝",()=>command("reject",{target:key})));
    $("alerts").append(box);
  }
}

function drawSeats(tasks) {
  const nodes = Object.entries(room.seats).map(([id,s])=>{
    const current = tasks.find(t=> t.owner === id && t.state !== "done");
    const offer = tasks.find(t=>t.offer?.seat === id);
    const line = current ? stages[current.state] + " · " + current.title : offer ? "待认领 · " + offer.title :
      room.status === "review" && id === room.reviewer ? "正在复核" : s.provider === "unbound" ? "等待绑定" : "空闲";
    const seat = el("div","hv-member");
    const provider = {unbound:"未绑定",mcp:"已绑定"}[s.provider] || s.provider;
    seat.append(el("b",null,s.name), el("small",null,id + " · " + provider + " · L" + s.level),
                el("span",null,room.status === "paused" ? "暂停" : line));
    if(!["paused","completed"].includes(room.status)){
      const job=managed[id];
      if(job)seat.append(el("small",null,job.key+" · "+job.status+" · 余 "+job.budget+" 次"));
      if(job?.active)seat.append(button("停止并暂停房间",async()=>{
        await post("/desktop/seats",{action:"stop",room:room.id});await command("open",{room:room.id});
      }));
      else seat.append(button("接入本机 Agent",()=>connect(id)));
    }
    return seat;
  });
  $("members").replaceChildren(...nodes);
}

function drawTasks(tasks, allow) {
  renderTasks({tasks, room, allow, stages, label, button, respond, assign, managed, calls, unavailable});
}

function drawMessages(done) {
  $("board").classList.toggle("selected", !chat);
  $("chat").classList.toggle("selected", chat);
  $("chat").textContent = "对话 · " + room.messages.length + (room.unread ? "（"+room.unread+" 未读）" : "");
  $("tasks").hidden = $("filters").hidden = chat;
  $("discussion").hidden = !chat;
  $("compose").hidden = done;
  const to = $("to").value;
  $("to").replaceChildren(new Option("全体成员","*"),...Object.entries(roster()).map(([id,n])=>new Option(n,id)));
  if (to && room.seats[to]) $("to").value = to;
  const rows = room.messages.map(m=>{
    const row = el("div","hv-message");
    const target = m.to === "*" ? m.mentions.map(id=>" @" + label(id)).join("") : " → " + label(m.to) + " · 私信";
    row.append(el("small",null,"#" + m.seq + "　" + label(m.actor) + target + "　" +
      new Date(m.at*1000).toLocaleTimeString() + (m.reply_to ? "　回复 #" + room.messages.find(p=>p.id===m.reply_to)?.seq : "")),
      el("div",null,m.kind === "withdraw" ? "已撤回提问" : (m.kind==="question"?"提问 · ":"") + m.content));
    if (m.open && m.actor === "human" && !done)
      row.append(button("撤回提问",()=>command("send",{kind:"withdraw",reply_to:m.id})));
    if (m.open && m.actor !== "human") row.append(button("回复",()=>form("回答提问",[
      ["content","回答"]],data=>command("send",{...data,kind:"answer",reply_to:m.id}))));
    return row;
  });
  $("messages").replaceChildren(...(rows.length ? rows : [el("p","muted","还没有消息，给团队发一条留言。")]));
}

function form(title, fields, action) {
  submit = action;
  $("validation").textContent = "";
  $("heading").textContent = title;
  $("fields").replaceChildren(...fields.map(([key,caption,choices,initial])=>{
    const wrap = el("label",null,caption);
    const field = el(choices ? "select" : key==="goal" ? "textarea" : "input");
    if (choices) for (const [id,value] of Object.entries(choices)) field.add(new Option(value,id));
    else { field.required = !["candidates","name"].includes(key); field.maxLength = key==="goal" ? 500 : key==="content" ? 4000 : 120; }
    if (initial != null) field.value=initial;
    field.name = key;
    wrap.append(field);
    return wrap;
  }));
  $("dialog").showModal();
}

function changePolicy() {
  form("调整组队策略",[["policy","更改后原有组队申请将失效",policies,room.policy]],data=>command("policy",data));
}
function respond(t) {
  form("回答任务提问",[["content",t.question]],data=>command("answer",{...data,task:t.id,base:t.rev}));
}
function assign(t) {
  form("改派任务",[["target",t.title,roster()]],data=>command("assign",{...data,task:t.id,base:t.rev}));
}
function createRoom() {
  form("新建协作房间",[["goal","目标"],["members","初始席位，用逗号分隔",null,"规划, 执行, 复核"],
    ["candidates","预授权候选成员，可留空，用逗号分隔"],
    ["mode","协作方式",{divide:"分工做",blind:"独立作答"}],["policy","组队策略",policies]],
    data=>command("create",{...data,members:data.members.split(/[,，]/).map(n=>n.trim()),
      candidates:data.candidates.split(/[,，]/).map(n=>n.trim()).filter(Boolean)}));
}
function addTask() {
  const deps = Object.fromEntries(Object.values(room.tasks).map(t=>[t.id,t.title]));
  form("添加任务",[["title","任务名称"],["target","执行人",{"":"自动分配",...roster()}],
    ["deps","前置任务",{"":"无",...deps}]],data=>command("add",{...data,deps:data.deps?[data.deps]:[]}));
}

async function loop() {
  clearTimeout(timer);
  if (!dock.open && state.view !== "hive") return;
  if (room && !busy && !$("dialog").open && room.status !== "completed") {
    await command("open",{room:room.id});
  }
  timer = setTimeout(loop,3500);
}

import {bindComposer, setDraft} from "./composer.js";

export function initHive() {
  const view=document.getElementById("view-hive");
  dock.append(view);
  initViews();
  on("show-room",rid=>openHive(null,rid));
  on("show-workflow-room",origin=>openHive(null,origin.room,origin));
  document.getElementById("view-flow").append(dock);
  document.getElementById("dock-close").onclick=()=>dock.close();
  document.getElementById("dock-bind").onclick=async()=>{
    if(room && linked && await bindRoom(linked.id,room.id)){dock.close();toast("房间已关联");}
  };
  dock.onclose=()=>{if(dock.open)return; opening++;clearTimeout(timer);linked=null;};
  bindComposer($("input"), () => $("compose").requestSubmit());
  $("new").onclick = createRoom;
  $("refresh").onclick = ()=>listRooms(!linked || !!room);
  $("pause").onclick = ()=>{ command(room.status==="paused"?"resume":"pause");};
  $("board").onclick = ()=>{chat=false;draw();};
  $("chat").onclick = ()=>{chat=true;draw();};
  $("add").onclick = addTask;
  $("invite").onclick = ()=>form("邀请成员",[
    ["target","已有候选成员",{"":"创建临时席位",...room.candidates}],
    ["name","新建临时席位时填写名称"]],data=>command("invite",data));
  $("back").onclick = ()=>$("dialog").close();
  $("form").onsubmit = async event=>{
    event.preventDefault();
    if (await submit(Object.fromEntries(new FormData($("form"))))) $("dialog").close();
  };
  $("compose").onsubmit = async event=>{
    event.preventDefault();
    const content = $("input").value, to = $("to").value;
    const mentions = to === "*" ? Object.keys(room.seats).filter(s=>content.includes("@"+label(s))) : [];
    if (await command("send",{content,to,mentions,kind:$("kind").value}) && $("input").value === content) setDraft($("input"), "");
  };
  registerPanel("hive",async ()=>{await listRooms(); clearTimeout(timer);timer=setTimeout(loop,3500);});
}
