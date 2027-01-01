// 桌面交付界面。保存、提交复核和调用客户端各自需要一次明确动作。
import {el, post, toast} from "./api.js";
import {privatePath,deliverySources} from "./delivery-sources.js";
import {icon} from "./desktop-icons.js";
import {state, emit} from "./store.js";

const labels={code:"软件开发",wiki:"知识管理",files:"文件整理"};
const status={pending:"待核对",done:"已交付",reverted:"已回滚"};
const uuid=()=>crypto.randomUUID().replaceAll("-","");
let panel, studio, editor, load;
const btn=(text,fn,primary=false)=>{
  const b=el("button",primary?"btn primary":"btn",text);
  b.type="button";
  b.onclick=async()=>{
    if(b.disabled)return;
    b.disabled=true;
    try{await fn(b);}finally{b.disabled=false;}
  };
  return b;
};
const row=(...items)=>{
  const bar=el("div","delivery-actions");
  bar.append(...items);
  return bar;
};
function dialog(title){
  const d=panel(title,'<div class="delivery-body"></div>');
  d.classList.add("delivery-panel");
  return {d,body:d.querySelector(".delivery-body"),out:d.querySelector("output")};
}
function renderFiles(body,files){
  const multi=Object.keys(files).length>2;
  for(const [name,text] of Object.entries(files)){
    const box=el("details","delivery-file");
    box.open=!multi||!body.querySelector(".delivery-file");
    const heading=el("summary");
    const title=name.endsWith(".md")?text.match(/^# +([^\n\r]{1,120})[\r\n]/)?.[1]:"";
    heading.append(icon(name.endsWith(".patch")?"script":"files"),el("b",null,title||name));
    heading.title=name;
    if(title)heading.append(el("small",null,name));
    box.append(heading);
    const pre=el("pre");
    if(name.endsWith(".patch")&&text.length<80000){
      let added=0,removed=0;
      for(const line of text.replaceAll("\r\n","\n").split("\n")){
        const cls=/^(--- |\+\+\+ |@@)/.test(line)?"diff-header":
          line.startsWith("+")?"insert":line.startsWith("-")?"remove":"";
        pre.append(el("span",cls,line+"\n"));
        if(cls==="insert")added++;
        if(cls==="remove")removed++;
      }
      heading.append(el("small","patch-count","+"+added+"　−"+removed));
    } else pre.textContent=text;
    box.append(pre);
    body.append(box);
  }
}
async function history(id){
  const {d,body,out}=dialog(id?"交付详情":"交付记录");
  const r=await studio({action:"history",id});
  if(!r.ok)return out.textContent=r.error;
  if(!d.open)return;
  if(r.path)body.append(privatePath("交付目录",r.path));
  if(!id){
    if(!r.records.length)body.append(el("p",null,"本图暂无交付记录。"));
    for(const item of r.records){
      body.append(btn(new Date(item.created).toLocaleString()+"　"+labels[item.template]+" · "+status[item.status]+"　›",
        ()=>history(item.id)));
    }
    return;
  }
  const rec=r.record;
  body.append(el("b",null,labels[rec.template]+" · "+status[rec.status]));
  if(rec.review?.room)body.append(el("p",null,"房间 "+rec.review.room+" · "+rec.review.summary));
  renderFiles(body,r.files);
  if(rec.template==="files"&&rec.status!=="reverted"){
    body.append(btn("按清单恢复原路径",async()=>{
      if(!confirm("将未修改的文件移回清单中的原路径。遇到冲突会停止。继续？"))return;
      const undo=await studio({action:"rollback",id,signature:rec.signature,confirm:true});
      if(!undo.ok)return out.textContent=undo.error;
      d.close();emit("reload-files");toast("已恢复原路径");history(id);
    }));
  }
  const detail=el("details");
  detail.append(el("summary",null,"来源、版本与校验信息"),el("pre",null,JSON.stringify(rec,null,2)));
  body.append(detail);
}

async function review(args,config,done,fail,valid){
  const res=await studio({...args,action:"preview"});
  if(!valid())return;
  if(!res.ok)return fail(res.error);
  const {d,body,out}=dialog(labels[args.template]+" · 确认交付");
  d.classList.add("delivery-confirm");
  const info={...args,request:uuid(),signature:res.signature,confirm:true};
  const rid=config.rooms[config.review];
  const message={code:"将替换选区，保存源文件、补丁和静态检查报告。",wiki:"将导出所选笔记的任务、上下文与来源索引。",files:"将按清单移动本图文件，保留原目录结构和回滚记录。"};
  body.append(el("p",null,message[args.template]));
  body.append(privatePath("交付目录","Deliveries/"+info.request));
  renderFiles(body,res.files);
  const verdict=el("p","delivery-verdict");
  const accept=btn(args.template==="code"?"接受修改并保存":"确认交付",async()=>{
    const busy=[...d.querySelectorAll("button")].filter(b=>!b.disabled);
    busy.forEach(b=>b.disabled=true);
    d.oncancel=e=>e.preventDefault();
    out.textContent="正在保存交付记录…";
    const result=await studio({...info,action:"deliver"});
    d.oncancel=null;
    busy.forEach(b=>b.disabled=false);
    if(!result.ok)return out.textContent=result.error;
    d.close();
    emit("reload-files");
    await done(result);
    await history(result.record.id);
  },true);
  const actions=row(btn("返回修改",()=>d.close()));
  if(rid){
    const send=btn("提交蜂巢复核",async()=>{
      if(!confirm("将以上预览发到本图关联的分工房间。已启动的成员可能向供应商发送内容并产生费用。继续？"))return;
      accept.disabled=true;
      const response=await studio({...info,room:rid,action:"send-review"});
      if(!response.ok){accept.disabled=false;return out.textContent=response.error;}
      info.room=rid;
      send.remove();
      actions.prepend(btn("打开复核房间",()=>emit("show-room",rid)),check);
      showReview(response.result);
    });
    function showReview(result){
      const ready=result.status==="completed";
      accept.disabled=!ready;
      if(ready)info.review=result.review;
      verdict.textContent=ready?"复核意见 · "+result.summary:"等待成员处理。可打开房间接入席位，完成后点击「检查复核」。";
      out.textContent="";
    }
    const check=btn("检查复核",async()=>{
      const response=await studio({...info,action:"check-review"});
      if(!response.ok)return out.textContent=response.error;
      showReview(response.result);
    });
    if(res.reviewSize<=4000)actions.append(send);
    else verdict.textContent="超过房间单条任务的 4000 字上限，可直接人工审查。";
  }
  actions.append(accept);
  body.append(verdict);
  d.insertBefore(actions,out);
}

async function chooseDelivery(){
  const config=await load();
  if(!config)return;
  const {d,body,out}=dialog("工作流交付");
  d.classList.add("delivery-chooser");
  const tabs=row(), content=el("div","delivery-body");
  const buttons=new Map(), panes=new Map();
  let current="";
  tabs.classList.add("delivery-switch");
  tabs.setAttribute("role","group");
  tabs.setAttribute("aria-label","选择交付类型");
  for(const [kind,label] of Object.entries(labels)){
    const b=btn(label,()=>choose(kind));
    b.prepend(icon(({code:"script",wiki:"book",files:"folder"})[kind]));
    tabs.append(b);
    buttons.set(kind,b);
  }
  tabs.append(btn("交付记录",()=>history()));
  body.append(tabs,content);
  function choose(kind){
    current=kind;
    for(const [type,b] of buttons)b.setAttribute("aria-pressed",String(kind===type));
    out.textContent="";
    if(panes.has(kind)){
      content.replaceChildren(panes.get(kind));
      return;
    }
    const pane=el("div","delivery-body");
    panes.set(kind,pane);
    content.replaceChildren(pane);
    const fail=error=>{if(d.open&&current===kind)out.textContent=error;};
    const preview=(args,valid)=>{
      out.textContent="";
      return review({...args,template:kind},config,()=>d.close(),fail,()=>d.open&&current===kind&&valid());
    };
    if(kind==="wiki"){
      pane.append(el("p",null,"导出已保存的笔记正文、上下文和来源索引，不含对话日志。"));
      const notes=state.notes.filter(n=>n.kind==="note");
      if(!notes.length)return pane.append(el("p","muted","先新建并保存一份普通笔记。"));
      const selected=[...document.querySelectorAll("#flow-stage .flow-node.selected")].map(n=>n.dataset.id);
      const matched=selected.filter(id=>notes.some(n=>n.id===id));
      const rows=notes.map(n=>[n.id,n.title]);
      const sources=deliverySources(rows,matched.length?matched:config.inputs,kind,(notes,valid)=>preview({notes},valid));
      pane.append(sources.root);
      return;
    }
    const nodes=state.notes.filter(n=>n.kind==="script");
    if(!nodes.length)return pane.append(el("p","muted","请先新建脚本文件或脚本文件夹。"));
    const select=el("select");
    select.setAttribute("aria-label","脚本文件夹");
    for(const n of nodes)select.add(new Option(n.title,n.id,false,config.inputs.includes(n.id)));
    const area=el("div","delivery-body");
    const open=btn("打开脚本文件夹",()=>{
      const node=state.notes.find(n=>n.id===select.value);
      if(!node)return fail("对应的脚本节点已移除。");
      d.close();editor(node);
    });
    pane.append(row(select,open),area);
    if(kind==="code"){
      area.append(el("p",null,"打开并保存文件，选中要改动的代码，点击「审查选区」。可手动替换或请求本机 Agent 建议。确认差异后生成补丁和静态检查报告。"));
      return;
    }
    let serial=0;
    const sources=new Map();
    async function inventory(){
      const node=select.value, stamp=++serial;
      const previous=sources.get(node)?.values()||[];
      area.replaceChildren(el("p","muted","正在读取文件清单…"));
      const result=await studio({action:"inventory",node});
      if(!d.open||stamp!==serial||node!==select.value)return;
      area.replaceChildren();
      if(!result.ok){
        area.append(el("p","err",result.error),btn("重试",inventory));
        return;
      }
      if(current===kind)out.textContent="";
      const source=deliverySources(result.files.map(n=>[n,n]),previous,kind,(names,valid)=>preview({node,names},valid));
      sources.set(node,source);
      area.append(el("p",null,"按类型移入「已整理」，保留原目录结构。先预览清单，确认后才会移动文件。"),
        row(privatePath("来源目录",result.folder),btn("刷新文件",inventory)),source.root);
    }
    select.onchange=inventory;
    inventory();
  }
  choose(Object.hasOwn(labels,config.template)?config.template:"code");
}

export async function selection(args,text,onSaved){
  const config=await load();
  if(!config)return;
  const {d,body,out}=dialog("审查选区 · "+args.file);
  const original=el("pre",null,text), replacement=el("textarea");
  replacement.value=text;
  replacement.rows=7;
  replacement.spellcheck=false;
  replacement.setAttribute("aria-label","替换内容");
  const tools=el("details"), prompt=el("textarea"), combo=el("select");
  combo.setAttribute("aria-label","本机客户端");
  prompt.placeholder="只发送本次指令与选区，例如，补上空值判断";
  d.classList.add("delivery-selection");
  let request="",checking=false;
  const stop=btn("停止建议",()=>studio({action:"stop-suggestion",request}));
  stop.hidden=true;
  d.addEventListener("close",()=>{if(request)stop.click();});
  const suggest=btn("请求一次建议",async()=>{
    if(!combo.value||!prompt.value.trim())return out.textContent="请选择客户端并填写指令。";
    if(!confirm("将发送指令和原选区到 "+combo.selectedOptions[0].text+"，可能联网和计费。客户端可按本机权限访问文件，独立目录无法隔离系统。继续？"))return;
    request=uuid();stop.hidden=false;replacement.disabled=preview.disabled=true;
    out.textContent="正在请求建议…";
    const r=await studio({...args,action:"suggest",request,client:combo.value,instruction:prompt.value,confirm:true});
    request="";stop.hidden=true;replacement.disabled=false;
    replacement.oninput();
    if(!d.open)return;
    if(!r.ok)return out.textContent=r.error;
    replacement.value=r.replacement;
    replacement.oninput();
    out.textContent="建议已填入，核对缩进和换行后预览。";
  });
  tools.append(el("summary",null,"让本机 Agent 提出建议（可选）"),prompt,row(combo,suggest,stop));
  const preview=el("button","btn primary","预览差异");
  preview.onclick=async()=>{
    if(preview.disabled||checking||request)return;
    const draft=replacement.value;
    checking=true;preview.disabled=true;
    out.textContent="";
    const blocked=suggest.disabled;
    suggest.disabled=true;
    try{
      await review({...args,template:"code",replacement:draft},config,
        async r=>{d.close();await onSaved(r);},error=>out.textContent=error,()=>d.open&&draft===replacement.value);
    }finally{
      checking=false;
      preview.disabled=replacement.value===text;
      suggest.disabled=blocked||!combo.options.length;
    }
  };
  replacement.oninput=()=>{
    out.textContent="";
    preview.disabled=checking||Boolean(request)||replacement.value===text;
  };
  replacement.oninput();
  body.append(el("b",null,"原选区"),original,tools,el("b",null,"替换内容"),replacement,preview);
  const info=await post("/desktop/seats",{action:"status",room:""});
  for(const [key,label] of Object.entries(info.clients||{}))combo.add(new Option(label,key));
  if(!combo.options.length){suggest.disabled=true;tools.append(el("small",null,"未发现可用的本机 CLI。"));}
}

export function initDelivery(deps){
  ({studio,panel,editor,load}=deps);
  const b=document.getElementById("flow-deliver");
  b.hidden=false;
  b.onclick=async()=>{
    if(b.disabled||document.querySelector(".delivery-chooser[open]"))return;
    b.disabled=true;
    try{await chooseDelivery();}finally{b.disabled=false;}
  };
}
