// 应用菜单。指针操作保留原选区，键盘操作结束后把焦点交回触发前的编辑器。
import {el} from "./api.js";
import {$,button,icon} from "./desktop-icons.js";
import {avatar,account} from "./account.js";

export function menus(bar,groups,profile){
  let anchor,menu,sub,parentItem,returnTo;
  const itemsOf=box=>[...box.querySelectorAll('button[role="menuitem"]')];
  const focus=node=>node?.focus({preventScroll:true});
  const moveTo=(box,index)=>{
    const rows=itemsOf(box);
    const next=rows[(index+rows.length)%rows.length];
    focus(next);
    next?.scrollIntoView({block:"nearest",inline:"nearest"});
  };
  function closeChild(restore=false){
    sub?.remove();
    if(restore)focus(parentItem);
    parentItem?.setAttribute("aria-expanded","false");
    sub=parentItem=null;
  }
  function close(restore=true){
    if(!menu)return;
    const inside=menu.contains(document.activeElement)||sub?.contains(document.activeElement);
    anchor.setAttribute("aria-expanded","false");
    closeChild();
    menu.remove();
    if(restore&&inside)focus(returnTo?.isConnected?returnTo:anchor);
    returnTo=anchor=menu=null;
  }
  function place(box,trigger,child){
    const r=trigger.getBoundingClientRect(),w=box.offsetWidth,h=box.offsetHeight;
    const x=child?(r.right+6+w<=innerWidth-5?r.right+6:r.left-6-w):r.left;
    const y=trigger===$("profile-button")?r.top-h-6:child?r.top-4:r.bottom+4;
    box.style.left=Math.max(5,Math.min(x,innerWidth-w-5))+"px";
    box.style.top=Math.max(5,Math.min(y,innerHeight-h-5))+"px";
  }
  function popup(trigger,items,child=false){
    const box=el("div","desk-menu");
    box.setAttribute("role","menu");
    box.setAttribute("aria-label",trigger.querySelector(".desk-label")?.textContent||trigger.textContent);
    box.onmousedown=e=>e.preventDefault();
    if(trigger===$("profile-button")){
      const head=el("div","desk-user");
      head.append(avatar(),el("strong","desk-label",account().name));
      box.append(head,el("hr"));
    }
    for(const [text,shortcut,run,glyph,children] of items){
      if(!text){box.append(el("hr"));continue;}
      const b=button(glyph,text,()=>{
        if(children){
          showChild();
          moveTo(sub,0);
        }else{
          close();
          run();
        }
      });
      b.tabIndex=-1;
      b.setAttribute("role","menuitem");
      function showChild(){
        if(parentItem===b)return;
        closeChild();
        if(children){
          parentItem=b;
          b.setAttribute("aria-expanded","true");
          sub=popup(b,children,true);
        }
      }
      if(!child)b.onmouseenter=showChild;
      if(children){
        b.append(icon("next"));
        b.setAttribute("aria-haspopup","menu");
        b.setAttribute("aria-expanded","false");
      }
      if(shortcut)b.append(el("kbd",null,shortcut));
      box.append(b);
    }
    document.body.append(box);
    place(box,trigger,child);
    return box;
  }
  function bind(trigger,items){
    trigger.setAttribute("aria-haspopup","menu");
    trigger.setAttribute("aria-expanded","false");
    trigger.onmousedown=e=>e.preventDefault();
    trigger.onclick=()=>{
      const was=anchor,previous=returnTo||document.activeElement;
      close();
      if(was===trigger)return;
      returnTo=previous;
      anchor=trigger;
      trigger.setAttribute("aria-expanded","true");
      menu=popup(trigger,items());
    };
  }
  const headers=Object.keys(groups()).map(title=>{
    const b=button(null,title,null,"desk-trigger");
    bind(b,()=>groups()[title]);
    b.onmouseenter=()=>{if(anchor?.parentElement===bar&&anchor!==b)b.click();};
    bar.append(b);
    return b;
  });
  bind($("profile-button"),profile);
  function activate(b,first=0){
    if(anchor!==b)b.click();
    closeChild();
    moveTo(menu,first);
  }
  window.addEventListener("resize",()=>close());
  window.addEventListener("blur",()=>close());
  document.addEventListener("pointerdown",e=>{
    if(!e.target.closest(".desk-menu,.desk-trigger,#profile-button"))close(false);
  },true);
  document.addEventListener("keydown",e=>{
    if(e.defaultPrevented||e.isComposing||e.keyCode===229)return;
    if(e.ctrlKey||e.metaKey||e.altKey){close();return;}
    const k=e.key,active=document.activeElement;
    const take=()=>{e.preventDefault();e.stopImmediatePropagation();};
    if(k==="F10"&&!e.shiftKey&&!document.querySelector("dialog[open],#modal.on,#palette.on")){
      take();
      if(!e.repeat)menu?close():activate(headers[0]);
      return;
    }
    if(!menu){
      if((headers.includes(active)||active===$("profile-button"))&&["ArrowDown","ArrowUp"].includes(k)){
        take();activate(active,k==="ArrowUp"?-1:0);
      }
      return;
    }
    if(k==="Tab"){close();e.stopImmediatePropagation();return;}
    if(k==="Escape"){
      take();if(sub)closeChild(true);else close();
      return;
    }
    if(k==="ArrowLeft"||k==="ArrowRight"){
      take();
      if(k==="ArrowLeft"&&sub)return closeChild(true);
      if(k==="ArrowRight"&&active.getAttribute("aria-haspopup")==="menu"&&menu.contains(active))return active.click();
      const n=headers.indexOf(anchor);
      if(n>=0)activate(headers[(n+headers.length+(k==="ArrowRight"?1:-1))%headers.length]);
      return;
    }
    if(!["ArrowDown","ArrowUp","Home","End"].includes(k))return;
    take();
    const box=sub?.contains(active)?sub:menu;
    if(box===menu)closeChild();
    const index=itemsOf(box).indexOf(active);
    const start=k==="Home"||k==="End"||index<0;
    moveTo(box,start?(k==="ArrowUp"||k==="End"?-1:0):index+(k==="ArrowUp"?-1:1));
  },true);
}
