/**
 * panels.js：M6 控制台四面板（版本 / 技能 / 进化 / 计划）—— 保留能力，换成新骨架。
 *
 * 每个面板都渲染四态：加载中 / 空态（告诉下一步做什么）/ 错误（带重试）/ 离线。
 */

import { get, post, el, clear, toast, stateBlock, fmtTime, fmtTokens } from "./api.js";

const loaded = {};
const loaders = new Map(Object.entries({versions:loadVersions, skills:loadSkills, evolution:loadEvolution, plan:loadPlan}));

export function registerPanel(view, load) {
  if (loaders.has(view) || typeof load !== "function") throw Error(view);
  loaders.set(view, load);
  return () => { invalidate(view); loaders.delete(view); };
}

export function invalidate(view) { delete loaded[view]; }

export async function loadPanel(view) {
  if (loaded[view]) return;
  loaded[view] = true;
  if (!loaders.has(view)) return invalidate(view);
  await loaders.get(view)();
}

async function loadVersions() {
  const host = document.getElementById("versions-body");
  host.innerHTML = "";
  host.appendChild(stateBlock("loading", "读取版本库…"));
  const data = await get("/api/versions");
  if (!data.ok) { host.innerHTML = ""; host.appendChild(stateBlock(data.offline ? "offline" : "error", data.error || "读取失败", { label: "重试", fn: () => { invalidate("versions"); loadVersions(); } })); return; }
  document.getElementById("versions-current").textContent = "current: " + (data.current || "(空)") + " · 快照 " + (data.snapshots ?? "—");
  host.innerHTML = "";
  if (!data.versions.length) { host.appendChild(stateBlock("empty", "版本库还是空的：先跑 bootstrap 或创建一个候选版本。")); return; }
  const table = el("table", "table");
  table.innerHTML = "<thead><tr><th>id</th><th>父</th><th>创建时间</th><th>hash</th><th>状态</th><th></th></tr></thead>";
  const body = el("tbody");
  data.versions.forEach((version) => {
    const row = el("tr");
    row.innerHTML = "<td class='mono'>" + version.id + "</td><td class='mono'>" + (version.parent || "—") + "</td><td>" + fmtTime(version.createdAt) + "</td><td class='mono'>" + String(version.contentHash || "").slice(0, 10) + "…</td><td>" + (version.active ? "<span class='ok'>current</span>" : "<span class='muted'>—</span>") + "</td>";
    const cell = el("td");
    const button = el("button", "btn mini", version.active ? "已是当前" : "激活");
    button.disabled = version.active;
    button.onclick = async () => {
      if (!confirm("激活 " + version.id + "？会经宿主 drain；在途回合会被 Busy 拒绝。")) return;
      button.disabled = true;
      button.textContent = "激活中…";
      const result = await post("/api/versions/activate", { version_id: version.id, approve: true });
      button.disabled = false;
      button.textContent = "激活";
      if (result.busy) return toast("宿主有在途回合，稍后重试", "error");
      if (!result.ok) return toast("失败：" + (result.error || ""), "error");
      toast("已激活 " + version.id);
      invalidate("versions"); loadVersions();
    };
    cell.appendChild(button);
    row.appendChild(cell);
    body.appendChild(row);
  });
  table.appendChild(body);
  host.appendChild(table);
}

async function loadSkills() {
  const host = document.getElementById("skills-body");
  host.innerHTML = "";
  host.appendChild(stateBlock("loading", "读取 skill 库…"));
  const data = await get("/api/skills");
  if (!data.ok) { host.innerHTML = ""; host.appendChild(stateBlock(data.offline ? "offline" : "error", data.error || "读取失败", { label: "重试", fn: () => { invalidate("skills"); loadSkills(); } })); return; }
  document.getElementById("skills-hash").textContent = "active " + data.active.length + " 个 · hash " + String(data.activeHash || "").slice(0, 14) + "…";
  host.innerHTML = "";
  if (!data.staged.length) { host.appendChild(stateBlock("empty", "staged 里没有待审 skill。用 CLI 生成一个后点刷新（批准会写审批记录并 staged→active）。")); return; }
  data.staged.forEach((item) => {
    const card = el("div", "skill-card");
    card.appendChild(el("div", "row", item.name + " · " + String(item.sha256 || "").slice(0, 12) + "… · 扫描 " + (item.scan && item.scan.ok ? "通过" : "拒绝")));
    card.appendChild(el("pre", null, item.skill_md));
    const row = el("div", "row");
    const approve = el("button", "btn primary mini", "批准并生效");
    approve.onclick = async () => {
      const result = await post("/api/skills/approve", { name: item.name, approve: true });
      if (!result.ok) return toast("失败：" + (result.error || ""), "error");
      toast("已批准：" + item.name);
      invalidate("skills"); loadSkills();
    };
    const reject = el("button", "btn mini", "拒绝");
    reject.onclick = async () => { await post("/api/skills/reject", { name: item.name }); invalidate("skills"); loadSkills(); };
    row.appendChild(approve);
    row.appendChild(reject);
    card.appendChild(row);
    host.appendChild(card);
  });
}

