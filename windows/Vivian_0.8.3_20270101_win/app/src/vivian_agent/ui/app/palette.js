// 快速打开。一个原生模态焦点范围，输入法组字期间不移动选项、不执行命令。
import {el} from "./api.js";
import {$,icon} from "./desktop-icons.js";

let getCommands=()=>[],getFiles=()=>[];
let commands=[],files,filtered=[],selected=-1;
let locating=false, previousHint="";
const limit=40;

export function setCommands(provider,items){
  getCommands=provider;
  getFiles=items;
}

export function openPalette(){
  openList(false);
}

export function openNodePalette(nodes){
  openList(true,nodes);
}

function openList(isLocator,items){
  const box=$("palette");
  if(document.querySelector("dialog[open]"))return;
  locating=isLocator;
  commands=locating?items:getCommands();
  files=locating?[]:null;
  const input=$("palette-input");
  previousHint=input.placeholder;
  if(locating){
    box.setAttribute("aria-label","查找画布节点");
    input.placeholder="搜索标题、类型或短编号";
    input.setAttribute("aria-label",input.placeholder);
    $("palette-hint").lastElementChild.textContent="↵ 定位　Ctrl + ↵ 打开";
  }
  input.value="";
  render();
  box.showModal();
  box.classList.add("on");
  input.focus();
}

export function closePalette(){
  const box=$("palette");
  box.classList.remove("on");
  box.close();
  const input=$("palette-input");
  input.value="";
  input.removeAttribute("aria-activedescendant");
  if(locating){
    box.setAttribute("aria-label","快速打开");
    input.placeholder=previousHint;
    input.setAttribute("aria-label","命令或文件名");
    $("palette-hint").lastElementChild.textContent="↑ ↓ 选择　↵ 打开";
    locating=false;
  }
  $("palette-list").replaceChildren();
  commands=filtered=[];
  files=null;
}

function choose(index,scroll=false){
  const list=$("palette-list"),input=$("palette-input");
  const old=list.children[selected],row=list.children[index];
  if(index<0||!row||index===selected)return;
  old?.classList.remove("sel");
  old?.setAttribute("aria-selected","false");
  selected=index;
  row.classList.add("sel");
  row.setAttribute("aria-selected","true");
  input.setAttribute("aria-activedescendant",row.id);
  if(scroll)row.scrollIntoView({block:"nearest",behavior:"instant"});
}

function render(){
  const list=$("palette-list"),input=$("palette-input");
  const query=input.value.trim().toLowerCase();
  let matches=commands;
  if(query){
    files??=getFiles();
    const starts=[],inside=[];
    for(const item of [...commands,...files]){
      const at=item.label.toLowerCase().indexOf(query);
      if(at===0)starts.push(item);
      else if(at>0||item.search?.includes(query))inside.push(item);
    }
    matches=starts.concat(inside);
  }
  input.removeAttribute("aria-activedescendant");
  selected=-1;
  filtered=matches.slice(0,limit);
  const fragment=document.createDocumentFragment();
  filtered.forEach((command,index)=>{
    const row=el("li");
    row.id="palette-option-"+index;
    row.setAttribute("role","option");
    row.setAttribute("aria-selected","false");
    row.title=[command.label,command.keys].filter(Boolean).join("  ·  ");
    row.append(icon(command.icon||"open"),el("span","palette-name",command.label),el("span","k",command.keys||""));
    row.onpointermove=()=>choose(index);
    row.onmousedown=e=>e.preventDefault();
    row.onclick=()=>run(command);
    fragment.append(row);
  });
  if(!filtered.length)fragment.append(el("li","muted",locating?"没有匹配的节点":"没有匹配项。也可以在工作区搜索其他文件。"));
  list.replaceChildren(fragment);
  list.scrollTop=0;
  if(filtered.length)choose(0);
  $("palette-hint").firstElementChild.textContent=!query&&!locating?"常用操作":matches.length>limit?
    "共 "+matches.length+" 项，显示前 "+limit+" 项":matches.length+" 项结果";
}

function run(command,direct=false){
  if(!command||!$("palette").open)return;
  closePalette();
  if(direct&&command.open)command.open();
  else command.run();
}

export function initPalette(){
  const box=$("palette"),input=$("palette-input");
  input.parentElement.prepend(icon("search"));
  $("palette-close").onclick=closePalette;
  input.oninput=render;
  box.oncancel=e=>{e.preventDefault();closePalette();};
  box.onkeydown=event=>{
    if(event.isComposing||event.keyCode===229)return;
    const k=event.key;
    if(k==="Escape" || ((event.ctrlKey||event.metaKey)&&k.toLowerCase()==="k"))closePalette();
    else if(locating&&event.target===input&&(event.ctrlKey||event.metaKey)&&k==="Enter"){
      if(!event.repeat)run(filtered[selected],true);
    }
    else if(event.target!==input || event.ctrlKey || event.metaKey || event.altKey)return;
    else if(k==="ArrowDown"||k==="ArrowUp"||k==="PageDown"||k==="PageUp"){
      const step=k.startsWith("Page")?Math.max(1,Math.floor($("palette-list").clientHeight/42)):1;
      choose(Math.min(filtered.length-1,Math.max(0,selected+(k.endsWith("Down")?step:-step))),true);
    }else if(k==="Enter"){if(!event.repeat)run(filtered[selected]);}
    else return;
    event.preventDefault();
    event.stopPropagation();
  };
  box.onpointerdown=event=>{
    if(event.target!==box)return;
    const {left,right,top,bottom}=box.getBoundingClientRect();
    if(event.clientX<left||event.clientX>right||event.clientY<top||event.clientY>bottom){
      event.preventDefault();
      closePalette();
    }
  };
}
