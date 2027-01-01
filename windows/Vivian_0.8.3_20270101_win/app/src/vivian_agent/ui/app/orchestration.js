import { localAgents, defaultStep, compatible, python, required, granted, fillScripts,
  updateScripts, showFiles, historyItem, scriptIssue } from "./graph-scripts.js";
import { orchestrate } from "./api-v1.js";
import { reviewPlan } from "./graph-preflight.js";
import { inspectSession } from "./session-journal.js";
import { el, toast } from "./api.js";
import { state, on, emit } from "./store.js";

const $ = name => document.getElementById("graph-" + name);
const title = key => state.notes.find(n => n.id === key)?.title || (key ? "已移除" : "结束");
const label = key => title(key) + " · " + key.slice(-4);
const board = id=>["hive","tasks","discussion"].includes(state.notes.find(n=>n.id===id)?.kind);
const agents = () => [{id:"stub", label:"本机预演"}, ...localAgents, ...(state.agents || []).filter(a => a.kind === "runtime" && a.cancel)];
const agentName = id => agents().find(a => a.id === id)?.label || "智能体不可用";
const errors = {
  SCRIPT_INPUT:"请检查 CSV 列或 JSON 数据格式。",
  ROOM_MISSING:"请重新关联有效的房间。", ROOM_PAUSED:"已关联的房间暂停中，请核对后恢复。",
  DIRECTORY_INVALID:"请检查节点的工作目录。", OUTPUT_DENIED:"请检查 Runs 目录及写入权限。",
  SCRIPT_FILE:"请核对主脚本、并行脚本及数据文件的相对路径、大小和 UTF-8 编码。",
  NOTE_NOT_FOUND:"节点已移除，请重新配置。", FLOW_REFUSED:"连线方向已变化，请检查下一步。",
  REQUEST_CONFLICT:"任务状态已变更，请刷新状态。", PERMISSION_DENIED:"请检查节点权限和全局急停。",
  AGENT_NOT_FOUND:"请重新选择智能体。", INVALID_ARGUMENT:"请核对分支条件与目标。",
  SCHEMA_VALIDATION_FAILED:"请核对步数、节点和分支条件。", FLOW_CYCLE:"此流程包含回路，请确认后运行。"
};

function outgoing(id) {
  return state.edges.flatMap(e => e.from === id ? [{id:e.to, mode:e.mode}] :
    e.direction === "both" && e.to === id ? [{id:e.from,mode:e.mode}] : []);
}

function validPlan(plan) {
  return typeof plan.entry === "string" && Number.isInteger(plan.limit) && plan.steps &&
    typeof plan.steps === "object" && Object.hasOwn(plan.steps,plan.entry) &&
    Object.values(plan.steps).every(r => r && typeof r.review === "boolean" &&
      ["agent","next","match","contains"].every(k => typeof r[k] === "string"));
}

function choices(select, rows, key, empty) {
  const used=new Map(), names=new Set(), duplicates=new Set();
  for(const row of rows){
    if(used.has(row.id))continue;
    const name=row.label||title(row.id);
    if(names.has(name))duplicates.add(name);
    names.add(name);
    used.set(row.id,name);
  }
  const options=Array.from(used,([id,name])=>new Option(duplicates.has(name)?name+" · "+id.slice(-4):name,id));
  if (empty) options.unshift(new Option(empty, ""));
  if (key && !options.some(o => o.value === key)) options.push(new Option("失效 · 请重新选择", key));
  select.replaceChildren(...options);
  select.value = key || "";
}

