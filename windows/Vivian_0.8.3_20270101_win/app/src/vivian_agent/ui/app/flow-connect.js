import { el, post, toast } from "./api.js";
import { emit, noteById, loadWorkbench, zoneCapability } from "./store.js";
import {kinds} from "./studio.js";
import { dialog } from "./flow-actions.js";
import { W, H, anchor, clamp, closestSide, curve, overlaps } from "./flow-geometry.js";

// Extensions get a snapshot of the source and drop point in canvas coordinates.
// Return the unregister function to the owner of the extension.
const extensions = new Map();
export function registerConnectionAction(id, label, run) {
  if (!id || extensions.has(id) || typeof run !== "function") throw Error("无效或重复的连线操作");
  extensions.set(id, { label, run });
  return () => extensions.delete(id);
}

export function flowConnect({port, stage, nodes, cards, view, allowed, choose, save, repaint}) {
  const plus = el("button", "flow-port", "+");
  plus.title = "拖到其他节点，或点击后右键新建下游 · Ctrl 手动线";
  plus.setAttribute("aria-label", "连接节点");
  plus.hidden = true;
  port.append(plus);
  const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.id = "flow-preview";
  svg.setAttribute("width",1);
  svg.setAttribute("height",1);
  const path = document.createElementNS(svg.namespaceURI,"path");
  svg.append(path);
  stage.querySelector("#flow-lines").after(svg);
  let hot, draft, menu, target, frame, rect, busy = false;
  const point = e => ({
    x:(e.clientX-rect.x-view.x)/view.s, y:(e.clientY-rect.y-view.y)/view.s
  });
  function hide() {
    if (!hot) return;
    hot = null;
    plus.hidden = true;
  }
  function hover(e) {
    if (draft || busy || e.buttons || port.dataset.drag || e.target === plus) return;
    if (e.target.closest("#flow-tools,#flow-zoom") || !allowed()) return hide();
    rect ??= port.getBoundingClientRect();
    const p = point(e);
    let id = e.target.closest(".flow-node")?.dataset.id;
    if (!id) {
      // Keep the gap to the button traversable, including from outside the card.
      const r = 19/view.s;
      let best = Infinity;
      for (const [key,n] of nodes) {
        const d = Math.hypot(Math.max(n.x-p.x,0,p.x-n.x-W*n.s),Math.max(n.y-p.y,0,p.y-n.y-H*n.s));
        if (d <= r && d < best) { id = key; best = d; }
      }
    }
    if (!id) return hide();
    const n = nodes.get(id);
    const {side,distance} = closestSide(n,p);
    if (distance*view.s > 19) return hide();
    if (hot?.from === id && hot.fromSide === side) return;
    hot = {from:id,fromSide:side};
    const {x,y,u,v} = anchor(n,side);
    const left = clamp(view.x+x*view.s+u*18,14,rect.width-14);
    const top = clamp(view.y+y*view.s+v*18,14,rect.height-14);
    plus.style.transform = "translate("+(left-13)+"px,"+(top-13)+"px)";
    plus.dataset.side = side;
    plus.hidden = false;
  }
  function mark(id) {
    if (id === target) return;
    cards.get(target)?.classList.remove("link-target");
    cards.get(id)?.classList.add("link-target");
    target = id;
  }
  function draw() {
    frame = null;
    if (!draft) return;
    const {from,fromSide,end,to,toSide} = draft;
    if (!nodes.has(from)) return cancel();
    const dest = to && nodes.has(to) ? anchor(nodes.get(to),toSide) : end;
    // 指针在同一侧移动时，吸附端点不变。避免反复使相同的预览路径失效。
    const d = curve(anchor(nodes.get(from),fromSide),dest);
    if (path.getAttribute("d") !== d) path.setAttribute("d",d);
    mark(to);
  }
  function update(e) {
    if (!draft || menu) return;
    const end = point(e);
    const id = e.target.closest(".flow-node")?.dataset.id;
    const to = nodes.has(id) ? id : null;
    Object.assign(draft,{end,to,toSide:to ? closestSide(nodes.get(to),end).side : null});
    if (!frame) frame = requestAnimationFrame(draw);
  }
  function cancel() {
    rect = null;
    hide();
    if (!draft) return;
    if (frame) cancelAnimationFrame(frame);
    frame = draft = null;
    mark(null);
    menu?.remove();
    menu = null;
    path.removeAttribute("d");
    delete port.dataset.linking;
    document.removeEventListener("pointermove",update,true);
    document.removeEventListener("pointerup",release,true);
    document.removeEventListener("pointerdown",outside,true);
    document.removeEventListener("pointercancel",cancel,true);
    repaint();
  }
  function outside(e) {
    if (menu?.contains(e.target)) return;
    if (!port.contains(e.target) || menu || e.target.closest("#flow-zoom,#flow-tools")) cancel();
  }
  function begin(e) {
    if (!hot || busy || !allowed()) return;
    draft = {...hot, mode:e.ctrlKey || e.metaKey ? "manual" : "auto",
      startX:e.clientX,startY:e.clientY, pointer:e.pointerId};
    hide();
    port.dataset.linking = draft.mode;
    port.focus({preventScroll:true});
    document.addEventListener("pointermove",update,true);
    document.addEventListener("pointerup",release,true);
    document.addEventListener("pointerdown",outside,true);
    document.addEventListener("pointercancel",cancel,true);
    update(e);
  }
  function down(e) {
    if (e.target === plus) {
      e.preventDefault();
      if (e.button === 0) begin(e);
      return true;
    }
    if (!draft) { hide(); return false; }
    e.preventDefault();
    if (e.button === 0) {
      update(e);
      if (draft.to) commit(draft);
      else if (e.target.closest(".flow-node")) cancel();
      else show(e);
    }
    return true;
  }
  function release(e) {
    if (!draft || menu || e.button !== 0 || draft.pointer !== e.pointerId) return;
    const click = Math.hypot(e.clientX-draft.startX,e.clientY-draft.startY)<5;
    draft.pointer = null;
    if (click) return;
    if (!port.contains(e.target)) return cancel();
    update(e);
    if (draft.to) commit(draft);
    else if (e.target.closest(".flow-node")) cancel();
    else show(e);
  }
  async function commit({from,fromSide,to,toSide,mode},created=false) {
    cancel();
    busy = true;
    try {
      const result = await post("/api/edges",{from,fromSide,to,toSide,mode,canvas:true,confirm_cycle:true});
      const loaded = await loadWorkbench();
      if (!result.ok) toast((created ? "已保留新节点。未连接。" : "") + result.error,"warn");
      else if (!loaded.ok) toast("连线已保存，请按 F5 刷新。","warn");
      else if (stage.querySelector("#flow-lines").style.visibility === "hidden")
        toast("已连接，顶部可切换连线显示。");
      if (result.ok) emit("activity", {});
      if (created && loaded.ok) {
        choose([to]);
        const p = nodes.get(to);
        if (p && port.clientWidth) {
          // The nearest free slot may be below the viewport.
          const x = view.x+p.x*view.s, y = view.y+p.y*view.s;
          view.x += clamp(x,16,Math.max(16,port.clientWidth-W*view.s-16))-x;
          view.y += clamp(y,62,Math.max(62,port.clientHeight-H*view.s-64))-y;
        }
        save();
      }
    } finally { busy = false; }
  }
  function create(link) {
    const source = noteById(link.from);
    if (!source) return;
    const title = el("input");
    const kind = el("select");
    for (const [id,name] of Object.entries(kinds)) kind.add(new Option(name,id));
    kind.value = "note";
    kind.setAttribute("aria-label","下游节点类型");
    title.placeholder = "输入下游节点标题";
    title.setAttribute("aria-label","下游节点标题");
    const {content,submit} = dialog("新建节点并连接","创建并连接",async ({box})=>{
      if (!title.value.trim()) throw Error("请输入标题");
      const zone_id = zoneCapability(source.zone_id) === "danger" ? "zone-default" : source.zone_id;
      const result = await post("/api/notes",{title:title.value.trim(),kind:kind.value,zone_id});
      if (!result.ok) throw Error(result.error);
      box.close();
      const to = result.note.meta.id;
      const n = {x:link.end.x-W/2, y:link.end.y-H/2, s:1};
      while ([...nodes.values()].some(q=>overlaps(q,{x:n.x-12,y:n.y-12,w:W+24,h:H+24}))) n.y+=H+28;
      nodes.set(to,n);
      const toSide = closestSide(n,anchor(nodes.get(link.from) || n,link.fromSide)).side;
      await commit({...link,to,toSide},true);
    });
    content.append(el("p","muted",source.title+" → "+(link.mode==="manual"?"手动关系":"自动流转")),kind,title);
    title.onkeydown = e=>{ if (e.key==="Enter" && !e.isComposing) submit.click(); };
    title.focus();
  }
  function show(e) {
    if (!draft || menu) return;
    update(e);
    draft.to = null;
    const {from,fromSide,mode,end} = draft;
    const snapshot = Object.freeze({from,fromSide,mode,end:Object.freeze({...end})});
    menu = el("div","flow-menu link-menu");
    menu.setAttribute("role","menu");
    menu.append(el("div","flow-menu-title",(mode==="manual"?"手动关系":"自动流转")+" · "+noteById(from)?.title));
    function option(icon,label,run) {
      const b = el("button");
      b.setAttribute("role","menuitem");
      b.append(el("span","",icon),label);
      b.onclick = async ()=>{
        cancel();
        port.focus({preventScroll:true});
        try { await run(snapshot); } catch (err) { toast(err.message,"error"); }
      };
      menu.append(b);
    }
    option("＋","新建节点并连接",create);
    for (const {label,run} of extensions.values()) option("↗",label,run);
    option("×","取消连线",()=>{});
    document.body.append(menu);
    menu.style.left = clamp(e.clientX,6,innerWidth-menu.offsetWidth-6)+"px";
    menu.style.top = clamp(e.clientY,6,innerHeight-menu.offsetHeight-6)+"px";
    menu.onkeydown = ev=>{
      if (!["ArrowUp","ArrowDown","Tab"].includes(ev.key)) return;
      ev.preventDefault();
      const items = [...menu.querySelectorAll("button")];
      const offset = ev.key==="ArrowUp" || ev.shiftKey ? -1 : 1;
      items[(items.indexOf(document.activeElement)+offset+items.length)%items.length].focus();
    };
    menu.querySelector("button").focus({preventScroll:true});
  }
  port.addEventListener("pointermove",hover);
  port.addEventListener("pointerleave",hide);
  window.addEventListener("resize",cancel);
  window.addEventListener("blur",cancel);
  return { down, cancel, hide, show, active:()=>!!draft };
}
