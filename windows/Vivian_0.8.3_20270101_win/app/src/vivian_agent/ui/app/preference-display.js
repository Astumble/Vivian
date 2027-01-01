import {el} from "./api.js";
import {button,icon} from "./desktop-icons.js";

// 缩略图由同一套字体和主题变量绘制，不读取当前项目或对话内容。
function preview(){
  const scene=el("span","theme-preview");
  scene.setAttribute("aria-hidden","true");
  const rail=el("i"),page=el("i"),face=el("img");
  face.alt="";
  face.src="/vivian.png";
  rail.append(face,el("b"),el("b"),el("b"));
  page.append(el("b"),el("b"),el("b"),el("em"));
  scene.append(rail,page);
  return scene;
}

export function colorChoices(selected,choose){
  const colors=el("div","pref-colors");
  colors.setAttribute("role","group");
  for(const [id,name] of Object.entries({iris:"鸢尾",rose:"玫瑰",ink:"墨蓝"})){
    const chip=button(null,name,()=>{
      for(const b of colors.children)b.setAttribute("aria-pressed",String(b===chip));
      choose(id);
    },"theme-choice");
    chip.prepend(preview());
    chip.append(icon("check"));
    chip.dataset.color=id;
    chip.setAttribute("aria-pressed",String(selected===id));
    colors.append(chip);
  }
  return colors;
}

export function shortcutList(commands,key){
  const list=el("div","shortcut-list");
  const generated=commands().filter(([,shortcut])=>shortcut).map(([name,shortcut])=>[name,name==="新聊天"?"Ctrl+"+key.toUpperCase():shortcut]);
  const extra=[
    ["打开应用菜单","F10"],["查找对话、笔记或文件内容","Ctrl+Shift+F"],["切换笔记预览","Ctrl+Shift+M"],
    ["保存当前文稿","Ctrl+S"],["查找画布节点 / 跳转到脚本行","Ctrl+G"],["画布适应窗口","F"],["微调所选节点","↑ ↓ ← →"],
    ["移动所选节点 10 像素","Shift+方向键"],["拖动时暂时关闭对齐","Alt"],["打开聚焦的节点","Enter"]
  ];
  const seen=new Set();
  for(const [name,keys] of [...generated,...extra]){
    if(seen.has(keys))continue;
    seen.add(keys);
    const item=el("div","pref-row");
    const kbd=el("kbd",null,keys);
    if(name==="新聊天")kbd.id="new-binding";
    item.append(el("span",null,name),kbd);
    list.append(item);
  }
  return list;
}

export function aboutVivian(){
  const product=el("div","pref-about"),face=el("img");
  face.src="/vivian.png";
  face.alt="";
  product.append(face,el("strong",null,"Vivian"),el("small",null,"VivianAgent 0.8.3　·　Windows 桌面工作台"));
  return product;
}
