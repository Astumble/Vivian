// 蜂巢只显示宿主按阅读者过滤后的投影。
import {inspectSession} from "./session-journal.js";
import {roomFor, bindRoom, updateBoard, kinds} from "./studio.js";
import { el, post, toast } from "./api.js";
import { hiveCommand } from "./api-v1.js";
import { registerPanel } from "./panels.js";
import { state, on, emit } from "./store.js";
import {renderTasks,TASK_STAGES,taskStage} from "./task-list.js";
import {initViews,renderViews} from "./hive-views.js";
import {hiveChat} from "./hive-chat.js";
import {form as openForm} from "./hive-form.js";
import {icon} from "./desktop-icons.js";

const $ = key => document.getElementById("hv-" + key);
const status = { running:"协作中", paused:"已暂停", waiting:"等待处理", review:"等待复核", completed:"已完成" };
const policies = { fixed:"固定成员", invite:"仅限邀请", approval:"审批组队", auto:"自主组队" };
const progress=()=>({room,managed,calls,unavailable});
const dock=document.getElementById("hive-dock");
let linked, managed={}, calls={}, opening=0, unavailable=false, source, messages, revision=0;
export async function openHive(node,requested,origin) {
  if(busy || dock.open)return;
  const attempt = ++opening;
  linked=node;
  source=origin;
  const rid=requested||roomFor(node?.id);
  document.getElementById("dock-name").textContent=node?kinds[node.kind]+"  /  "+node.title:"蜂巢协作";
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
  renderViews(progress(),true);
  draw();
  clearTimeout(timer);
  timer=setTimeout(loop,2200);
}
async function connect(id) {
  const rid=room.id,session=opening;
  const data=await post("/desktop/seats",{action:"status",room:rid});
  if(!dock.open || session!==opening || room?.id!==rid || $("dialog").open)return;
  if(!data.ok || !Object.keys(data.clients||{}).length)return fail("AGENT_NOT_FOUND");
  form("启动 "+label(id)+" · 替换原绑定",[
    ["client","外部 Agent 将接收房间目标及任务，可能产生费用。外部 CLI 使用本机配置和权限，Claude 禁用工具。",data.clients],
    ["budget","本次最多调用次数（含复核，1–30）",null,"3"],
    ["mode","Codex 的执行权限 · 独立目录 Agents/"+room.id+"/"+id,{"read":"只读","write":"工作区可写"}]
  ],async fields=>{
    if(room?.id!==rid || session!==opening)return false;
    const res=await post("/desktop/seats",{action:"start",room:rid,seat:id,client:fields.client,
      budget:fields.budget,writable:fields.mode==="write",confirm:true});
    if(!res.ok){$("validation").textContent=res.error;return false;}
    await command("open",{room:room.id});return true;
  });
}
let room, busy = false, chat = false, timer, projection="";
const label = id => id === "human" ? "我" : id==="*"?"全体":room.seats[id]?.name || "已离开的成员";
const roster = () => Object.fromEntries(Object.entries(room.seats).map(([id,s])=>[id,s.name]));

function button(title, fn, cls = "btn") {
  const control = el("button", cls, title);
  control.type = "button";
  control.onclick = fn;
  return control;
}

function fail(code) {
  const messages = {REQUEST_CONFLICT:"任务已变化，请刷新后再操作。", PERMISSION_DENIED:"请检查急停、成员权限和独立作答限制。",
    BUSY:"上一次操作还在处理中，请稍后重试。",AGENT_NOT_FOUND:"没有可用的本机 Agent，请检查成员配置。",
    INVALID_ARGUMENT:"请检查重复成员、名额、内容或任务依赖。", SCHEMA_VALIDATION_FAILED:"请检查字段长度或内容。"};
  const node = $($("dialog").open ? "validation" : "error");
  node.textContent = messages[code] || "操作未完成。请刷新并检查本机服务。";
  node.hidden = false;
}

async function command(action, fields = {}) {
  if (busy) {fail("BUSY");return false;}
  const ticket=++revision;
  busy = true;
  $("error").hidden = true;
  $("validation").textContent = "";
  const input = {action, request:crypto.randomUUID(), ...fields};
  if (room && !["create","open"].includes(action)) input.room = room.id;
  try {
    const result = await hiveCommand(input);
    if(ticket!==revision)return false;
    if (!result.ok) { fail(result.error?.code); return false; }
    const switching = room?.id !== result.data.room.id;
    if (switching) {
      chat = false;
      $("details").open = !linked || linked.kind === "hive";
    }
    room = result.data.room;
    updateBoard(room);
    if(linked && action==="create"){
      await bindRoom(linked.id,room.id);
    }
    const status=await post("/desktop/seats",{action:"status",room:room.id});
    if(ticket!==revision)return false;
    managed=status.leases||{};
    calls=status.calls||{};
    unavailable=!status.ok;
    if (switching && action==="create")await listRooms(false);
    if (linked?.kind==="discussion" && switching) chat=true;
    return true;
  } finally {
    busy = false;
    if(ticket===revision)draw();
  }
}

