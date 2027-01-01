import {get,patch,toast,fmtTime} from "./api.js";
import {emit} from "./store.js";
import {showDiff} from "./note-diff.js";
import {noteDrafts} from "./note-drafts.js";

// 草稿仍用原有的窗口会话存储。每篇笔记至多一个 PATCH 在途，一键保存只会合并未写入的版本。
export function createEditorSave(ctx){
  const writers=new Map(),conflicts=new Map(),timers=new Map();
  const store=noteDrafts();
  const current=id=>ctx.current?.meta.id===id;
  const editing=id=>current(id) && ctx.activeTab==="task";
  const draft=id=>store.read(id)?.text??null;
  const retained=id=>store.read(id)?.temporary?"草稿仅在当前窗口中":"草稿已保留";

  function forgetDraft(id){
    clearTimeout(timers.get(id));
    timers.delete(id);
    conflicts.delete(id);
    store.forget(id);
  }

  function onEdit(){
    if(!ctx.current || ctx.activeTab!=="task")return;
    const id=ctx.current.meta.id,previous=store.read(id);
    const value=store.write(id,document.getElementById("md-editor").value,previous?previous.base:ctx.diskTabs.task||"");
    ctx.dirty=true;
    clearTimeout(timers.get(id));
    if(conflicts.has(id)){
      setSaveState("存在外部修改 · 按 Ctrl+S 核对","err");
      hideComparison();
      return;
    }
    setSaveState(value.temporary?"未保存 · "+retained(id):"未保存");
    timers.set(id,setTimeout(()=>saveNow(false,id),900));
  }

  function setSaveState(text,kind=""){
    const node=document.getElementById("editor-status");
    node.textContent=text;
    node.className="muted "+kind;
  }

  function hideComparison(){
    document.getElementById("inline-diff").classList.remove("on");
    document.getElementById("diff-body").replaceChildren();
    document.getElementById("diff-resolve").onclick=null;
  }

  function compare(id){
    if(!editing(id) || !conflicts.has(id))return;
    const disk=conflicts.get(id),local=draft(id);
    if(local===null)return;
    setSaveState("磁盘版本已变化 · "+retained(id),"err");
    showDiff(local,disk);
    document.getElementById("diff-resolve").onclick=()=>{
      if(!editing(id) || draft(id)!==local || conflicts.get(id)!==disk)return;
      if(!confirm("用当前草稿替换刚才对照的磁盘正文？若磁盘再次变化，将重新核对。"))return;
      store.write(id,local,disk);
      conflicts.delete(id);
      hideComparison();
      saveNow(true,id);
    };
  }

  async function commit(id,writer){
    do{
      writer.again=false;
      const task=draft(id);
      if(task===null)return true;
      const base_text=store.read(id).base;
      if(base_text===null){
        if(editing(id))setSaveState("缺少原始版本，已保留草稿","err");
        return false;
      }
      if(editing(id))setSaveState("保存中…");
      const data=await patch("/api/notes/"+id,{task,base_text});
      if(!data.ok){
        if(data.conflict){
          const latest=await get("/api/notes/"+id);
          if(latest.ok){
            conflicts.set(id,latest.note.tabs.task || "");
            if(editing(id))compare(id);
            else toast("笔记存在外部修改，已保留草稿。请回到任务页核对。","warn");
            return false;
          }
        }
        const message=data.denied?"服务端拒绝写入":"保存失败，请检查连接";
        if(editing(id))setSaveState(message+" · "+retained(id),"err");
        toast((data.error || message)+"，"+retained(id)+"。","error");
        return false;
      }
      const local=draft(id),done=local===task;
      if(local===null)return true;
      if(done)store.forget(id);
      else store.write(id,local,data.note.tabs.task);
      if(current(id)){
        // 切到对话后才返回的结果也要合并正文，但不能覆盖同时到达的对话记录和标题。
        ctx.current={...ctx.current,tabs:{...ctx.current.tabs,task:data.note.tabs.task}};
        ctx.diskTabs.task=data.note.tabs.task;
        ctx.dirty=!done;
        if(editing(id)){
          if(done)setSaveState("已保存 · "+fmtTime(data.note.meta.updatedAt),"ok");
          else setSaveState("未保存");
        }
      }
      if(done){
        if(writer.notify && editing(id))toast("已保存到笔记");
        emit("reload",{silent:true});
        return true;
      }
    }while(writer.again);
    return false;
  }

  function saveNow(showToast,id=ctx.current?.meta.id){
    if(!id)return Promise.resolve(true);
    clearTimeout(timers.get(id));
    timers.delete(id);
    if(conflicts.has(id)){
      if(showToast)compare(id);
      return Promise.resolve(false);
    }
    const active=writers.get(id);
    if(active){
      active.again=true;
      active.notify ||= showToast;
      return active.done;
    }
    if(draft(id)===null)return Promise.resolve(true);
    const writer={notify:showToast,again:false};
    writers.set(id,writer);
    writer.done=commit(id,writer).finally(()=>writers.delete(id));
    return writer.done;
  }

  return {readDraft:store.read,forgetDraft,onEdit,setSaveState,saveNow,compare,hideComparison,pendingSave:id=>writers.get(id)?.done};
}
