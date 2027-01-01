import {el} from "./api.js";

// 只标出首处至末处不一致的整段，保留两份全文。长笔记无需构建行数平方大小的差分矩阵。
function changedBlock(a,b){
  const limit=Math.min(a.length,b.length);
  let start=0,end=0;
  while(start<limit && a[start]===b[start])start++;
  while(end<limit-start && a[a.length-1-end]===b[b.length-1-end])end++;
  if(start && /[\uD800-\uDBFF]/.test(a[start-1]))start--;
  if(end && /[\uDC00-\uDFFF]/.test(a[a.length-end]))end--;
  return {start,end};
}

function column(kind,label,text,{start,end}){
  const section=el("section","diff-"+kind);
  const source=el("pre"),until=text.length-end;
  const mark=el("mark","",text.slice(start,until));
  source.tabIndex=0;
  source.setAttribute("aria-label",label);
  source.append(text.slice(0,start),mark,text.slice(until));
  section.append(el("strong","",label),source);
  requestAnimationFrame(()=>{
    if(source.isConnected)source.scrollTop=Math.max(0,mark.offsetTop-25);
  });
  return section;
}

export function showDiff(local,disk){
  const panel=document.getElementById("inline-diff");
  const block=changedBlock(local,disk);
  document.getElementById("diff-body").replaceChildren(
    column("local","当前草稿",local,block),column("disk","磁盘版本",disk,block)
  );
  panel.classList.add("on");
}