async function listRooms(open = true) {
  const session=opening;
  const result = await hiveCommand({action:"list"});
  if(session!==opening)return;
  if (!result.ok) return fail(result.error?.code);
  const list = result.data.rooms;
  const items = list.map(r => {
    const b = button(r.goal, () => command("open", {room:r.id}), "hv-room");
    b.title = r.goal;
    b.replaceChildren(icon("hive"),el("span",null,r.goal));
    b.dataset.room=r.id;
    b.classList.toggle("selected", r.id === room?.id);
    return b;
  });
  const old=$("rooms").children;
  if(items.length!==old.length||items.some((item,i)=>old[i].dataset.room!==item.dataset.room||old[i].title!==item.title)){
    $("rooms").replaceChildren(...items);
  }
  if (open && list.length) await command("open",{room:list.some(item=>item.id===room?.id)?room.id:list[0].id});
  else draw();
}

function draw() {
  renderViews(progress());
  for(const item of $("rooms").children){
    const selected=item.dataset.room===room?.id;
    item.classList.toggle("selected",selected);
    if(selected)item.setAttribute("aria-current","true");else item.removeAttribute("aria-current");
  }
  const audit=document.getElementById("room-audit");
  audit.hidden=!room;
  audit.onclick=()=>inspectSession(room.id,true);
  const bind = document.getElementById("dock-bind");
  bind.disabled = !room || roomFor(linked?.id) === room.id;
  bind.textContent = room && bind.disabled ? "已关联" : "关联当前房间";
  $("empty").querySelector("h2").textContent = linked ? "此节点尚未关联房间" : "暂无协作房间";
  $("empty").querySelector("p").textContent = linked ? "新建房间，或选择已有房间后点击「关联当前房间」。" :
    "新建房间，写下目标，再接入成员一起协作。";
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
  $("state").textContent = (status[room.status]||"状态待核") + (tasks.length?" · "+count+" / "+tasks.length:"");
  $("state").dataset.status=room.status;
  $("label").textContent = room.goal;
  $("pause").hidden = done;
  $("pause").textContent = paused ? "继续协作" : "全部暂停";
  const allow = room.mode === "divide" && !paused && !done;
  $("invite").hidden = !allow || done;
  $("add").hidden = !allow;
  $("details-title").textContent = "成员与分工 · " + Object.keys(room.seats).length;
  const bound = Object.values(room.seats).filter(s=>s.provider==="mcp").length;
  const bindings=state.notes.filter(n=>roomFor(n.id)===room.id || (source?.room===room.id && source.node===n.id));
  const key=JSON.stringify([room.id,room.seats,room.mode,room.policy,room.status,room.reviewer,tasks,managed,calls,
    unavailable,bindings.map(n=>[n.id,n.title])]);
  if(key!==projection){
    projection=key;
    drawRoster({tasks,allow,bound,bindings,count});
  }
  drawTasks(tasks, allow);
  messages.show(room,chat,done);
  drawAlerts();
}

function drawRoster({tasks,allow,bound,bindings,count}){
  const info = el("div","hv-info",
    bound ? "已绑定 " + bound + " 个席位。CLI 需在本次窗口中启动。重启或暂停后请重新授权。" :
    "等待本机 MCP 会话绑定。当前可以添加任务或留言，未绑定席位不会被分配任务。");
  const bar = el("progress"); bar.max = tasks.length || 1; bar.value = count; bar.hidden=!tasks.length;
  bar.setAttribute("aria-label","已完成任务");
  const meta = el("div","hv-bar");
  const details=el("details","hv-technical");
  const policy=(room.mode === "divide" ? "分工协作" : "独立作答") + " · " + policies[room.policy];
  details.append(el("summary",null,policy), el("small",null,"房间 "+room.id));
  if(allow)meta.append(button("调整组队",changePolicy));
  for(const node of bindings){
    meta.append(button("定位图中节点 · "+node.title,()=>{
      dock.close();
      emit("locate-board",node.id);
    }));
  }
  if(!bindings.length)details.append(el("small","muted","尚未关联画布节点，派单不会自动建图"));
  if(unavailable)meta.append(el("small","warn","席位状态读取失败，请刷新或查看轨迹。"));
  details.open=$("context").dataset.id===room.id && !!$("context").querySelector("details[open]");
  $("context").dataset.id=room.id;
  $("context").replaceChildren(details,meta,info,bar);
  drawSeats(tasks);
}

