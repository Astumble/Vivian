import {projects} from "./projects.js";
import { get, post, toast } from "./api.js";
import {on} from "./store.js";

const panels = {
  rail: { id: "rail", min: 68, max: 160, initial: 84 },
  tree: { id: "tree-pane", min: 170, max: 450, initial: 264 },
  right: { id: "relation-pane", min: 180, max: 480, initial: 295 },
};
const settings = { leftClosed: false, rightClosed: false };
let revision = 0;
let saving = Promise.resolve();
let activeDrag = null;
let single = false, narrow = false, showRight = false;
let drawer=false,showTree=false,shade;

function mergeSidebar() {
  document.body.classList.add("single-sidebar");
  const rail = document.getElementById("rail"), tree = document.getElementById("tree-pane");
  const divider = document.querySelector('[data-size-pane="tree"]');
  document.getElementById("main").before(tree, divider);
  tree.prepend(rail);
  projects();
  divider.setAttribute("aria-label", "调整项目栏宽度");
}
const editorSpace = 310; // Editor plus the divider hit areas.

// Keep width changes local. Inherited custom properties on body invalidate
// the entire workbench, including every file and message in the current view.
function setWidth(panel, width) {
  if (panel.width === width) return;
  panel.width = width;
  panel.element.style.width = width + "px";
  panel.divider.setAttribute("aria-valuenow", String(width));
}

function render() {
  const compact = single && innerWidth < 1160;
  if (compact !== narrow) { narrow = compact; showRight = false; }
  const small=single && innerWidth<620;
  if(small!==drawer){drawer=small;showTree=false;showRight=false;}
  for (const [side, buttonId] of [["left", "left-toggle"], ["right", "relation-toggle"]]) {
    const closed = side === "right" && narrow ? !showRight :
      side === "left" && drawer ? !showTree : settings[side + "Closed"];
    document.body.classList.toggle(side + "-closed", closed);
    document.getElementById(buttonId).setAttribute("aria-expanded", String(!closed));
  }
  if(shade)shade.hidden=!(showTree||showRight);
  let available = Math.max(0, innerWidth - editorSpace);
  for (const [name, panel] of Object.entries(panels)) {
    if (single && name === "rail") continue;
    const width = settings[name] ?? panel.initial;
    const overlay=name==="tree"&&drawer || name==="right"&&narrow;
    const actual=overlay?Math.min(innerWidth-42,Math.max(245,width)):
      Math.max(panel.min,Math.min(width,available));
    setWidth(panel, actual);
    if (!document.body.classList.contains((name === "right" ? "right" : "left") + "-closed")) available -= actual;
  }
}

function save() {
  const body = { ...settings };
  saving = saving.then(async () => {
    const result = await post("/api/ui/sidebars", body);
    if (!result.ok) toast("侧栏设置保存失败", "error");
  });
}

function toggle(side) {
  activeDrag?.finish();
  revision++;
  if (side === "right" ? narrow : drawer) {
    const tree=side==="left";
    showTree=tree && !showTree;
    showRight=!tree && !showRight;
    render();
    // 不让键盘继续向遮住的输入框发送文字。右栏的首个按钮是急停，聚焦区域本身。
    const target=tree?(showTree?"tree-search":"left-toggle"):(showRight?"relation-pane":"relation-toggle");
    document.getElementById(target).focus({preventScroll:true});
    return;
  }
  showRight=false;
  const key = side + "Closed";
  settings[key] = !settings[key];
  render();
  save();
}

// 小窗口使用临时抽屉。调整窗口不会改写项目的侧栏宽度和开关。
function initDrawers(){
  const tree=document.getElementById("tree-pane"),right=document.getElementById("relation-pane");
  right.tabIndex=-1;
  shade=document.createElement("div");
  shade.id="pane-shade";
  shade.hidden=true;
  document.body.append(shade);
  function dismiss(restore=false){
    if(!showTree&&!showRight)return;
    const trigger=document.getElementById(showTree?"left-toggle":"relation-toggle");
    showTree=showRight=false;
    render();
    if(restore)trigger.focus({preventScroll:true});
  }
  shade.onclick=()=>dismiss(true);
  on("view-changed",()=>dismiss());
  // 顶栏和独立对话框仍可操作。快捷键或 Tab 回到正文时先收起临时侧栏。
  document.addEventListener("focusin",event=>{
    if(!showTree&&!showRight)return;
    const target=event.target;
    if(target.closest("dialog[open],.desk-menu,.context-menu,.sidebar-menu"))return;
    if((showTree?tree:right).contains(target))return;
    if(target.closest("#body,#tree-pane"))dismiss();
  });
  document.addEventListener("keydown",e=>{
    if(e.key!=="Escape" || e.defaultPrevented || e.isComposing || e.keyCode===229 || (!showTree&&!showRight))return;
    if(document.querySelector("dialog[open],#modal.on,#palette.on,.desk-menu,.context-menu"))return;
    e.preventDefault();e.stopPropagation();
    dismiss(true);
  });
}

function shortcut(event) {
  if (event.defaultPrevented || event.isComposing || !(event.ctrlKey || event.metaKey) || event.altKey || event.key.toLowerCase() !== "b"
      || document.querySelector("dialog[open]")) return;
  if(single && event.shiftKey && !document.getElementById("view-notes").classList.contains("on"))return;
  event.preventDefault();
  if (!event.repeat) toggle(event.shiftKey ? "right" : "left");
}

