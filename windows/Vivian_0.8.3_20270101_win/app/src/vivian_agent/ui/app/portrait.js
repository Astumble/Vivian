import {el} from "./api.js";
import {icon} from "./desktop-icons.js";

// 同一张本地肖像，两种空状态。线稿不响应鼠标，也不会加入画布连线数据。
function draw(parent,tag,attrs){
  const node=document.createElementNS("http://www.w3.org/2000/svg",tag);
  for(const [key,value] of Object.entries(attrs))node.setAttribute(key,value);
  parent.append(node);
  return node;
}

// 用一条缎带把左右两个入口和中央头像连接起来。色彩来自当前工作台主题。
function ribbon(scene,variant){
  const defs=draw(scene,"defs",{});
  const gradient=(name,stops)=>{
    const id="portrait-"+variant+"-"+name;
    const fill=draw(defs,"linearGradient",{id,x1:"0%",x2:"100%",y1:"0%",y2:"24%"});
    for(const [offset,color,opacity] of stops){
      draw(fill,"stop",{offset,"stop-color":color,"stop-opacity":opacity});
    }
    return "url(#"+id+")";
  };
  const pearl=gradient("pearl",[
    [0,"white",0],[.10,"#cabee9",.19],[.19,"#c9d3ff",.5],[.3,"#f5cfbd",.37],
    [.38,"var(--accent)",.22],[.53,"#eddaf9",.34],[.69,"#bfcafa",.45],
    [.8,"#efd0c0",.29],[.91,"var(--accent)",.15],[1,"white",0]
  ]);
  const thread=gradient("thread",[
    [0,"var(--accent)",0],[.22,"var(--accent)",.4],[.36,"var(--gold)",.46],
    [.55,"#a9adf2",.24],[.72,"var(--accent)",.5],[.86,"#e2bb91",.59],[1,"var(--accent)",0]
  ]);
  const silk=draw(scene,"g",{class:"portrait-silk",opacity:variant==="flow"?.94:.73});
  const left="M-48 124C36 88 64 26 136 91C186 136 205 137 246 121";
  const right="C329 69 347 53 393 94C451 144 466 160 548 80";
  draw(silk,"path",{d:left+right+"C488 172 460 181 386 116C343 79 301 125 254 143C182 175 146 95 102 89C52 80 36 135-48 124Z",fill:pearl});
  draw(silk,"path",{d:left+right,stroke:thread,"stroke-width":.8});
  draw(silk,"path",{d:"M-42 126C29 96 68 31 139 99C196 152 218 148 251 133C323 99 339 45 395 98S488 153 542 88",stroke:"white","stroke-width":1,opacity:.98});
  draw(silk,"path",{d:"M-26 129C36 123 57 64 108 83C163 102 188 192 272 133C328 94 344 61 390 110C451 172 491 136 541 92",stroke:thread,"stroke-width":.7,opacity:.85});
}

export function portrait(variant,create){
  const base=el("div","portrait portrait-"+variant);
  if(!create)base.setAttribute("aria-hidden","true");
  const scene=draw(base,"svg",{viewBox:"0 0 500 204",class:"portrait-traces",fill:"none","aria-hidden":"true"});
  ribbon(scene,variant);
  const orbit=draw(scene,"g",{"stroke-width":.95,stroke:"currentColor"});
  draw(orbit,"ellipse",{cx:250,cy:102,rx:85,ry:85,opacity:.25,"stroke-dasharray":"2 5"});
  draw(orbit,"ellipse",{cx:250,cy:102,rx:75,ry:75,opacity:.3});
  draw(orbit,"path",{d:"M176 89A75 75 0 0 1 247 27M288 167A75 75 0 0 0 324 89",stroke:"var(--gold)",opacity:.8});
  draw(orbit,"path",{d:"M73 134C123 139 129 67 188 72M312 132C371 137 377 65 427 70",opacity:.58});
  draw(orbit,"path",{d:"M28 86C121 9 144 171 240 163 M260 41C356 33 379 195 472 118",opacity:.22});
  draw(orbit,"path",{d:"M4 111C100 26 139 172 229 171M271 33C361 32 400 178 496 93",opacity:.33,"stroke-dasharray":"1 5","stroke-linecap":"round"});
  for(const [cx,cy,r] of [[127,102,3],[373,102,3],[267,29,3],[196,154,2.5],[326,65,2],[66,43,1.8],[422,158,2]]){
    draw(scene,"circle",{cx,cy,r,fill:"white",stroke:"currentColor","stroke-width":1.2,opacity:.8});
  }
  const glints=draw(scene,"g",{class:"portrait-glints",fill:"var(--gold)"});
  for(const [x,y,s] of [[153,48,.95],[340,148,1.18],[356,140,.45],[106,161,.56],[404,38,.6]]){
    draw(glints,"path",{transform:"translate("+x+" "+y+") scale("+s+")",
      d:"M0-10Q1-1 9 0Q1 1 0 10Q-1 1-9 0Q-1-1 0-10Z"});
  }
  const frame=el("div","portrait-frame");
  const img=el("img");
  img.src="/vivian.png";
  img.alt="";
  img.draggable=false;
  frame.append(img);
  base.append(frame);
  if(create){
    for(const [key,kind,title] of [["notes","chat","新建对话节点"],["files","note","新建笔记节点"]]){
      const chip=el("button","portrait-chip chip-"+key);
      chip.type="button";
      chip.setAttribute("aria-label",title);
      chip.onclick=()=>create(kind);
      chip.append(icon(key));
      base.append(chip);
    }
  }
  return base;
}
