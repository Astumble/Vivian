// 同一笔记的页签原位切换，不重建按钮或丢失键盘焦点。
import {el} from "./api.js";

export function noteTabs(tabs,activate){
  const host=document.getElementById("editor-tabs");
  const panel=document.getElementById("editor-body");
  const controls=new Map();
  for(const [key,label] of tabs){
    const button=el("button","tab",label);
    button.type="button";
    button.id="note-tab-"+key;
    button.dataset.tab=key;
    button.setAttribute("role","tab");
    button.setAttribute("aria-controls",panel.id);
    button.onclick=()=>activate(key);
    controls.set(key,button);
  }
  host.addEventListener("keydown",event=>{
    const index=Array.prototype.indexOf.call(host.children,event.target);
    if(index<0 || event.ctrlKey || event.metaKey || event.altKey || event.isComposing)return;
    const n=host.children.length;
    const to={ArrowLeft:(index+n-1)%n,ArrowRight:(index+1)%n,Home:0,End:n-1};
    if(!Object.hasOwn(to,event.key))return;
    event.preventDefault();
    const target=host.children[to[event.key]];
    target.focus({preventScroll:true});
    target.click();
  });
  let currentSet;
  return (key,hasJournal)=>{
    if(currentSet!==hasJournal){
      const enabled=[...controls.values()].filter(b=>hasJournal || !["trace","approvals"].includes(b.dataset.tab));
      host.replaceChildren(...enabled);
      currentSet=hasJournal;
    }
    for(const button of host.children){
      const selected=key===button.dataset.tab;
      button.classList.toggle("on",selected);
      button.setAttribute("aria-selected",String(selected));
      button.tabIndex=selected?0:-1;
      if(selected)panel.setAttribute("aria-labelledby",button.id);
    }
  };
}
