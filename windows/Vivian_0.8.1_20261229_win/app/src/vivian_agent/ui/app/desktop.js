import {el,toast} from "./api.js";
import {$,button,icon,native} from "./desktop-icons.js";
import {state,on,emit,noteById} from "./store.js";
import {newKey,studio,load} from "./studio.js";
import {flushNote,runningNotes,selectNote} from "./notes.js";
import {refreshAccount,avatar,account,authenticate} from "./account.js";
import {settings} from "./preferences.js";
import {openPalette} from "./palette.js";
import {openConsole} from "./interaction-console.js";

function navigation(setView){
  const entries=[];
  let index=-1,file="",scheduled=false;
  function sync(){
    $("desk-back").disabled=index<=0;
    $("desk-next").disabled=index>=entries.length-1;
  }
  function record(){
    if(scheduled)return;
    scheduled=true;
    queueMicrotask(()=>{
      scheduled=false;
      const target=["flow","interaction"].includes(state.view)?{view:state.view}:
        file?{view:"notes",file}:{view:"notes",id:state.selectedNoteId};
      if(JSON.stringify(entries[index])!==JSON.stringify(target)){
        entries.splice(index+1,Infinity,target);
        if(entries.length>100)entries.shift();
        index=entries.length-1;
      }
      sync();
    });
  }
  on("view-changed",record);
  on("workbench",record);
  on("open-file",path=>{file=path;record();});
  on("note-selected",()=>{file="";record();});
  on("preview-closed",()=>{file="";record();});
  return delta=>{
    const item=entries[index+delta];
    if(!item)return;
    index+=delta;
    if(item.file)emit("open-file",item.file);
    else{
      setView(item.view);
      if(item.view==="notes")selectNote(noteById(item.id)?.id||null);
    }
    sync();
  };
}

function cycle(selector,active,step){
  const rows=[...document.querySelectorAll(selector)].filter(b=>b.getClientRects().length);
  if(!rows.length)return toast("当前没有可切换的项目");
  const i=rows.findIndex(b=>b.matches(active));
  const next=rows[i<0?0:(i+step+rows.length)%rows.length];
  next.scrollIntoView({block:"nearest"});
  next.click();
}

function menus(bar,groups,profile){
  let anchor,menu,sub;
  function close(){
    anchor?.setAttribute("aria-expanded","false");
    menu?.remove();sub?.remove();
    anchor=menu=sub=null;
  }
  function popup(trigger,items,child=false){
    const box=el("div","desk-menu");
    box.setAttribute("role","menu");
    box.onmousedown=e=>e.preventDefault();
    if(trigger===$("profile-button")){
      const head=el("div","desk-user");
      head.append(avatar(),el("strong","desk-label",account().name));
      box.append(head,el("hr"));
    }
    for(const [text,shortcut,run,glyph,children] of items){
      if(!text){box.append(el("hr"));continue;}
      const b=button(glyph,text,()=>{
        if(children)return openSub();
        close();run();
      });
      b.setAttribute("role","menuitem");
      const openSub=()=>{
        sub?.remove();
        sub=children?popup(b,children,true):null;
      };
      if(!child)b.onmouseenter=openSub;
      if(children){b.append(icon("next"));b.setAttribute("aria-haspopup","menu");}
      if(shortcut)b.append(el("kbd",null,shortcut));
      box.append(b);
    }
    document.body.append(box);
    const r=trigger.getBoundingClientRect();
    const x=child?r.right+6:r.left;
    const y=trigger===$("profile-button")?r.top-box.offsetHeight-6:child?r.bottom-box.offsetHeight:r.bottom+5;
    box.style.left=Math.max(5,Math.min(x,innerWidth-box.offsetWidth-5))+"px";
    box.style.top=Math.max(5,Math.min(y,innerHeight-box.offsetHeight-5))+"px";
    return box;
  }
  function bind(trigger,items){
    trigger.setAttribute("aria-haspopup","menu");
    trigger.setAttribute("aria-expanded","false");
    trigger.onmousedown=e=>e.preventDefault();
    trigger.onclick=()=>{
      const was=anchor;
      close();
      if(was===trigger)return;
      anchor=trigger;
      trigger.setAttribute("aria-expanded","true");
      menu=popup(trigger,items());
    };
  }
  for(const title of Object.keys(groups())){
    const b=button(null,title,null,"desk-trigger");
    bind(b,()=>groups()[title]);
    b.onmouseenter=()=>{if(anchor?.parentElement===bar && anchor!==b)b.click();};
    bar.append(b);
  }
  bind($("profile-button"),profile);
  window.addEventListener("resize",close);
  document.addEventListener("pointerdown",e=>{
    if(!e.target.closest(".desk-menu,.desk-trigger,#profile-button"))close();
  },true);
  document.addEventListener("keydown",e=>{
    if(!menu)return;
    if(e.key==="Escape"||e.key==="Tab"){close();e.stopImmediatePropagation();return;}
    if(e.key==="ArrowDown"||e.key==="ArrowUp"){
      e.preventDefault();e.stopImmediatePropagation();
      const rows=[...(sub||menu).querySelectorAll("button")];
      const i=rows.indexOf(document.activeElement);
      const next=i<0?(e.key==="ArrowDown"?0:rows.length-1):(i+(e.key==="ArrowDown"?1:-1)+rows.length)%rows.length;
      rows[next].focus();
    }else if(e.ctrlKey)close();
  },true);
}

