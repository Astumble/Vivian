import {icon} from "./desktop-icons.js";
import {portrait} from "./portrait.js";
import {openNodePalette} from "./palette.js";
import {layoutHistory} from "./flow-history.js";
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
import { W, H, arrange, bounds, clamp, edgePath, overlaps, scaleGroup, toolbarPosition } from "./flow-geometry.js";

export function initFlowMap() {
  const $ = id => document.getElementById("flow-" + id);
  const port = $("viewport"), stage = $("stage"), lines = $("lines"), select = $("note");
  const group = $("group"), marquee = $("marquee");
  const guides = $("guides");
  const nodes = new Map(), cards = new Map(), selection = new Set();
  const history=layoutHistory(nodes);
  const view = { x: 0, y: 0, s: 1 };
  const actions = flowActions({ selection, fit, copies });
  const { tools, count } = actions;
  let links = [], ready = false, loading = false, firstFit = true, space = false;
  let frame, gesture, pending, lastKey, sceneDirty = true, paintedScale, percentTimer;
  let saveTimer, queuedLayout, savedLayout, saving = false;
  const orchestration = initOrchestration(select, locate, () => { choose([]); fit(false); }, schedule);
  const wires=wireTools(port,choose);
  const inspector = document.getElementById("graph-panel");
  const selected = () => [...selection].map(id => nodes.get(id)).filter(Boolean);
  const active = () => state.view === "flow" && !state.diagramSuspended;
  const allowed = () => active() && !document.querySelector("dialog[open],#modal.on,#palette.on");
  const connector = flowConnect({port, stage, nodes, cards, view, allowed, choose, save, repaint:schedule});
  function setText(node,text){
    if(node.textContent!==text)node.textContent=text;
  }
  function showPercent() {
    clearTimeout(percentTimer);
    percentTimer = null;
    setText($("percent"), Math.round(view.s*100)+"%");
  }
  async function save() {
    if (!ready) return;
    clearTimeout(saveTimer);
    saveTimer = null;
    // 只保留最后一次尚未提交的完整快照，避免较早的异步响应覆盖新布局。
    queuedLayout = { view:{...view}, nodes:Object.fromEntries([...nodes].map(([id,p])=>[id,{...p}])) };
    if (saving) return;
    saving = true;
    try {
      while (queuedLayout) {
        const payload = queuedLayout;
        queuedLayout = null;
        const key = JSON.stringify(payload);
        if (key === savedLayout) continue;
        const result = await post("/api/ui/flow-layout", payload);
        savedLayout = result.ok ? key : null;
        if (!result.ok) toast("布局未保存，请重试。" + result.error, "error");
      }
    } finally {
      saving = false;
    }
  }
  // The parent must never detach a document while its layout is still being saved.
  state.flushLayout=async()=>{
    if(saveTimer)await save();
    while(saving)await new Promise(resolve=>setTimeout(resolve,16));
    return !ready || !nodes.size || savedLayout!==null;
  };
  function saveSoon() { clearTimeout(saveTimer); saveTimer = setTimeout(save, 250); }
  // 同一帧内若内容或选区发生变化，视口请求不能吞掉这次更新。
  function scheduleView() { if (!frame) frame = requestAnimationFrame(paint); }
  function schedule() { sceneDirty = true; scheduleView(); }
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
  function updateScale(id, card) {
    const scale = nodes.get(id).s * view.s;
    card.classList.toggle("is-compact",scale < .76);
    card.classList.toggle("is-overview",scale < .47);
  }
  function placeTools(r) {
    const controls=[$("zoom"),$("legend")].map(c=>({x:c.offsetLeft,y:c.offsetTop,w:c.offsetWidth,h:c.offsetHeight}));
    const {x,y}=toolbarPosition({width:port.clientWidth,height:port.clientHeight,
      w:tools.offsetWidth,h:tools.offsetHeight,view,nodes,selection,r,controls});
    tools.style.transform="translate("+x+"px,"+y+"px)";
  }
  function paint() {
    frame = 0;
    if (!active() || !ready) return;
    if (gesture?.guides) drawGuides(guides, gesture.guides, view);
    // A drag changes just the selected transforms and incident paths. Keep
    // controls, background and unrelated nodes out of the per-frame work.
    if (!sceneDirty && gesture?.mode === "move") {
      for (const id of selection) cards.get(id).style.transform = transform(nodes.get(id));
      for (const link of gesture.links) drawEdge(link);
      if (selection.size > 1) {
        const r = bounds(selected());
        group.style.transform = "translate("+(r.x-14)+"px,"+(r.y-14)+"px)";
      }
      return;
    }
    const zoomed = paintedScale !== view.s;
    stage.style.transform = transform(view);
    if (zoomed) {
      paintedScale = view.s;
      if (!percentTimer) showPercent();
    }
    // 平移和缩放不改变世界坐标，所有节点及连线共享同一个舞台变换。
    if (!sceneDirty) {
      if (zoomed) for (const [id,card] of cards) updateScale(id,card);
      if (!tools.hidden && selection.size) placeTools(bounds(selected()));
      return;
    }
    sceneDirty = false;
    const linked=new Set();
    for(const [edge,line] of links){
      const focus=selection.has(edge.from)||selection.has(edge.to);
      line.classList.toggle("is-neighbor",focus);
      if(focus){linked.add(edge.from);linked.add(edge.to);}
    }
    for (const [id, card] of cards) {
      updateScale(id,card);
      card.classList.toggle("is-neighbor",linked.has(id)&&!selection.has(id));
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
      if(!tools.hidden){
        setText(count,selection.size + " 个节点");
        actions.updateTools();
        placeTools(r);
      }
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
  function locate(id, readable = false) {
    connector.cancel();
    const p = nodes.get(id);
    if (!p) return;
    choose([id]);
    // 主动查找时，不让远缩概览把结果缩成一个点。保留本来就合适的用户缩放。
    // 后台状态变化和自动跟随不改变缩放，也不调整节点本身。
    if (readable && port.clientWidth && port.clientHeight) {
      const desired = view.s*p.s < .7 ? .9/p.s : view.s;
      const fitWidth = (port.clientWidth-32)/(W*p.s);
      const fitHeight = (port.clientHeight-68)/(H*p.s);
      view.s = clamp(Math.min(desired, fitWidth, fitHeight), .05, 4);
    }
    view.x = port.clientWidth/2 - (p.x+W*p.s/2)*view.s;
    view.y = port.clientHeight/2 - (p.y+H*p.s/2)*view.s;
    port.focus({preventScroll:true});
    saveSoon();
  }
  // 画布用变换而非滚动定位。Tab 聚焦在视线外时只移动必要的距离，保留节点坐标、选区和历史。
  function revealFocus(id){
    const p=nodes.get(id);
    if(!p||!allowed()||gesture||connector.active())return;
    const inset=16,width=port.clientWidth,height=port.clientHeight;
    const bottom=height>235?72:inset;
    if(width<2*inset||height<inset+bottom)return;
    const s=Math.max(.05,Math.min(view.s,(width-inset*2)/(W*p.s),(height-inset-bottom)/(H*p.s)));
    const x=clamp(view.x,inset-p.x*s,width-inset-(p.x+W*p.s)*s);
    const y=clamp(view.y,inset-p.y*s,height-bottom-(p.y+H*p.s)*s);
    if(view.x===x&&view.y===y&&view.s===s)return;
    Object.assign(view,{x,y,s});
    schedule();
    saveSoon();
  }
  stage.addEventListener("focusin",event=>{
    if(event.target.matches(".flow-node:focus-visible"))revealFocus(event.target.dataset.id);
  });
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
    const all=new Set(ids);
    for (const id of nodes.keys()) if (!all.has(id)) { nodes.delete(id); selection.delete(id); }
    if (ids.some(id => !nodes.has(id))) arrange(nodes, ids, state.edges);
    if (selection.size) select.value = [...selection][0];
    const key = JSON.stringify([state.notes.map(n => [n.id,n.title]), state.edges]);
    if (key !== lastKey) {
      lastKey = key;
      const location = select.value || state.selectedNoteId;
      select.value=nodes.has(location)?location:ids[0]||"";
      select.hidden=!ids.length;
      $("empty").hidden = !!ids.length;
      $("add").hidden = $("zoom").hidden = !ids.length;
      $("legend").hidden = !state.edges.length || lines.style.visibility==="hidden";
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
        card.type="button";
        card.append(el("span", "flow-state"), el("strong"), el("span","flow-area"));
        card.ondblclick = () => emit("open-editor", n.id);
        card.onclick = e => { if (e.detail === 0) choose([n.id]); };
        stage.append(card);
        cards.set(n.id, card);
      }
      const {status, text, reason} = nodeOutcome(n.id, state.flows.runs, runningNotes.has(n.id));
      const zone = zoneById(n.zone_id)?.name || "默认";
      if(card.dataset.status!==status)card.dataset.status=status || "";
      setText(card.firstChild,text+(n.pinned?" · 置顶":n.hidden?" · 已隐藏":""));
      setText(card.children[1],n.title);
      if(card.dataset.kind!==n.kind)card.dataset.kind=n.kind;
      const kind=boardSummary(n) || (kinds[n.kind] || "笔记");
      setText(card.children[2],kind+(n.agent_area?" · "+n.agent_area:""));
      if(card.lastChild.dataset.glyph!==n.kind){
        const badge=el("i","flow-glyph");
        badge.dataset.glyph=n.kind;
        badge.setAttribute("aria-hidden","true");
        if(n.kind!=="chat")badge.append(icon(({note:"files",script:"script",tasks:"tasks",discussion:"discussion",hive:"hive"})[n.kind] || "files"));
        card.querySelector(".flow-glyph")?.remove();
        card.append(badge);
      }
      const hint=n.title+" · "+n.id.slice(-4)+" · 权限范围 "+zone+" · 双击打开"+(reason?"\n"+reason:"");
      if(card.title!==hint)card.title=hint;
      const label=[n.title,kind,card.firstChild.textContent].join("，");
      if(card.getAttribute("aria-label")!==label)card.setAttribute("aria-label",label);
    }
    orchestration.refresh();
    if (ids.length && firstFit) { firstFit = false; fit(false); }
    schedule();
  }

  function local(e, rect = port.getBoundingClientRect()) {
    return { x:e.clientX-rect.left-port.clientLeft, y:e.clientY-rect.top-port.clientTop };
  }
  let ignoreContextUntil = 0;
  function start(e) {
    if (!ready || gesture || !allowed() || e.button > 2 || e.target.closest("#flow-tools,#flow-zoom,#flow-empty button")) return;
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
      gesture.before=history.snapshot(selection);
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
    if (g.mode !== "box") scheduleView();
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
    if (gesture.moved && gesture.mode==="move") history.record(gesture.before);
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
  function zoom(factor, x=port.clientWidth/2, y=port.clientHeight/2, wheel=false) {
    connector.hide();
    const s = clamp(view.s*factor, .05, 4);
    if (s === view.s) return;
    view.x = x-(x-view.x)*s/view.s;
    view.y = y-(y-view.y)*s/view.s;
    view.s = s;
    // Qt 软件合成下，同时刷新远处的百分比会放大重绘范围。滚轮停下后再刷新数字。
    if (wheel) {
      clearTimeout(percentTimer);
      percentTimer = setTimeout(showPercent, 160);
    } else if (percentTimer) showPercent();
    scheduleView();
    saveSoon();
  }

  select.onclick=()=>{
    if(!allowed()||!nodes.size||gesture||connector.active())return;
    const counts=new Map();
    for(const n of state.notes)counts.set(n.title,(counts.get(n.title)||0)+1);
    openNodePalette(state.notes.map(({id,title,kind})=>{
      const suffix=id.slice(-4),type=kinds[kind]||"笔记";
      const keys=type+(counts.get(title)>1?" · "+suffix:"");
      return {
        label:title,keys,icon:kind==="note"?"files":kind==="chat"?"notes":kinds[kind]?kind:"flow",
        search:(type+" "+suffix).toLowerCase(),
        run:()=>{if(nodes.has(id))locate(id,true);else toast("此节点已移除","warn");},
        open:()=>{if(nodes.has(id))emit("open-editor",id);else toast("此节点已移除","warn");}
      };
    }));
  };
  $("fit").append(icon("fit"));
  $("empty").prepend(portrait("flow",kind=>emit("new-note",{kind})));
  $("deliver").prepend(icon("export"));
  select.prepend(icon("search"));
  $("fit").onclick = fit;
  $("first").prepend(icon("plus"));
  $("add").prepend(icon("plus"));
  $("first").onclick=$("add").onclick=()=>emit("new-note",{});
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
    if (gesture || !ready || !nodes.size || !allowed() || connector.active()) return;
    connector.hide();
    actions.close();
    if (e.ctrlKey || e.metaKey) {
      const factor = Math.exp(clamp(-e.deltaY*(e.deltaMode ? .04 : .0015), -.25, .25));
      if (factor === 1) return;
      if (!selection.size) {
        const p = local(e);
        return zoom(factor,p.x,p.y,true);
      }
      const before=history.snapshot(selection);
      scaleGroup(selected(),factor);
      history.record(before,"scale");
      schedule();
    } else {
      const dx = e.shiftKey ? e.deltaX || e.deltaY : e.deltaX;
      const dy = e.shiftKey ? 0 : e.deltaY;
      if (!dx && !dy) return;
      view.x -= dx;
      view.y -= dy;
      scheduleView();
    }
    saveSoon();
  }, {passive:false});
  function stepHistory(redo){
    if(!allowed()||gesture||actions.isOpen()||connector.active())return;
    const ids=history.step(redo);
    if(ids){choose(ids);saveSoon();}
  }
  on("flow-history-step",stepHistory);
  document.addEventListener("keydown", e => {
    if (!allowed() || e.defaultPrevented || !(e.target instanceof Element) ||
        e.target.closest("#graph-panel,input,select,textarea,[contenteditable]")) return;
    if((e.ctrlKey||e.metaKey)&&!e.altKey&&!e.shiftKey&&e.key.toLowerCase()==="g"&&!e.isComposing&&!select.hidden){
      e.preventDefault();
      if(!e.repeat)select.click();
      return;
    }
    if (e.key === "Alt" && gesture?.guides && !e.repeat) { moveSelection(gesture,true); scheduleView(); }
    if (wires.keys(e)) return;
    if (connector.active()) {
      if (e.key === "Escape") { connector.cancel(); port.focus({preventScroll:true}); }
      return;
    }
    if (e.key === "Escape") {
      if (gesture) cancel();
      else if (actions.isOpen()) { actions.close(); port.focus(); }
      else {
        if(tools.contains(e.target))port.focus({preventScroll:true});
        choose([]);
      }
      return;
    }
    const card=e.target.closest(".flow-node");
    if((card || e.target===port) && !actions.isOpen() && !gesture && !e.isComposing && !e.altKey){
      const key=e.key.toLowerCase();
      if((e.ctrlKey || e.metaKey) && ["z","y"].includes(key)){
        e.preventDefault();
        stepHistory(key==="y"||e.shiftKey);
        return;
      }
      if(!e.ctrlKey && !e.metaKey){
        if(key==="f"){e.preventDefault();fit();return;}
        if(card && key==="enter"){
          e.preventDefault();
          if(!e.repeat)emit("open-editor",card.dataset.id);
          return;
        }
        const delta={arrowup:[0,-1],arrowdown:[0,1],arrowleft:[-1,0],arrowright:[1,0]}[key];
        if(Array.isArray(delta)){
          if(card && !selection.has(card.dataset.id))choose([card.dataset.id]);
          if(selection.size){
            e.preventDefault();
            connector.hide();
            const before=history.snapshot(selection);
            const step=e.shiftKey?10:1;
            for(const p of selected()){p.x+=delta[0]*step;p.y+=delta[1]*step;}
            history.record(before,"nudge");
            if(card)revealFocus(card.dataset.id);
            else if(selection.size===1)revealFocus(select.value);
            schedule();
            saveSoon();
            return;
          }
        }
      }
    }
    if (e.code === "Space" && e.target===port && !actions.isOpen()) { space = true; e.preventDefault(); }
    if (gesture || e.repeat || !selection.size || actions.isOpen()) return;
    const action = (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "d" ? "copy" :
      ["Delete","Backspace"].includes(e.key) ? "delete" : e.key === "Enter" && e.target === port ? "open" : null;
    if (action) { e.preventDefault(); actions.run(action); }
  });
  document.addEventListener("keyup", e => {
    if (e.code === "Space") space = false;
    if (e.key === "Alt" && gesture?.guides) { moveSelection(gesture,false); scheduleView(); }
  });
  window.addEventListener("blur", () => { space = false; cancel(); });
  new ResizeObserver(() => { connector.cancel(); schedule(); }).observe(port);
  on("select-node",id=>{if (active() && nodes.has(id)) choose([id]);});
  on("locate-board",id=>{if(active() && nodes.has(id)) locate(id);});
  on("place-node",({id,point})=>{
    if(!active() || !nodes.has(id))return;
    const p=nodes.get(id);
    if(point)Object.assign(p,point);
    const left=p.x*view.s+view.x,top=p.y*view.s+view.y;
    if(left<12 || top<12 || left+W*p.s*view.s>port.clientWidth-12 || top+H*p.s*view.s>port.clientHeight-12){
      view.s=Math.max(.05,Math.min(view.s,(port.clientWidth-36)/(W*p.s),(port.clientHeight-36)/(H*p.s)));
      locate(id);
    }else choose([id]);
    saveSoon();
  });
  on("boards-updated",render);
  on("flow-map-closed", () => {
    wires.clear(); connector.cancel(); actions.close(); cancel(); space = false;
    if (saveTimer) save();
    if (percentTimer) showPercent();
  });
  on("flow-map-opened", async () => {
    loadFlows();
    if (ready) return render();
    if (loading) return;
    loading = true;
    const result = await get("/api/ui/flow-layout");
    loading = false;
    if (!result.ok) return toast("读取流程图布局失败，请重新进入。","error");
    for (const [id,p] of Object.entries(result.nodes || {})) nodes.set(id,p);
    if (result.view && nodes.size) {
      Object.assign(view, result.view);
      firstFit = false;
      savedLayout = JSON.stringify({view, nodes:result.nodes});
    }
    ready = true;
    render();
    studioReady();
  });
  on("workbench", render);
  on("flows", render);
  on("activity", () => { if (active()) loadFlows(); });
  on("agent-running", render);
  on("note-selected", id => { if (active() && id) locate(id); });
  on("edge-visibility", visible => {
    lines.style.visibility=visible?"visible":"hidden";
    $("legend").hidden=!visible || !links.length;
  });
}