async function loadEvolution() {
  const host = document.getElementById("evolution-body");
  host.innerHTML = "";
  host.appendChild(stateBlock("loading", "读取候选与预算…"));
  const data = await get("/api/evolution/candidates");
  if (!data.ok) { host.innerHTML = ""; host.appendChild(stateBlock(data.offline ? "offline" : "error", data.error || "读取失败", { label: "重试", fn: () => { invalidate("evolution"); loadEvolution(); } })); return; }
  const used = data.budget && data.budget.used;
  document.getElementById("evolution-budget").textContent = used ? ("本轮预算：api " + used.api_calls + " · 源 " + used.sources + " · 深抽 " + used.deep_extracts + " · " + used.elapsed_seconds + "s" + (data.stopped_by_budget ? " · 已触顶" : "")) : "还没有预算记录";
  host.innerHTML = "";
  if (!data.candidates.length) { host.appendChild(stateBlock("empty", "还没有候选。点上方「跑一轮发现」——预算上限从 .m4/config.json 读，不可绕过。")); return; }
  const table = el("table", "table");
  table.innerHTML = "<thead><tr><th>候选</th><th>来源</th><th>score</th><th>URL</th></tr></thead>";
  const body = el("tbody");
  data.candidates.forEach((candidate) => {
    const row = el("tr");
    row.innerHTML = "<td>" + candidate.name + "</td><td>" + candidate.source + "</td><td class='mono'>" + candidate.score + "</td><td class='mono'>" + (candidate.url || "") + "</td>";
    body.appendChild(row);
  });
  table.appendChild(body);
  host.appendChild(table);
}

async function loadPlan() {
  const canvas = document.getElementById("plan-canvas");
  const stats = document.getElementById("plan-stats");
  const data = await get("/api/plan");
  if (!data.ok) { stats.textContent = data.error || "读取失败"; return; }
  const context = canvas.getContext("2d");
  context.clearRect(0, 0, canvas.width, canvas.height);
  stats.textContent = "节点 " + data.nodes.length + " · 边 " + data.edges.length + " · current " + (data.current || "—");
  const count = data.nodes.length || 1;
  const pos = {};
  data.nodes.forEach((node, index) => {
    const angle = (Math.PI * 2 * index) / count;
    pos[node.id] = { x: canvas.width / 2 + Math.cos(angle) * Math.min(300, canvas.width / 2 - 70), y: canvas.height / 2 + Math.sin(angle) * Math.min(150, canvas.height / 2 - 50) };
  });
  context.strokeStyle = "#777d91";
  data.edges.forEach((edge) => {
    const a = pos[edge.from], b = pos[edge.to];
    if (!a || !b) return;
    context.beginPath(); context.moveTo(a.x, a.y); context.lineTo(b.x, b.y); context.stroke();
  });
  data.nodes.forEach((node) => {
    const point = pos[node.id];
    context.fillStyle = node.kind === "skill" ? "#1a7f37" : node.kind === "version" ? "#9a6700" : "#0969da";
    context.beginPath(); context.arc(point.x, point.y, 6, 0, Math.PI * 2); context.fill();
    context.fillStyle = "#e1e2eb"; context.font = "11px Segoe UI";
    context.fillText(String(node.title).slice(0, 20), point.x + 9, point.y + 4);
  });
  if (!data.nodes.length) { context.fillStyle = "#b1b3be"; context.font = "13px Segoe UI"; context.fillText("图是空的：先跑一轮发现，或批准一个 skill。", 24, 40); }
}

export function initPanels() {
  document.getElementById("versions-refresh").onclick = () => { invalidate("versions"); loadVersions(); };
  document.getElementById("skills-refresh").onclick = () => { invalidate("skills"); loadSkills(); };
  document.getElementById("plan-refresh").onclick = () => { invalidate("plan"); loadPlan(); };
  document.getElementById("evolution-run").onclick = async () => {
    const button = document.getElementById("evolution-run");
    button.disabled = true; button.textContent = "发现中…";
    const result = await post("/api/evolution/discover", {});
    button.disabled = false; button.textContent = "跑一轮发现";
    if (!result.ok) return toast("失败：" + (result.error || ""), "error");
    toast("发现完成：候选 " + (result.accepted || []).length + " 个" + (result.stopped_by_budget ? "（预算触顶）" : ""));
    invalidate("evolution"); loadEvolution();
  };
}