function drawAlerts(){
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
    const line = current ? (TASK_STAGES[taskStage(current,progress())]||"进度待核") + " · " + current.title : offer ? "待认领 · " + offer.title :
      room.status === "review" && id === room.reviewer ? "等待复核" : s.provider === "unbound" ? "等待绑定" : "空闲";
    const seat = el("div","hv-member");
    const mark=el("i","hv-mark",s.name.trim().match(/^./u)?.[0]||"•");
    mark.setAttribute("aria-hidden","true");
    seat.dataset.link=s.provider;
    seat.append(mark);
    const provider = {unbound:"未绑定",mcp:"已绑定"}[s.provider] || s.provider;
    seat.append(el("b",null,s.name), el("small",null,id + " · " + provider + " · L" + s.level),
                el("span",null,room.status === "paused" ? "暂停" : line));
    seat.querySelector("span").title=room.status==="paused"?"暂停":line;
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
  renderTasks({tasks, allow, label, button, respond, assign, ...progress()});
}

function form(...args){
  if(busy)return fail("BUSY");
  openForm(...args);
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

// 静默查询不占用用户命令锁。新的写入、切换或关闭使旧查询失效；无变化时保留焦点和内容。
async function refreshRoom(){
  const ticket=revision,id=room.id;
  const current=()=>ticket===revision && room?.id===id && !$("dialog").open;
  const result=await hiveCommand({action:"open",room:id});
  if(!current())return;
  if(!result.ok)return fail(result.error?.code);
  const status=await post("/desktop/seats",{action:"status",room:id});
  if(!current())return;
  const next=result.data.room,leases=status.leases||{},events=status.calls||{};
  if(room.revision===next.revision && room.unread===next.unread && room.seq===next.seq &&
    unavailable===!status.ok && JSON.stringify(leases)===JSON.stringify(managed)&&JSON.stringify(events)===JSON.stringify(calls))return;
  if(room.revision!==next.revision)updateBoard(next);
  room=next;
  managed=leases;
  calls=events;
  unavailable=!status.ok;
  draw();
}

async function loop() {
  clearTimeout(timer);
  if (!dock.open && state.view !== "hive") return;
  const session=opening;
  if (!document.hidden && room && !busy && !$("dialog").open && room.status !== "completed")await refreshRoom();
  if(session===opening)timer = setTimeout(loop,3500);
}

export function initHive() {
  const view=document.getElementById("view-hive");
  for(const [control,glyph] of [[$("refresh"),"refresh"],[document.getElementById("dock-close"),"close"]]){
    control.title=control.id==="dock-close"?"关闭蜂巢":"刷新房间";
    control.setAttribute("aria-label",control.title);
    control.replaceChildren(icon(glyph));
  }
  for(const [control,glyph] of [[$("board"),"tasks"],[$("new"),"plus"],[$("add"),"plus"]]){
    control.textContent=control.textContent.replace(/^＋ /,"");
    control.prepend(icon(glyph));
  }
  document.getElementById("dock-name").before(icon("hive"));
  $("empty").querySelector(".hv-symbol").replaceChildren(icon("hive"));
  dock.append(view);
  initViews();
  on("show-room",rid=>openHive(null,rid));
  on("show-workflow-room",origin=>openHive(null,origin.room,origin));
  document.getElementById("view-flow").append(dock);
  document.getElementById("dock-close").onclick=()=>dock.close();
  document.getElementById("dock-bind").onclick=async()=>{
    if(room && linked && await bindRoom(linked.id,room.id)){dock.close();toast("房间已关联");}
  };
  dock.onclose=()=>{if(dock.open)return; opening++;revision++;clearTimeout(timer);linked=null;};
  messages=hiveChat({label,command,form,button});
  $("new").onclick = createRoom;
  $("refresh").onclick = ()=>listRooms(!linked || !!room);
  $("pause").onclick = ()=>{ command(room.status==="paused"?"resume":"pause");};
  $("board").onclick = ()=>{chat=false;messages.show(room,false,room.status==="completed");};
  $("chat").onclick = ()=>{chat=true;messages.show(room,true,room.status==="completed");};
  $("add").onclick = addTask;
  $("invite").onclick = ()=>form("邀请成员",[
    ["target","已有候选成员",{"":"创建临时席位",...room.candidates}],
    ["name","新建临时席位时填写名称"]],data=>command("invite",data));
  $("back").onclick = ()=>$("dialog").close();

  registerPanel("hive",async ()=>{await listRooms(); clearTimeout(timer);timer=setTimeout(loop,3500);});
}
