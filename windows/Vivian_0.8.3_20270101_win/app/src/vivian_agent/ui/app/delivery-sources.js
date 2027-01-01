import {el} from "./api.js";
import {icon} from "./desktop-icons.js";

export function privatePath(title,value){
  const detail=el("details","delivery-path");
  detail.append(el("summary","",title),el("small","",value));
  return detail;
}

// 本地筛选只影响可见行。包含隐藏行的全部已选项与数量始终一致。
export function deliverySources(entries,selected,kind,onPreview){
  const documents=kind==="wiki", limit=documents?30:100;
  const root=el("div","delivery-sources"), tools=el("div","delivery-tools");
  const query=el("input","delivery-filter");
  query.type="search";
  query.autocomplete="off";
  query.placeholder=documents?"筛选笔记":"筛选文件或路径";
  query.setAttribute("aria-label",query.placeholder);
  const selectAll=el("button","btn"), count=el("span","delivery-count");
  const submit=el("button","btn primary",documents?"预览 Markdown 与索引":"预览变更清单");
  const list=el("div","delivery-list"), empty=el("p","delivery-no-match");
  const bottom=el("div","delivery-actions");
  count.setAttribute("role","status");
  tools.append(icon("search"),query,selectAll);
  bottom.append(count,submit);
  root.append(tools,list,empty,bottom);
  const chosen=new Set(selected);
  const rows=entries.map(([id,text])=>{
    const item=el("label"), box=el("input");
    box.type="checkbox";box.value=id;box.checked=chosen.has(id);
    item.append(box,el("span","",text));
    list.append(item);
    return {box,item,key:text.toLocaleLowerCase()};
  });
  let visible=rows,pending=false;
  const values=()=>rows.filter(r=>r.box.checked).map(r=>r.box.value);
  function refresh(){
    const n=values().length, hidden=n-visible.filter(r=>r.box.checked).length;
    selectAll.disabled=pending||!visible.length;
    const all=visible.length&&visible.every(r=>r.box.checked);
    selectAll.textContent=all?"取消全选":"全选";
    selectAll.title=all?"取消勾选当前筛选结果":"勾选当前筛选结果";
    count.textContent="已选 "+n+" / "+limit+(n>limit?"，超出 "+(n-limit)+" 项":hidden?"（隐藏 "+hidden+" 项）":"");
    count.toggleAttribute("data-exceeded",n>limit);
    submit.disabled=pending||n===0||n>limit;
    empty.hidden=visible.length>0;
    empty.textContent=rows.length?"没有匹配的结果":documents?"暂无可交付的笔记":"当前目录暂无可整理的文件";
  }
  query.oninput=()=>{
    const key=query.value.trim().toLocaleLowerCase();
    visible=rows.filter(row=>{
      const matched=row.key.includes(key);
      row.item.hidden=!matched;
      return matched;
    });
    refresh();
  };
  selectAll.onclick=()=>{
    const value=visible.some(r=>!r.box.checked);
    for(const row of visible)row.box.checked=value;
    refresh();
  };
  list.onchange=refresh;
  submit.onclick=async()=>{
    if(submit.disabled||pending)return;
    pending=true;refresh();
    const submitted=values();
    const valid=()=>root.isConnected&&JSON.stringify(values())===JSON.stringify(submitted);
    try{await onPreview(submitted,valid);}
    finally{pending=false;refresh();}
  };
  refresh();
  return {root,values};
}