function bindDivider(divider) {
  const name = divider.dataset.sizePane;
  const panel = panels[name];
  panel.element = document.getElementById(panel.id);
  panel.divider = divider;
  const sign = name === "right" ? -1 : 1;
  let drag = null;
  // Reserve space for the editor and the other visible panes. Read the
  // layout once per gesture, never between pointer samples.
  function limit() {
    let other = 0;
    for (const sibling of Object.values(panels)) {
      if (sibling !== panel && !(single && sibling === panels.rail)) other += sibling.element.offsetWidth;
    }
    return Math.max(panel.width, Math.min(panel.max, innerWidth - editorSpace - other));
  }
  function clamp(value, max) {
    return Math.max(panel.min, Math.min(max, Math.round(value)));
  }
  function paint() {
    drag.frame = null;
    // Keep long messages and the flow canvas at their original dimensions
    // until release. Only the two-pixel line moves between pointer samples.
    drag.guide.style.transform = "translateX("+sign*(drag.next-drag.width)+"px)";
    divider.setAttribute("aria-valuenow", String(drag.next));
  }
  function cancel(event) {
    if(event.key!=="Escape")return;
    event.preventDefault();
    event.stopPropagation();
    finish(event);
  }
  function move(event) {
    if (drag?.id !== event.pointerId || (event.pointerType === "mouse" && !(event.buttons & 1))) return;
    const next = clamp(drag.width + sign * (event.clientX - drag.x), drag.max);
    if (next === drag.next) return;
    drag.next = next;
    if (drag.frame === null) drag.frame = requestAnimationFrame(paint);
  }
  function finish(event) {
    if (!drag || (event && "pointerId" in event && event.pointerId !== drag.id)) return;
    if (drag.frame !== null) cancelAnimationFrame(drag.frame);
    // Release can arrive before the next animation frame or beyond the last move.
    if (event?.type === "pointerup")
      drag.next = clamp(drag.width + sign * (event.clientX - drag.x), drag.max);
    const width=drag.width;
    const next=event?.type==="pointerup" ? drag.next : width;
    drag.guide.remove();
    divider.setAttribute("aria-valuenow", String(width));
    drag = activeDrag = null;
    divider.classList.remove("dragging");
    document.body.classList.remove("resizing-pane");
    document.removeEventListener("pointermove", move, true);
    document.removeEventListener("pointerup", finish, true);
    document.removeEventListener("pointercancel", finish, true);
    document.removeEventListener("keydown", cancel, true);
    window.removeEventListener("blur", finish);
    if (next !== width) {
      settings[name] = next;
      save();
    }
    render();
  }
  divider.setAttribute("aria-valuemin", String(panel.min));
  divider.setAttribute("aria-valuemax", String(panel.max));
  divider.addEventListener("pointerdown", event => {
    if (event.button !== 0 || activeDrag) return;
    event.preventDefault();
    revision++;
    const bounds=divider.getBoundingClientRect();
    const guide=document.createElement("div");
    guide.className="pane-resize-guide";
    guide.setAttribute("aria-hidden","true");
    Object.assign(guide.style,{left:Math.round(bounds.left+bounds.width/2-1)+"px",
      top:bounds.top+"px",height:bounds.height+"px"});
    drag = activeDrag = { id: event.pointerId, x: event.clientX, width: panel.width,
      next: panel.width, max: limit(), frame: null, finish, guide };
    document.body.append(guide);
    // Qt can drop mouse capture on the first move with the button still
    // held. The document and its drag overlay own the whole gesture.
    divider.focus({ preventScroll: true });
    divider.classList.add("dragging");
    document.body.classList.add("resizing-pane");
    document.addEventListener("pointermove", move, true);
    document.addEventListener("pointerup", finish, true);
    document.addEventListener("pointercancel", finish, true);
    document.addEventListener("keydown", cancel, true);
    window.addEventListener("blur", finish);
  });
  divider.addEventListener("keydown", event => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    if (activeDrag) return;
    const value = event.key === "Home" ? panel.min : event.key === "End" ? panel.max :
      panel.width + sign * (event.key === "ArrowLeft" ? -12 : 12);
    const next = clamp(value, limit());
    if (next === panel.width) return;
    revision++;
    settings[name] = next;
    render();
    save();
  });
}

export function initSidebars(desktop) {
  single = desktop;
  settings.rightClosed = desktop;
  if (single) {mergeSidebar();initDrawers();}
  document.querySelectorAll(".pane-divider").forEach(bindDivider);
  document.getElementById("left-toggle").onclick = () => toggle("left");
  document.getElementById("relation-toggle").onclick = () => toggle("right");
  document.addEventListener("keydown", shortcut);
  document.getElementById("radar-frame").addEventListener("load", event => {
    const doc = event.target.contentDocument;
    if (!doc) return;
    doc.addEventListener("keydown", shortcut);
    // Keep the embedded feed on native scrolling. Hovering stationary cursor
    // must not animate every passing article or blur a moving backdrop.
    const style = doc.createElement("style");
    style.textContent = `
      html { overscroll-behavior: contain; scroll-behavior: auto; }
      #newsList .news-card, .news-card, .intel-card {
        animation: none !important; transition: none !important;
        transform: none !important; box-shadow: none !important;
      }
      .news-card:hover, .intel-card:hover { border-color: #8aaea7; }
      .section-nav-wrap { backdrop-filter: none !important; }
    `;
    doc.head?.append(style);
  });
  window.addEventListener("resize", () => {
    if (activeDrag) activeDrag.finish();
    else render();
  });
  render();
  const before = revision;
  return get("/api/ui/sidebars").then(result => {
    if (result.ok && before === revision) {
      const { sections, hiddenPages, ...layout } = result.settings;
      Object.assign(settings, layout);
      render();
    }
    return result;
  });
}
