import { orchestrate } from "./api-v1.js";
import { el, toast } from "./api.js";
import { state, on } from "./store.js";

const $ = name => document.getElementById("graph-" + name);
const title = key => state.notes.find(n => n.id === key)?.title || (key ? "已移除" : "结束");
const label = key => title(key) + " · " + key.slice(-4);
const agents = () => [{id:"stub", label:"离线演练"}, ...(state.agents || []).filter(a => a.kind === "runtime" && a.cancel)];
const agentName = id => agents().find(a => a.id === id)?.label || "智能体不可用";
const errors = {
  NOTE_NOT_FOUND:"笔记已移除，请重新配置。", FLOW_REFUSED:"连线方向已变化，请检查下一步。",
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
  const options = rows.map(row => new Option(row.label || label(row.id), row.id));
  if (empty) options.unshift(new Option(empty, ""));
  if (key && !options.some(o => o.value === key)) options.push(new Option("失效 · 请重新选择", key));
  select.replaceChildren(...options);
  select.value = key || "";
}

export function initOrchestration(selector, locate, fit, schedule) {
  const panel = $("panel");
  let steps = new Map(), entry, focus, run, timer, loaded = false, busy = false, last = "", pending = "";
  function get(key) {
    if (!steps.has(key)) {
      const auto = outgoing(key).filter(x => x.mode === "auto");
      steps.set(key,{agent:"stub",next:auto.length === 1 ? auto[0].id : "",match:"",contains:"",review:false});
    }
    return steps.get(key);
  }

  function draft() {
    const nodes = new Map(), stack = new Set();
    let cycle = false, error = "";
    function visit(key) {
      if (stack.has(key)) cycle = true;
      if (nodes.has(key) || !key || error) return;
      if (nodes.size >= 64) { error = "最多配置 64 张卡片"; return; }
      const step = get(key);
      nodes.set(key,step);
      stack.add(key);
      if (!state.notes.some(n => n.id === key) || !agents().some(a => a.id === step.agent))
        error = "请检查笔记或智能体是否仍然可用";
      if (!!step.contains !== !!step.match || (step.contains && !step.contains.trim()) || (step.match && step.next === step.match))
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
    if (!entry) error = "请先新建笔记";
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
      if (step?.review || (step && step.agent !== "stub")) badge += " 确认";
      if (counts.has(id)) badge += " ✓" + (counts.get(id)>1 ? " ×" + counts.get(id) : "");
      const live = run?.active && run.current === id;
      const note = live ? (run.pending ? "等待审批" : "执行中") : counts.has(id) ? "已完成" :
        (!run?.active && run?.current === id ? run.message : "未执行");
      node.dataset.orchestrated = step ? "on" : "";
      node.querySelector(".flow-state").dataset.step = note + " · " + id.slice(-4);
      if (run?.active && run.current === id) badge = run.pending ? "待确认" : "执行中";
      node.dataset.graph = badge.trim();
      node.classList.toggle("graph-current", !!run?.active && run.current === id);
      node.classList.toggle("graph-done", counts.has(id));
    }
    for (const line of document.querySelectorAll("#flow-lines path")) {
      const {source:a,target:b} = line.dataset;
      line.classList.toggle("graph-used",routes.has(a+"/"+b) || routes.has(b+"/"+a));
      const branch = plan.steps[a]?.match === b || plan.steps[b]?.match === a;
      if (line.classList.contains("graph-branch") !== branch) schedule();
      line.classList.toggle("graph-branch",branch);
    }
  }

  function preview() {
    const {plan,error,cycle} = draft();
    const list = $("preview");
    list.replaceChildren(el("strong",null,"运行路径" + (cycle ? " · 含回路" : "")));
    if (error) list.append(el("div","graph-error",error));
    else {
      for (const [key,s] of Object.entries(plan.steps)) {
        const text = title(key) + " → " + title(s.next) + (s.match ? "　含「" + s.contains + "」→ " + title(s.match) : "");
        const item = el("button","graph-route",text);
        item.onclick = () => locate(key);
        item.title = agentName(s.agent);
        list.append(item);
      }
      if (!plan.steps[focus]) list.append(el("div","muted","此节点从入口不可达，不参与保存和运行。"));
    }
    $("save").disabled = $("run").disabled = busy || !loaded || !!error || !!run?.active;
    $("run").textContent = Object.values(plan.steps).some(s => s.agent !== "stub") ? "运行编排" : "离线演练";
    paint();
  }

  function select(id) {
    if (panel.hidden || !loaded || !id) return;
    focus = id;
    const row = get(id);
    $("node").value = id;
    choices($("agent"),agents(),row.agent);
    choices($("next"), outgoing(id), row.next, "结束");
    choices($("match"), outgoing(id), row.match, "不分支");
    $("condition").value = row.contains;
    $("review").checked = row.review || row.agent !== "stub";
    $("review").disabled = row.agent !== "stub";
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
    entry = $("start").value;
    const agent = $("agent").value;
    const row = get(focus);
    if (row.agent === "stub") row.review = $("review").checked;
    Object.assign(row,{agent,next:$("next").value,match:$("match").value,contains:$("condition").value});
    $("review").checked = row.review || agent !== "stub";
    $("review").disabled = agent !== "stub";
    run = null;
    show();
  }

  function show() {
    const active = !!run?.active;
    $("fields").disabled = busy || active || !state.notes.length;
    $("fields").hidden = active;
    $("cancel").hidden = !active;
    $("preview").hidden = active;
    $("toggle").textContent = !active ? "编排" : run.pending ? "编排 · 待确认" : "编排 · 执行中";
    $("save").hidden = $("run").hidden = active;
    $("message").textContent = run ? run.message + " · " + run.history.length + "/" + run.plan.limit :
      "编排独立保存，原有连线保持不变。";
    $("history").replaceChildren(...(run?.history || []).map((row,i) =>
      el("div",null,(i+1) + "　" + title(row.note) + (row.matched ? " · 命中条件" : "") + " → " + title(row.target))));
    $("output").hidden = !run?.output;
    $("output").querySelector("pre").textContent = run?.output || "";
    const wait = run?.pending;
    if ((wait?.token || "") !== pending) {
      pending = wait?.token || "";
      $("live").replaceChildren();
      if (wait) {
        const tool = wait.kind === "tool";
        const agent = run.plan.steps[run.current].agent;
        const text = tool ? wait.name + " · " + wait.description : label(run.current) + " · " + agentName(agent);
        const actions = el("div","row");
        $("live").append(el("strong",null,text));
        if (!tool) {
          const local = ["stub","fake","minimal_demo-turn"].includes(agent);
          const warning = local ? (agent === "stub" ? "本机演练，不写入笔记。" : "本机任务，结果写入笔记日志。") :
            "将发送本笔记的任务、上下文和上游结果，可能计费。结果写入对话日志。";
          $("live").append(el("p",null,warning));
          if (wait.input) $("live").append(el("pre",null,wait.input));
        }
        for (const allow of [false,true]) {
          const b = el("button", allow ? "btn primary":"btn", allow ? (tool ? "允许本次工具":"批准此步") : "拒绝");
          b.id = allow ? "graph-allow":"graph-deny";
          b.onclick = () => act({action:"decide", id:run.id, token:wait.token,allow});
          actions.append(b);
        }
        $("live").append(actions);
        if (!panel.hidden) $("live").scrollIntoView({block:"nearest"});
      }
    }
    preview();
  }

  async function act(data) {
    if (busy) {
      if (["cancel","decide","load"].includes(data.action)) setTimeout(() => act(data), 80);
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
        $("message").textContent = errors[result.error?.code] || "连接失败，重新打开编排可查询状态。";
        if (data.action !== "status") toast($("message").textContent,"error");
        return;
      }
      const response = result.data;
      if (response.saved && !validPlan(response.saved)) {
        toast("保存的编排不可用，请检查配置后重新保存。","error");
        response.saved = null;
      }
      if (data.action === "save") {
        toast("已保存本工作区的编排");
        return;
      }
      run = response.run;
      if (data.action === "start") {
        panel.scrollTop = 0;
        fit();
      }
      if (data.action === "load") {
        const plan = run?.active ? run.plan : response.saved;
        run = run?.active || !loaded ? run : null;
        if (run && !run.active && response.saved && JSON.stringify(run.plan) !== JSON.stringify(response.saved)) run = null;
        if (!loaded || run?.active) {
          const chosen = plan || run?.plan;
          steps = new Map(Object.entries(chosen?.steps || {}).map(([k,v])=>[k,{...v}]));
          entry = focus = chosen?.entry || selector.value || state.notes[0]?.id;
          $("limit").value = chosen?.limit || 8;
        }
        loaded = true;
        last = "";
        refresh();
      }
      show();
    } finally {
      busy = false;
      $("fields").disabled = !loaded || !!run?.active || !state.notes.length;
      if (loaded) preview();
      if (run?.active && state.view === "flow")
        timer = setTimeout(() => act({action:"status"}), result?.ok ? 480 : 2000);
    }
  }

  $("toggle").onclick = () => {
    panel.hidden = !panel.hidden;
    $("toggle").setAttribute("aria-expanded",String(!panel.hidden));
    clearTimeout(timer);
    if (!panel.hidden) {
      if (loaded && run) { last = ""; refresh(); act({action:"status"}); }
      else act({action:"load"});
    } else if (run?.active) act({action:"status"});
    requestAnimationFrame(fit);
  };
  $("node").onchange = () => locate($("node").value);
  for (const key of ["start","agent","next","match","review","condition","limit"])
    $(key).oninput = update;
  $("save").onclick = () => act({action:"save",plan:draft().plan});
  $("cancel").onclick = () => act({action:"cancel",id:run.id});
  $("run").onclick = () => {
    const {plan,cycle,error} = draft();
    if (error) return;
    if (cycle && !confirm("存在回路，最多执行 " + plan.limit + " 步。确认运行？")) return;
    act({action:"start",plan,cycle,confirm:true,request:crypto.randomUUID().replaceAll("-","")});
  };
  on("flow-map-closed", () => clearTimeout(timer));
  on("flow-map-opened", () => { if (run?.active) act({action:"status"}); });
  return {select,refresh};
}