export function initOrchestration(selector, locate, fit, schedule) {
  const panel = $("panel");
  let savedDraft, queued=null, responding=false, lastStatus="";
  function syncActions(value){
    responding=value;
    for(const name of ["deny","allow","cancel"]){
      const button=$(name);
      if(button)button.disabled=value;
    }
  }
  let steps = new Map(), entry, focus, run, timer, loaded = false, busy = false, last = "", pending = "";
  function get(key) {
    if (!steps.has(key)) {
      const auto = outgoing(key).filter(x => x.mode === "auto");
      steps.set(key,{...defaultStep(key),next:auto.length === 1 ? auto[0].id : "",match:"",contains:"",review:false});
    }
    return steps.get(key);
  }

  function draft() {
    const nodes = new Map(), stack = new Set();
    let cycle = false, error = "";
    function visit(key) {
      if (stack.has(key)) cycle = true;
      if (nodes.has(key) || !key || error) return;
      if (nodes.size >= 64) { error = "最多配置 64 个节点"; return; }
      const step = get(key);
      nodes.set(key,step);
      stack.add(key);
      if (!state.notes.some(n => n.id === key) || !agents().some(a => a.id === step.agent))
        error = "请检查节点或智能体是否仍然可用";
      if (step.session && (step.agent !== "dsh" || !/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$/.test(step.session)))
        error = "请检查 Vivian 兼容模式（外部 CLI） 会话编号";
      if (python(step.agent)) {
        const issue = scriptIssue(step);
        if (issue) error = title(key) + " · " + issue;
      } else if (!!step.contains !== !!step.match || (step.contains && !step.contains.trim()) || (step.match && step.next === step.match))
        error = title(key) + " 的分支需要条件和不同的目标";
      for (const dst of [step.next,step.match]) {
        if (!dst) continue;
        if (!outgoing(key).some(x => x.id === dst)) error = title(key) + " 的连线已失效";
        else visit(dst);
      }
      stack.delete(key);
    }
    visit(entry);
    const limit = Number($("limit").value);
    if (!Number.isInteger(limit) || limit < 1 || limit > 8) error = "步数须在 1 到 8 之间";
    if (!entry) error = "请先新建节点";
    const plan = {entry,limit,steps:Object.fromEntries(nodes)};
    return {plan,cycle,error};
  }

  function paint() {
    const history = run?.history || [];
    const counts = new Map();
    for (const h of history) counts.set(h.note,(counts.get(h.note) || 0) + 1);
    const plan = run?.plan || draft().plan;
    const routes = new Set(history.filter(h => h.target).map(h => h.note + "/" + h.target));
    for (const node of document.querySelectorAll("#flow-stage .flow-node")) {
      const id = node.dataset.id;
      const step = plan.steps[id];
      let badge = "";
      if (id === entry) badge = "入口";
      if (step?.match) badge += " 分支";
      if (step?.review || (step && required(step.agent))) badge += " 确认";
      if (counts.has(id)) badge += " ✓" + (counts.get(id)>1 ? " ×" + counts.get(id) : "");
      const live = run?.active && run.current === id;
      const note = live ? (run.pending?.kind==="room" ? "等待复核" : run.pending ? "等待审批" : "执行中") : counts.has(id) ? "已完成" :
        (!run?.active && run?.current === id ? run.message : "未执行");
      node.dataset.orchestrated = step ? "on" : "";
      node.querySelector(".flow-state").dataset.step = note + " · " + id.slice(-4);
      if (live) badge = run.pending?.kind==="room" ? "待复核" : run.pending ? "待确认" : "执行中";
      node.dataset.graph = badge.trim();
      node.classList.toggle("graph-current", !!run?.active && run.current === id);
      node.classList.toggle("graph-done", counts.has(id));
    }
    for (const line of document.querySelectorAll("#flow-lines path[data-edge]")) {
      const {source:a,target:b} = line.dataset;
      const both = line.dataset.both === "true";
      line.classList.toggle("graph-used",routes.has(a+"/"+b) || (both && routes.has(b+"/"+a)));
      const branch = plan.steps[a]?.match === b || (both && plan.steps[b]?.match === a);
      if (line.classList.contains("graph-branch") !== branch) schedule();
      line.classList.toggle("graph-branch",branch);
    }
  }

  function preview() {
    if(run?.active){
      $("state").removeAttribute("data-dirty");
      paint();
      return;
    }
    const {plan,error,cycle} = draft();
    const invalidLimit=!Number.isInteger(plan.limit)||plan.limit<1||plan.limit>8;
    $("limit").setAttribute("aria-invalid",String(invalidLimit));
    $("limit-hint").hidden=!invalidLimit;
    const dirty=savedDraft!==undefined && savedDraft!==JSON.stringify(plan);
    $("state").textContent=dirty?"未保存":"";
    $("state").toggleAttribute("data-dirty",dirty);
    const list = $("preview");
    list.replaceChildren(el("strong",null,"运行路径" + (cycle ? " · 含回路" : "")));
    if (error) list.append(el("div","graph-error",error));
    else {
      for (const [key,s] of Object.entries(plan.steps)) {
        const text = agentName(s.agent) + " → " + title(s.next) + (s.match ?
          (python(s.agent) ? "　未通过，最多返工 " + s.retries + " 次 → " : "　含「" + s.contains + "」→ ") + title(s.match) : "");
        const item = el("button","graph-route graph-step");
        item.append(el("strong","",title(key)),el("small","",text));
        if(key===focus)item.setAttribute("aria-current","step");
        item.onclick = () => locate(key);
        item.title = agentName(s.agent);
        list.append(item);
      }
      const ids = Object.keys(plan.steps);
      const denied = ids.filter(id => python(plan.steps[id].agent) && !granted(id));
      for (const id of denied) {
        const link = el("button","graph-route graph-error",title(id) + " · 点此开启脚本审批");
        link.onclick = () => locate(id);
        list.append(link);
      }
      if (ids.some(id=>board(id)&&plan.steps[id].agent!=="hive-room"))
        list.append(el("div","muted","只有选择「蜂巢 · 等待复核」的步骤会访问协作房间。"));
      if (!plan.steps[focus]) list.append(el("div","muted","此节点从入口不可达，不参与保存和运行。"));
    }
    $("save").disabled = $("run").disabled = busy || !loaded || !!error || !!run?.active;
    paint();
  }

  function select(id) {
    if (panel.hidden || !loaded || !id) return;
    focus = id;
    const row = get(id);
    $("node").value = id;
    choices($("agent"),agents().filter(a=>compatible(a.id,id) && (a.id!=="hive-room"||board(id))),row.agent);
    choices($("next"), outgoing(id), row.next, "结束");
    choices($("match"), outgoing(id), row.match, python(row.agent) ? "停止" : "不分支");
    fillScripts(id, row, () => select(focus));
    $("session-field").hidden = row.agent !== "dsh";
    $("session").value = row.session || "";
    const note = state.notes.find(n=>n.id===id);
    $("directory").textContent = "请使用在 " + (note?.agent_area ? "agent_workspaces/" + note.agent_area : "agent_workspace") +
      " 中创建的会话，目录不匹配会停止。编号随图保存。";
    $("condition").value = row.contains;
    $("review").checked = row.review || required(row.agent);
    $("review").disabled = required(row.agent);
    preview();
  }

  function refresh() {
    if (panel.hidden || !loaded) return;
    const key = JSON.stringify([state.notes.map(n=>[n.id,n.title]),state.edges,agents()]);
    if (last === key) return paint();
    last = key;
    entry ||= selector.value || state.notes[0]?.id;
    choices($("start"),state.notes,entry);
    if (!state.notes.some(n=>n.id === focus)) focus = selector.value || state.notes[0]?.id;
    choices($("node"),state.notes,focus);
    $("fields").disabled = !state.notes.length || !!run?.active;
    if (focus) select(focus);
    else preview();
  }

  function update() {
    if (run?.active || !focus) return;
    lastStatus="";
    entry = $("start").value;
    const agent = $("agent").value;
    const row = get(focus);
    $("session-field").hidden = agent !== "dsh";
    if (agent !== "dsh") $("session").value = "";
    const session = $("session").value.trim();
    if (session) row.session = session;
    else delete row.session;
    if (!required(row.agent)) row.review = $("review").checked;
    const change = updateScripts(row, agent);
    Object.assign(row,{agent,next:$("next").value,match:$("match").value,contains:$("condition").value});
    $("review").checked = row.review || required(agent);
    $("review").disabled = required(agent);
    if (change) select(focus);
    run = null;
    show();
  }

  function show() {
    const active = !!run?.active;
    const wasWide = panel.classList.contains("has-script");
    panel.classList.toggle("has-script", !!run?.pending?.preview?.files);
    if (wasWide !== panel.classList.contains("has-script") && !panel.hidden) requestAnimationFrame(fit);
    $("fields").disabled = busy || active || !state.notes.length;
    $("fields").hidden = active;
    $("cancel").hidden = !active;
    $("preview").hidden = active;
    $("state").textContent = !active ? "" : run.pending ? "待确认" : "执行中";
    $("save").hidden = $("run").hidden = active;
    $("message").textContent = run ? run.message + " · " + run.history.length + "/" + run.plan.limit :
      "启动前可核对依赖与权限。";
    if(run){
      $("message").append(el("small","muted","运行 "+run.id));
      if(run.current && run.status!=="completed"){
        const trace=el("button","graph-route",title(run.current)+" · 查看节点轨迹");
        trace.onclick=()=>inspectSession(run.current);
        $("message").append(trace);
      }
    }
    const finished = run && !active;
    const resultKey = finished ? run.id : "";
    if (panel.dataset.result !== resultKey) {
      panel.dataset.result = resultKey;
      if (finished) panel.scrollTop = 0;
    }
    $("output").querySelector("summary").textContent = run?.status === "completed" ? "最终输出" : "最近输出";
    const historyKey=JSON.stringify([run?.id,run?.history]);
    if($("history").historyKey!==historyKey){
      $("history").historyKey=historyKey;
      $("history").replaceChildren(...(run?.history || []).map((row,i) => historyItem(row,i,title,run.id)));
    }
    $("output").hidden = !run?.output || active;
    if (run?.status === "completed") $("output").open = true;
    $("output").querySelector("pre").textContent = run?.output || "";
    const wait = run?.pending;
    if ((wait?.token || "") !== pending) {
      pending = wait?.token || "";
      $("live").replaceChildren();
      if (wait) {
        const tool = wait.kind === "tool", room = wait.kind === "room";
        const agent = run.plan.steps[run.current].agent;
        const text = tool ? wait.name + " · " + wait.description : label(run.current) + " · " + agentName(agent);
        const actions = el("div","row");
        $("live").append(el("strong",null,text));
        if (room) {
          const open = el("button","btn","打开本次房间");
          open.onclick = () => emit("show-workflow-room",{room:wait.room,node:run.current});
          const trace=el("button","btn","席位轨迹");
          trace.onclick=()=>inspectSession(wait.room,true);
          $("live").append(el("p",null,"房间 "+wait.room+" · 完成后检查复核。关闭窗口会停止本机席位，恢复后需重新授权。"),open,trace);
        } else if (!tool) {
          const local = ["stub","fake"].includes(agent);
          const warning = python(agent) ? "将以本机用户权限运行以下代码，能访问文件和网络。只批准可信代码。每个进程限时 10 秒。" :
            agent==="note-report" ? "将上游报告保存至 Runs，并追加到本节点轨迹。原任务保持不变。" :
            agent==="note-input" ? "读取本节点的任务与上下文。" :
            agent==="hive-room" ? "等待关联房间复核。未关联时会新建本次房间，需手动接入成员。分工房间会把上游结果加入任务板，已启动的席位可能计费。独立作答只读取复核结果。" : local ? (agent === "stub" ? "本机演练，不写入笔记。" : "本机任务，结果写入笔记日志。") :
            "将发送本笔记的任务、上下文和上游结果，可能计费。结果写入对话日志。";
          $("live").append(el("p",null,warning));
          if (wait.preview?.files) showFiles($("live"), wait.preview);
          if (agent === "dsh") {
            const session = run.plan.steps[run.current].session;
            $("live").append(el("p","warn",(session ? "续接会话 " + session + "，使用已有历史。" : "单次任务。") +
              "Vivian 兼容模式（外部 CLI） 沿用本机工具与文件权限。"));
          }
          $("live").append(el("p",null,"进度已保存。稍后可从「视图」打开运行设置继续。"));
          if (wait.input || wait.preview?.report) $("live").append(el("pre",null,wait.preview?.report || wait.input));
        }
        for (const allow of [false,true]) {
          const b = el("button", allow ? "btn primary":"btn", allow ? (room ? "检查复核" : tool ? "允许本次工具":"批准此步") : (room ? "停止等待" : "拒绝"));
          b.id = allow ? "graph-allow":"graph-deny";
          b.onclick = () => act({action:"decide", id:run.id, token:wait.token,allow});
          actions.append(b);
        }
        $("live").append(actions);
        if (!panel.hidden) panel.scrollTop = 0;
      }
    }
    preview();
  }

  async function act(data) {
    const responds=data.action==="cancel"||data.action==="decide";
    if(responds){
      if(responding || !run?.active || data.id!==run.id ||
          (data.action==="decide"&&data.token!==run.pending?.token))return;
      syncActions(true);
    }
    if (busy) {
      // 用户操作最多排队一次。状态返回后再次校验运行编号及审批标识。
      if(responds || (data.action==="load"&&!queued))queued=data;
      return;
    }
    busy = true;
    clearTimeout(timer);
    $("save").disabled = $("run").disabled = true;
    $("fields").disabled = true;
    let result;
    try {
      result = await orchestrate(data);
      if (!result.ok) {
        lastStatus="";
        $("message").textContent = errors[result.error?.code] || "连接失败，重新打开运行设置可查询状态。";
        if (data.action !== "status") toast($("message").textContent,"error");
        return;
      }
      const response = result.data;
      if (response.saved && !validPlan(response.saved)) {
        toast("运行设置不可用，请检查配置后重新保存。","error");
        response.saved = null;
      }
      if (data.action === "save") {
        savedDraft=JSON.stringify(data.plan);
        $("message").textContent="运行设置已保存。启动前可核对依赖与权限。";
        return;
      }
      const fingerprint=JSON.stringify(response.run||null);
      if(data.action==="status" && fingerprint===lastStatus)return;
      lastStatus=fingerprint;
      run = response.run;
      if (data.action === "start") {
        panel.scrollTop = 0;
        fit();
      }
      if (data.action === "load") {
        const plan = run?.active ? run.plan : response.saved;
        run = run?.active || !loaded ? run : null;
        if (run && !run.active && response.saved && JSON.stringify(run.plan) !== JSON.stringify(response.saved)) run = null;
        const replaceDraft=!loaded || run?.active;
        if (replaceDraft) {
          const chosen = plan || run?.plan;
          steps = new Map(Object.entries(chosen?.steps || {}).map(([k,v])=>[k,{...v}]));
          entry = focus = chosen?.entry || selector.value || state.notes[0]?.id;
          $("limit").value = chosen?.limit || 8;
        }
        loaded = true;
        last = "";
        refresh();
        if(replaceDraft)savedDraft=JSON.stringify(draft().plan);
      }
      show();
    } finally {
      busy = false;
      const next=queued;
      queued=null;
      if(responding)syncActions(false);
      $("fields").disabled = !loaded || !!run?.active || !state.notes.length;
      if (loaded&&!run?.active) preview();
      if (run?.active && state.view === "flow")
        timer = setTimeout(() => act({action:"status"}), result?.ok ? 480 : 2000);
      if(next){
        if(next.action==="decide"&&(!result?.ok||run?.pending?.token!==next.token||run.id!==next.id)){
          toast("审批状态已变化，请核对当前请求。","error");
        }else act(next);
      }
    }
  }

  panel.addEventListener("keydown",event=>{
    if(event.defaultPrevented||event.isComposing||event.keyCode===229)return;
    if(event.key==="Escape"){
      event.preventDefault();
      $("toggle").click();
      document.getElementById("flow-viewport").focus({preventScroll:true});
      return;
    }
    if((event.ctrlKey||event.metaKey)&&!event.altKey&&!event.shiftKey&&event.key.toLowerCase()==="s"){
      event.preventDefault();
      if(!event.repeat&&!$("save").hidden)$("save").click();
    }
  });
  $("toggle").onclick = () => {
    panel.hidden = !panel.hidden;
    clearTimeout(timer);
    if (!panel.hidden) {
      $("toggle").focus({preventScroll:true});
      lastStatus="";
      if (loaded && run) { last = ""; refresh(); act({action:"status"}); }
      else act({action:"load"});
    } else if (run?.active) act({action:"status"});
    requestAnimationFrame(fit);
  };
  $("node").onchange = () => locate($("node").value);
  for (const key of ["start","agent","session","next","match","review","condition","limit","file","source","parallel","retries"])
    $(key).oninput = update;
  $("save").onclick = () => act({action:"save",plan:draft().plan});
  $("cancel").onclick = () => act({action:"cancel",id:run.id});
  $("run").onclick = async () => {
    const {plan,cycle,error} = structuredClone(draft());
    if (error || busy || run?.active) return;
    if (!await reviewPlan(plan,title,agentName,locate,errors)) return;
    const current=draft();
    if(current.error || JSON.stringify(current.plan)!==JSON.stringify(plan))
      return toast("计划已变化，请重新检查。","error");
    act({action:"start",plan,cycle,confirm:true,request:crypto.randomUUID().replaceAll("-","")});
  };
  on("flow-map-closed", () => clearTimeout(timer));
  on("flow-map-opened", () => { if (run?.active) act({action:"status"}); });
  return {select,refresh};
}
