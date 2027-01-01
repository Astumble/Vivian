// 只在当前视图保留纯文本。即便两次请求指向同一文件，旧结果也不能覆盖新结果。
import {get} from "./api.js";
import {on,emit,state} from "./store.js";
import {$,icon} from "./desktop-icons.js";
import {renderCode} from "./code-colors.js";

export let previewPath="";
let generation=0,finder;

export function initFilePreview(search){
  finder=search;
  const back=$("back-chat"),wrap=$("file-preview-wrap");
  back.prepend(icon("back"));
  back.onclick=()=>{
    hideFilePreview();
    $("editor-main").style.display="flex";
    emit("preview-closed");
    document.querySelector("#editor-tabs .tab.on")?.focus({preventScroll:true});
  };
  wrap.onclick=()=>{
    const active=wrap.getAttribute("aria-pressed")==="true";
    wrap.setAttribute("aria-pressed",String(!active));
    $("file-preview-body").classList.toggle("nowrap",active);
    finder.reposition();
  };
  $("file-preview-new-note").onclick=()=>{
    if(!previewPath)return;
    const title=previewPath.split("/").pop().replace(/\.[^./]+$/,"")||"未命名笔记";
    emit("new-note",{title,file:true,fromFile:true});
  };
  $("file-preview-retry").onclick=()=>showFilePreview(previewPath);
  on("reload",()=>{if(previewPath)showFilePreview(previewPath);});
  on("open-file",showFilePreview);
  on("tree-deleted",path=>{
    if(previewPath && (previewPath===path || previewPath.startsWith(path+"/")))back.click();
  });
}

export function hideFilePreview(){
  if(!previewPath)return;
  finder.close();
  ++generation;
  previewPath="";
  $("file-preview").style.display="none";
  $("file-preview-body").textContent="";
  $("file-preview-path").textContent=$("file-preview-path").title="";
}

export async function showFilePreview(path){
  if(!path)return;
  const ticket=++generation,again=previewPath===path;
  if(!again)finder.close();
  $("file-find").disabled=true;
  const heading=$("file-preview-path"),body=$("file-preview-body");
  const meta=$("file-preview-meta"),retry=$("file-preview-retry");
  previewPath=path;
  $("editor-empty").style.display=$("editor-main").style.display="none";
  $("file-preview").style.display="flex";
  $("back-chat").hidden=!state.selectedNoteId;
  heading.textContent=heading.title=path;
  body.setAttribute("aria-busy","true");
  if(!again || retry.hidden===false){
    retry.hidden=true;
    meta.textContent="读取中…";
    body.textContent="";
    body.scrollTo(0,0);
  }
  const data=await get("/api/files/content?path="+encodeURIComponent(path));
  if(generation!==ticket)return;
  body.setAttribute("aria-busy","false");
  retry.hidden=!!data.ok;
  if(!data.ok){
    finder.close();
    meta.textContent="无法预览";
    body.textContent=data.error||"读取失败，请稍后重试。";
    return;
  }
  const bytes=data.bytes||0,text=data.text||"";
  $("file-find").disabled=!text;
  const size=bytes>=1024?(bytes/1024).toFixed(1)+" KB":bytes+" B";
  const count=text?1+(text.match(/\n/g)?.length||0):0;
  meta.textContent="只读 · "+size+" · "+count+" 行"+(data.truncated?" · 仅显示前 512 KB":"");
  const value=text||"（空文件）";
  if(body.textContent!==value){
    const {scrollLeft,scrollTop}=body;
    renderCode(body,path.match(/\.([a-z0-9]+)$/i)?.[1]||"",value);
    if(again)body.scrollTo(scrollLeft,scrollTop);
    if(!text)finder.close();
    else finder.refresh(body);
  }
}
