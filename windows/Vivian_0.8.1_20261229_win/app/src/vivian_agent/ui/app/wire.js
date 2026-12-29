import {del, el, toast} from "./api.js";
import {loadWorkbench, emit} from "./store.js";

export function wireTools(port, choose) {
  let current, pending=false;
  const remove=el("button","btn wire-remove","删除连线 · Del");
  remove.hidden=true;
  port.append(remove);
  function clear() {
    current?.classList.remove("picked");
    current=null;
    remove.hidden=true;
  }
  function select(path) {
    clear();
    choose([]);
    current=path;
    path.classList.add("picked");
    remove.hidden=false;
    port.focus({preventScroll:true});
  }
  async function erase() {
    if (!current || pending) return;
    const id=current.dataset.edge;
    pending=true;
    try {
      const res=await del("/api/edges/"+encodeURIComponent(id));
      if (!res.ok) return toast(res.error,"error");
      clear();
      await loadWorkbench();
      emit("activity",{});
    } finally { pending=false; }
  }
  remove.onpointerdown=e=>e.stopPropagation();
  remove.onclick=erase;
  function mount(path,edge,lane) {
    const hit=path.cloneNode();
    hit.setAttribute("class","wire-hit");
    hit.removeAttribute("data-source");
    hit.removeAttribute("data-target");
    path.dataset.edge=edge.id;
    path.dataset.lane=lane;
    path.after(hit);
    hit.onpointerdown=e=>{
      if (port.hasAttribute("data-linking")) return;
      e.preventDefault();e.stopPropagation();
      select(path);
    };
    hit.oncontextmenu=e=>{e.stopPropagation();e.preventDefault();select(path);};
    return hit;
  }
  return {mount,clear,keys(e){
    if (!current) return false;
    if (e.key==="Escape") clear();
    else if (e.key==="Delete" || e.key==="Backspace") { e.preventDefault();erase(); }
    else return false;
    return true;
  }};
}