export async function initDesktop(setView,bindCommands){
  const live=document.querySelector('#rail-views [data-view="interaction"]');
  live.classList.add("desk-item");
  live.replaceChildren(icon("user"),el("span","desk-label","Live2D 交互"));
  $("rail-views").append(live);
  const bar=el("nav");
  bar.id="desktop-bar";
  bar.setAttribute("aria-label","应用菜单");
  bar.append($("left-toggle"));
  const go=navigation(setView);
  for(const [glyph,label,delta] of [["back","返回",-1],["next","前进",1]]){
    const b=button(glyph,"",()=>go(delta),"desk-square");
    b.id="desk-"+glyph;
    b.setAttribute("aria-label",label);
    b.title=label;b.disabled=true;
    bar.append(b);
  }
  document.body.prepend(bar);
  let zoom;
  function configure(){
    zoom=state.options?.zoom||100;
    native("zoom:"+zoom);
    $("chat-input").placeholder=state.options?.send==="ctrl"?"发送消息   Ctrl + Enter 发送 · Enter 换行":"发送消息   Enter 发送 · Shift + Enter 换行";
    bindCommands();
  }
  function resize(step){
    zoom=step?Math.max(80,Math.min(140,zoom+step)):100;
    native("zoom:"+zoom);
    toast("界面缩放 "+zoom+"%");
  }
  const click=id=>()=>$(id).click();
  const open=page=>()=>settings(page,commands,configure);
  async function openFolder(){
    const path=window.prompt("Vivian.selectProjectFolder","");
    if(!path)return;
    const result=await studio({action:"open",path});
    if(!result.ok)return toast(result.error,"error");
    if(result.current)return emit("open-project");
    await load();
    if(result.warning)toast(result.warning,"warn");
  }
  async function exit(){
    if(runningNotes.size && !confirm("仍有对话在执行，关闭当前项目窗口？"))return;
    if(!await flushNote(state.selectedNoteId))return toast("保存未完成，请检查编辑器","error");
    native("close");
  }
  function focusTree(){
    if(document.body.classList.contains("left-closed"))$("left-toggle").click();
    $("active-project").open=true;
  }
  function adjacent(delta){
    focusTree();
    cycle("#tree-list .note-tree-row",".sel",delta);
  }
  function removeSelection(){
    if(document.activeElement.matches("input,textarea,[contenteditable]"))document.execCommand("delete");
    else if(state.view==="flow" && document.querySelector(".flow-node.selected"))
      document.querySelector("#flow-tools [data-action=delete]")?.click();
    else toast("请先选中可编辑的文字或画布节点");
  }
  const edit=(text,key,action)=>[text,"Ctrl+"+key,()=>native(action)];
  const help=()=>[
    ["用户指南","",open("guide"),"files"],["键盘快捷键","Ctrl+/",open("keyboard"),"keyboard"],
    ["新功能","",open("news"),"style"],[],
    ["系统状态与故障排除","",open("status"),"flow"],["任务管理器","",open("tasks"),"clock"],
    ["数据与隐私","",open("privacy"),"shield"],[],["关于 Vivian","",open("about"),"help"]
  ];
  const login=()=>[$("profile-button").dataset.signed==="true"?"退出登录":"登录账户","",()=>authenticate(),"login"];
  const groups=()=>({
    文件:[
      ["新聊天","Ctrl+"+newKey().toUpperCase(),()=>emit("new-chat")],
      ["新建文件…","Ctrl+Shift+J",click("tree-new")],["新建项目文件…","",click("new-flow")],[],
      ["打开项目文件…","",click("flow-name")],
      ["打开项目文件夹…","Ctrl+O",openFolder],[],
      ["关闭窗口","Ctrl+W",exit],[],login(),["退出当前项目","Ctrl+Q",exit]
    ],
    编辑:[
      edit("撤销","Z","Undo"),edit("重做","Y","Redo"),[],edit("剪切","X","Cut"),edit("复制","C","Copy"),
      edit("粘贴","V","Paste"),["删除","",removeSelection],[],
      edit("全选","A","SelectAll"),[],["设置","Ctrl+,",open("general")]
    ],
    视图:[
      ["本机交互控制台","Ctrl+Shift+I",openConsole],
      ["显示或隐藏侧边栏","Ctrl+Shift+S",click("left-toggle")],
      [state.view==="flow"?"显示或隐藏运行设置":"显示或隐藏关系与记录","Ctrl+Shift+E",click(state.view==="flow"?"graph-toggle":"relation-toggle")],
      ...(state.view==="flow"?[[$("btn-edge-visibility").textContent,"",click("btn-edge-visibility")]]:[]),
      ["切换对话与画布","Ctrl+Alt+B",()=>setView(state.view==="flow"?"notes":"flow")],[],
      ["查找","Ctrl+F",()=>{focusTree();$("tree-search").focus();$("tree-search").select();}],
      ["命令面板","Ctrl+K",openPalette],[],
      ["返回","Ctrl+[",()=>go(-1)],["前进","Ctrl+]",()=>go(1)],[],
      ["上一个节点","Ctrl+Alt+[",()=>adjacent(-1)],["下一个节点","Ctrl+Alt+]",()=>adjacent(1)],
      ["上一个标签页","Ctrl+Shift+[",()=>cycle("#editor-tabs .tab",".on",-1)],
      ["下一个标签页","Ctrl+Shift+]",()=>cycle("#editor-tabs .tab",".on",1)],[],
      ["放大","Ctrl+Shift+=",()=>resize(10)],["缩小","Ctrl+-",()=>resize(-10)],
      ["实际大小","Ctrl+0",()=>resize(0)],[],["切换全屏","F11",()=>native("fullscreen")]
    ],
    帮助:help()
  });
  const commands=()=>Object.values(groups()).flat();
  const profile=()=>[
    ["个性化","",open("appearance"),"style"],["个人资料","",open("account"),"user"],
    ["设置","Ctrl+,",open("general"),"settings"],[],
    ["帮助","",null,"help",help()],login()
  ];
  menus(bar,groups,profile);
  bar.append(el("span","spacer"),$("relation-toggle"));
  $("top").hidden=true;
  $("settings").onclick=open("general");
  document.addEventListener("keydown",e=>{
    if(e.defaultPrevented||e.isComposing||e.metaKey||(!e.ctrlKey && e.key!=="F11")||
      document.querySelector("dialog[open],#modal.on,#palette.on"))return;
    const key=({BracketLeft:"[",BracketRight:"]",Equal:"=",Minus:"-",Slash:"/",Comma:","})[e.code]||e.key.toUpperCase();
    const combo=(e.ctrlKey?"Ctrl+":"")+(e.altKey?"Alt+":"")+(e.shiftKey?"Shift+":"")+key;
    if(/^Ctrl\+[ZYXCVA]$/.test(combo))return;
    const command=commands().find(c=>c[1]===combo);
    if(!command)return;
    e.preventDefault();e.stopImmediatePropagation();
    if(!e.repeat)command[2]();
  },true);
  configure();
  await refreshAccount();
}
