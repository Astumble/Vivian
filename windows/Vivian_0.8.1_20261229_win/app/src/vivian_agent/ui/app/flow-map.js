import {wireTools} from "./wire.js";
import {kinds, boardSummary, studioReady} from "./studio.js";
import { nodeOutcome } from "./flow-status.js";
import { initOrchestration } from "./orchestration.js";
import { flowConnect } from "./flow-connect.js";
import { get, post, el, toast } from "./api.js";
import { state, on, emit, loadFlows, noteById, zoneById } from "./store.js";
import { runningNotes } from "./notes.js";
import { flowActions } from "./flow-actions.js";
import { createAlignment, drawGuides } from "./flow-alignment.js";
import { W, H, arrange, bounds, clamp, edgePath, overlaps, scaleGroup } from "./flow-geometry.js";

export function initFlowMap() {
  const $ = id => document.getElementById("flow-" + id);
  const port = $("viewport"), stage = $("stage"), lines = $("lines"), select = $("note");
  const group = $("group"), marquee = $("marquee");
  const guides = $("guides");
  const nodes = new Map(), cards = new Map(), selection = new Set();
  const view = { x: 0, y: 0, s: 1 };
  const actions = flowActions({ selection, fit, copies });
  const { tools, count } = actions;
  let links = [], ready = false, loading = false, firstFit = true, space = false;
  let frame, gesture, pending, saveTimer, saving = Promise.resolve(), lastKey;
  const orchestration = initOrchestration(select, locate, () => { choose([]); fit(false); }, schedule);
  const wires=wireTools(port,choose);
  const inspector = document.getElementById("graph-panel");
  const selected = () => [...selection].map(id => nodes.get(id)).filter(Boolean);
  const active = () => state.view === "flow";
  const allowed = () => active() && !document.querySelector("dialog[open],#modal.on,#palette.on");
  const connector = flowConnect({port, stage, nodes, cards, view, allowed, choose, save, repaint:schedule});
  function save() {
    if (!ready) return;
    clearTimeout(saveTimer);
    saveTimer = null;
    const payload = { view: { ...view }, nodes: Object.fromEntries([...nodes].map(([id,p]) => [id,{ ...p }])) };
    saving = saving.then(() => post("/api/ui/flow-layout", payload)).then(result => {
      if (!result.ok) toast("布局未保存，请重试。" + result.error, "error");
    });
  }
  function saveSoon() { clearTimeout(saveTimer); saveTimer = setTimeout(save, 160); }
  function schedule() { if (!frame) frame = requestAnimationFrame(paint); }
  function box(node, x, y, w, h) {
    node.style.transform = "translate(" + x + "px," + y + "px)";
    node.style.width = w + "px";
    node.style.height = h + "px";
  }
  function transform(p) { return "translate3d("+p.x+"px,"+p.y+"px,0) scale("+p.s+")"; }
  function drawEdge([e,line,hit]) {
    const a = nodes.get(e.from), b = nodes.get(e.to);
    const branch = line.classList.contains("graph-branch") && !inspector.hidden;
    const arch = branch && Math.abs(a.x-b.x) > W*1.6 && Math.abs(a.y-b.y) < H*.6;
    const d = edgePath(a,b,e.direction==="both",e.fromSide || (arch ? "top" : ""),e.toSide || (arch ? "top" : ""), Number(line.dataset.lane));
    if (hit.getAttribute("d") !== d) hit.setAttribute("d",d);
    if (line.getAttribute("d") !== d) line.setAttribute("d",d);
  }
  function paint() {
    frame = 0;
    if (!active() || !ready) return;
    if (gesture?.guides) drawGuides(guides, gesture.guides, view);
    // A drag changes just the selected transforms and incident paths. Keep
    // controls, background and unrelated nodes out of the per-frame work.
    if (gesture?.mode === "move" && gesture.painted) {
      for (const id of selection) cards.get(id).style.transform = transform(nodes.get(id));
      for (const link of gesture.links) drawEdge(link);
      if (selection.size > 1) {
        const r = bounds(selected());
        group.style.transform = "translate("+(r.x-14)+"px,"+(r.y-14)+"px)";
      }
      return;
    }
    const { clientWidth: width, clientHeight: height } = port;
    stage.style.transform = transform(view);
    port.style.backgroundPosition = view.x+"px "+view.y+"px, 0 0";
    const spacing = Math.max(10, view.s*22) + "px";
    port.style.backgroundSize = spacing+" "+spacing+", 100% 100%";
    const percent = Math.round(view.s*100)+"%";
    if ($("percent").textContent !== percent) $("percent").textContent = percent;
    if (gesture?.mode === "pan" && gesture.painted) return;
    if (gesture) gesture.painted = true;
    for (const [id, card] of cards) {
      card.style.transform = transform(nodes.get(id));
      card.classList.toggle("selected", selection.has(id));
      const pressed = String(selection.has(id));
      if (card.getAttribute("aria-pressed") !== pressed) card.setAttribute("aria-pressed", pressed);
    }
    for (const link of links) drawEdge(link);
    group.hidden = selection.size < 2;
    tools.hidden = !selection.size || !!gesture;
    if (selection.size) {
      const r = bounds(selected());
      box(group, r.x-14, r.y-14, r.w+28, r.h+28);
      count.textContent = selection.size + " 个节点";
      actions.updateTools();
      const x = clamp(view.x + r.cx*view.s, 118, width-118);
      const y = clamp(view.y + (r.y-14)*view.s - 54, 6, height-52);
      tools.style.transform = "translate(" + x + "px," + y + "px) translateX(-50%)";
    }
    marquee.hidden = !gesture?.rect;
    if (gesture?.rect) {
      const r = gesture.rect;
      box(marquee, view.x+r.x*view.s, view.y+r.y*view.s, r.w*view.s, r.h*view.s);
    }
  }

  function fit(persist = true) {
    connector.cancel();
    if (!nodes.size || !port.clientWidth) return;
    const r = bounds([...nodes.values()]);
    view.s = clamp(Math.min((port.clientWidth-100)/r.w, (port.clientHeight-150)/r.h), .05, 1);
    view.x = port.clientWidth/2 - r.cx*view.s;
    view.y = port.clientHeight/2 - r.cy*view.s;
    schedule();
    if (persist !== false) saveSoon();
  }
  function choose(ids) {
    selection.clear();
    for (const id of ids) if (nodes.has(id)) selection.add(id);
    if (selection.size && noteById([...selection][0])) select.value = [...selection][0];
    if (selection.size === 1) orchestration.select(select.value);
    schedule();
  }
  function locate(id) {
    connector.cancel();
    const p = nodes.get(id);
    if (!p) return;
    choose([id]);
    view.x = port.clientWidth/2 - (p.x+W*p.s/2)*view.s;
    view.y = port.clientHeight/2 - (p.y+H*p.s/2)*view.s;
    port.focus({preventScroll:true});
    saveSoon();
  }
  function copies(pairs) {
    const originals = pairs.map(([id]) => nodes.get(id)).filter(Boolean);
    if (!originals.length) return;
    const offset = bounds(originals).h + 36;
    for (const [from, to] of pairs) {
      const p = nodes.get(from);
      if (p) nodes.set(to, { ...p, y:p.y+offset });
    }
    choose(pairs.map(([,id]) => id));
    const r = bounds(selected());
    if ((r.y+r.h)*view.s+view.y > port.clientHeight-60) view.y = port.clientHeight/2-r.cy*view.s;
    save();
  }

  function render() {
    if (!active() || !ready) return;
    if (gesture) { pending = true; return; }
    const ids = state.notes.map(n => n.id);
    for (const id of nodes.keys()) if (!ids.includes(id)) { nodes.delete(id); selection.delete(id); }
    if (ids.some(id => !nodes.has(id))) arrange(nodes, ids, state.edges);
    if (selection.size) select.value = [...selection][0];
    const key = JSON.stringify([state.notes.map(n => [n.id,n.title]), state.edges]);
    if (key !== lastKey) {
      lastKey = key;
      const location = select.value || state.selectedNoteId;
      select.replaceChildren(...state.notes.map(n => new Option(n.title+" · "+n.id.slice(-4), n.id)));
      if (nodes.has(location)) select.value = location;
      $("empty").hidden = !!ids.length;
      select.disabled = $("open").disabled = !ids.length;
      for (const [id, card] of cards) if (!nodes.has(id)) { card.remove(); cards.delete(id); }
      wires.clear();
      const counts=new Map(), visited=new Map();
      const pair=e=>[e.from,e.to].sort().join("/");
      for (const e of state.edges) counts.set(pair(e),(counts.get(pair(e))||0)+1);
      lines.replaceChildren();
      links = [];
      for (const e of state.edges) {
        if (!nodes.has(e.from) || !nodes.has(e.to)) continue;
        const line = document.createElementNS(lines.namespaceURI, "path");
        line.classList.toggle("manual", e.mode !== "auto");
        line.dataset.both = String(e.direction === "both");
        line.dataset.source = e.from;
        line.dataset.target = e.to;
        lines.append(line);
        const k=pair(e), n=visited.get(k)||0;
        visited.set(k,n+1);
        const lane=(e.from===e.to?n:n-(counts.get(k)-1)/2)*36;
        links.push([e,line,wires.mount(line,e,lane)]);
      }
    }
    for (const n of state.notes) {
      let card = cards.get(n.id);
      if (!card) {
        card = el("button", "flow-node");
        card.dataset.id = n.id;
        card.append(el("span", "flow-state"), el("strong"), el("span","flow-area"));
        card.ondblclick = () => emit("open-editor", n.id);
        card.onclick = e => { if (e.detail === 0) choose([n.id]); };
        stage.append(card);
        cards.set(n.id, card);
      }
      const {status, text, reason} = nodeOutcome(n.id, state.flows.runs, runningNotes.has(n.id));
      const zone = zoneById(n.zone_id)?.name || "默认";
      card.dataset.status = status || "";
      card.firstChild.textContent = text + (n.pinned ? " · 置顶" : n.hidden ? " · 已隐藏" : "") + "   /   " + n.id.slice(-4);
      card.children[1].textContent = n.title;
      card.dataset.kind=n.kind;
      card.lastChild.textContent = boardSummary(n) || (kinds[n.kind] || "笔记") + "  ·  " + (n.agent_area || state.project || "当前项目");
      card.title = n.title + " · 权限范围 " + zone + " · 双击打开" + (reason ? "\n" + reason : "");
    }
    orchestration.refresh();
    if (ids.length && firstFit) { firstFit = false; fit(); }
    schedule();
  }

  function local(e, rect = port.getBoundingClientRect()) {
    return { x:e.clientX-rect.left-port.clientLeft, y:e.clientY-rect.top-port.clientTop };
  }
  let ignoreContextUntil = 0;
  function start(e) {
    if (!ready || gesture || !allowed() || e.button > 2 || e.target.closest("#flow-tools,#flow-zoom")) return;
    ignoreContextUntil = 0;
    if (e.button === 2 && (connector.active() || e.target.closest(".flow-node, path"))) return;
    wires.clear();
    if (e.button !== 2 && connector.down(e)) return;
    const id = e.target.closest(".flow-node")?.dataset.id;
    const pan = space || e.button === 1 || e.button === 2;
    port.focus({ preventScroll:true });
    e.preventDefault();
    if (saveTimer) save();
    const prior = [...selection];
    const add = e.shiftKey || e.ctrlKey || e.metaKey;
    if (!pan && id && add) {
      choose(selection.has(id) ? prior.filter(i => i !== id) : [...prior,id]);
      return;
    }
    if (!pan && id && !selection.has(id)) choose([id]);
    const mode = pan ? "pan" : id || e.target === group ? "move" : "box";
    if (mode === "box" && !add) choose([]);
    const rect = port.getBoundingClientRect();
    gesture = { pointer:e.pointerId, right:e.button === 2, mode, prior, add, startX:e.clientX, startY:e.clientY, origin:local(e,rect),
      points:selected().map(p => [p,{...p}]), view:{...view} };
    if (mode === "move") {
      gesture.links = links.filter(([edge]) => selection.has(edge.from) || selection.has(edge.to));
      gesture.align = createAlignment(selected(), [...nodes].filter(([id]) => !selection.has(id)).map(([,p]) => p));
    }
    port.dataset.drag = mode;
    document.addEventListener("pointermove", move, true);
    document.addEventListener("pointerup", end, true);
    document.addEventListener("pointercancel", cancel, true);
    schedule();
  }
  function moveSelection(g, free) {
    const result = g.align(g.dx, g.dy, g.view.s, free);
    g.guides = result.guides;
    for (const [node,orig] of g.points) {
      node.x = orig.x + result.dx;
      node.y = orig.y + result.dy;
    }
  }
  function move(e) {
    const g = gesture;
    if (!g || g.pointer !== e.pointerId) return;
    const dx = e.clientX-g.startX, dy = e.clientY-g.startY;
    const p = {x:g.origin.x+dx, y:g.origin.y+dy};
    if (!g.moved && Math.hypot(dx,dy)<3) return;
    g.moved = true;
    if (g.mode === "pan") {
      view.x = g.view.x+dx; view.y = g.view.y+dy;
    } else if (g.mode === "move") {
      g.dx = dx; g.dy = dy;
      moveSelection(g, e.altKey);
    } else {
      g.rect = { x:(Math.min(g.origin.x,p.x)-view.x)/view.s, y:(Math.min(g.origin.y,p.y)-view.y)/view.s,
        w:Math.abs(dx)/view.s, h:Math.abs(dy)/view.s };
      choose([...(g.add ? g.prior : []), ...[...nodes].filter(([,q]) => overlaps(q,g.rect)).map(([id]) => id)]);
    }
    schedule();
  }
  function finish() {
    if (gesture.guides) drawGuides(guides, [], view);
    gesture = null;
    delete port.dataset.drag;
    document.removeEventListener("pointermove", move, true);
    document.removeEventListener("pointerup", end, true);
    document.removeEventListener("pointercancel", cancel, true);
    if (pending) { pending = false; render(); }
    schedule();
  }
  function end(e) {
    if (gesture?.pointer !== e.pointerId) return;
    move(e);
    if (gesture.moved && gesture.mode !== "box") save();
    const { right, moved } = gesture;
    finish();
    if (right) {
      ignoreContextUntil = performance.now() + 450;
      if (!moved) openMenu(e);
    }
  }
  function cancel() {
    if (!gesture) return;
    for (const [p, orig] of gesture.points) Object.assign(p, orig);
    Object.assign(view, gesture.view);
    choose(gesture.prior);
    finish();
  }
  function zoom(factor, x=port.clientWidth/2, y=port.clientHeight/2) {
    connector.hide();
    const s = clamp(view.s*factor, .05, 4);
    view.x = x-(x-view.x)*s/view.s;
    view.y = y-(y-view.y)*s/view.s;
    view.s = s;
    schedule();
    saveSoon();
  }

  select.onchange = () => locate(select.value);
  $("open").onclick = () => emit("open-editor", select.value);
  $("fit").onclick = fit;
  $("minus").onclick = () => zoom(1/1.15);
  $("plus").onclick = () => zoom(1.15);
  $("percent").onclick = () => zoom(1/view.s);
  port.onpointerdown = start;
  port.oncontextmenu = e => {
    e.preventDefault();
    if (!ready || gesture || performance.now() < ignoreContextUntil) return;
    openMenu(e);
  };
  function openMenu(e) {
    if (connector.active()) return connector.show(e);
    connector.hide();
    const id = e.target.closest(".flow-node")?.dataset.id;
    wires.clear();
    if (!id) choose([]);
    if (id && !selection.has(id)) choose([id]);
    const point=local(e);
    actions.show(e, id, !id, {x:(point.x-view.x)/view.s,y:(point.y-view.y)/view.s});
  }
  port.addEventListener("wheel", e => {
    e.preventDefault();
    if (gesture || !ready || !allowed() || connector.active()) return;
    connector.hide();
    actions.close();
    if (e.ctrlKey || e.metaKey) {
      const factor = Math.exp(clamp(-e.deltaY*(e.deltaMode ? .04 : .0015), -.25, .25));
      const p = local(e);
      if (selection.size) scaleGroup(selected(), factor);
      else zoom(factor,p.x,p.y);
    } else {
      view.x -= e.shiftKey ? e.deltaY : e.deltaX;
      view.y -= e.shiftKey ? 0 : e.deltaY;
    }
    schedule();
    saveSoon();
  }, {passive:false});
  document.addEventListener("keydown", e => {
    if (!allowed() || e.target.closest("#graph-panel,input,select,textarea,[contenteditable]")) return;
    if (e.key === "Alt" && gesture?.guides && !e.repeat) { moveSelection(gesture,true); schedule(); }
    if (wires.keys(e)) return;
    if (connector.active()) {
      if (e.key === "Escape") { connector.cancel(); port.focus({preventScroll:true}); }
      return;
    }
    if (e.key === "Escape") {
      if (gesture) cancel();
      else if (actions.isOpen()) { actions.close(); port.focus(); }
      else choose([]);
      return;
    }
    if (e.code === "Space" && !actions.isOpen()) { space = true; e.preventDefault(); }
    if (gesture || e.repeat || !selection.size || actions.isOpen()) return;
    const action = (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "d" ? "copy" :
      ["Delete","Backspace"].includes(e.key) ? "delete" : e.key === "Enter" && e.target === port ? "open" : null;
    if (action) { e.preventDefault(); actions.run(action); }
  });
  document.addEventListener("keyup", e => {
    if (e.code === "Space") space = false;
    if (e.key === "Alt" && gesture?.guides) { moveSelection(gesture,false); schedule(); }
  });
  window.addEventListener("blur", () => { space = false; cancel(); });
  new ResizeObserver(() => { connector.cancel(); schedule(); }).observe(port);
  on("select-node",id=>{if (active() && nodes.has(id)) choose([id]);});
  on("locate-board",id=>{if(active() && nodes.has(id)) locate(id);});
  on("place-node",({id,point})=>{ if (point && nodes.has(id)) { Object.assign(nodes.get(id),point); choose([id]); save(); } });
  on("boards-updated",render);
  on("flow-map-closed", () => { wires.clear(); connector.cancel(); actions.close(); cancel(); space = false; });
  on("flow-map-opened", async () => {
    loadFlows();
    if (ready) return render();
    if (loading) return;
    loading = true;
    const result = await get("/api/ui/flow-layout");
    loading = false;
    if (!result.ok) return toast("读取流程图布局失败，请重新进入。","error");
    for (const [id,p] of Object.entries(result.nodes || {})) nodes.set(id,p);
    if (result.view && nodes.size) { Object.assign(view, result.view); firstFit = false; }
    ready = true;
    render();
    studioReady();
  });
  on("workbench", render);
  on("flows", render);
  on("activity", () => { if (active()) loadFlows(); });
  on("agent-running", render);
  on("note-selected", id => { if (active() && id) locate(id); });
  on("edge-visibility", visible => lines.style.visibility = visible ? "visible" : "hidden");
}
