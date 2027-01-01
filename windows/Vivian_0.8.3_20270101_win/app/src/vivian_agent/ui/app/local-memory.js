import {api,el,post,toast} from "./api.js";
import {on,state,noteById} from "./store.js";

const endpoint="/desktop/memory";
const desktop=new URLSearchParams(location.search);
const native=desktop.has("shell") || desktop.has("embed");

function action(label, work, primary=false){
  const button=el("button","btn"+(primary?" primary":""),label);
  button.type="button";
  button.onclick=async()=>{
    button.disabled=true;
    try { await work(); } finally { button.disabled=false; }
  };
  return button;
}

function panel(title){
  const dialog=el("dialog","task-consent local-memory");
  dialog.setAttribute("aria-label",title);
  const head=el("div","row");
  head.append(el("h2","",title),action("关闭",()=>dialog.close()));
  dialog.append(head);
  dialog.onclose=()=>dialog.remove();
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}

// Only the main authenticated window drives the live selection. Coalesce slow requests.
function followSelection(){
  // Only the top document writes focus. A background iframe or a late reply
  // must never override a more recent tab choice, including a null selection.
  let file=false,pending=false,scheduled=false,enabled=true;
  let sent={tab:null,note:null},desired=sent;
  const unchanged=()=>desired.tab===sent.tab&&desired.note===sent.note;
  function sync(){
    if(!enabled)return;
    const child=state.view==="flow"&&state.diagramSelection?.();
    const note=noteById(state.selectedNoteId);
    desired=child||{tab:null,note:!file&&state.view==="notes"&&note?.kind==="chat"?note.id:null};
    if(pending||scheduled||unchanged())return;
    scheduled=true;
    queueMicrotask(flush);
  }
  async function flush(){
    scheduled=false;
    pending=true;
    try{
      while(!unchanged()){
        const next=desired;
        const headers={"content-type":"application/json"};
        if(next.tab)headers["X-Vivian-Diagram"]=next.tab;
        const reply=await api("/desktop/inspector/focus",{
          method:"POST",headers,body:JSON.stringify({note:next.note})
        });
        if(!reply?.ok){
          if(next.tab!==desired.tab||next.note!==desired.note)continue;
          break;
        }
        if(reply.enabled===false){enabled=false;break}
        sent=next;
      }
    }finally{pending=false}
  }
  on("active-diagram",sync);
  on("inspector-selection",sync);
  on("note-selected",()=>{file=false;sync()});
  on("open-file",()=>{file=true;sync()});
  on("preview-closed",()=>{file=false;sync()});
  on("view-changed",sync);
  on("workbench",sync);
  sync();
}

export function initMemory(){
  if (!native) return;
  if(desktop.get("shell")==="1"&&!desktop.has("diagram"))followSelection();
  const button=action("查记忆",()=>{
    const dialog=panel("本地记忆");
    const form=el("form","row"), query=el("input"), search=el("button","btn primary","检索");
    query.placeholder="输入问题，搜索当前项目";
    query.maxLength=4000;
    query.required=true;
    query.setAttribute("aria-label","检索历史问答");
    form.append(query,search);
    const label=el("div","muted","只查本机已保存的问答。新回复完成后可查。");
    const list=el("div","");
    dialog.append(form,label,list);
    query.focus();
    form.onsubmit=async event=>{
      event.preventDefault();
      if(!query.value.trim() || search.disabled) return;
      search.disabled=true;
      list.replaceChildren();
      label.textContent="正在检索…";
      const data=await post(endpoint,{action:"search",query:query.value.trim()});
      search.disabled=false;
      if (!data.ok){label.textContent="检索暂不可用，请检查项目和本地模型。";return;}
      label.textContent=(data.trace.engine==="local-bge"?"本机 BGE · 512 维 · 个人映射 128 维":"本地关键词检索")
        +" · "+data.hits.length+" 条结果";
      if(!data.hits.length) list.append(el("p","","没有匹配的记忆。如果回复还在生成，请等它完成后再检索。"));
      for(const hit of data.hits){
        const card=el("article","");
        const info=[hit.id.slice(0,8)];
        if(hit.evidence?.span) info.push("原文位置 "+hit.evidence.span.join("–"));
        if(Number.isFinite(hit.score))info.push("综合分 "+hit.score.toFixed(4));
        if(hit.routes?.fragment!=null)info.push("片段相似度 "+hit.routes.fragment.toFixed(4));
        card.append(el("div","",hit.summary),el("small","muted",info.join(" · ")));
        list.append(card);
      }
    };
  });
  button.id="search-memory";
  document.getElementById("chat-hint-row").append(button);
}

export function attachSources(actions,note,anchor){
  if(!native || !anchor) return;
  const data={note,anchor};
  actions.append(action("记忆来源",async()=>{
    const view=panel("本轮记忆来源");
    const body=el("div","");
    view.append(body);
    async function refresh(){
      const result=await post(endpoint,{...data,action:"sources"});
      body.replaceChildren();
      if(!result.ok){body.append(el("p","","本轮没有可查看的记忆记录。"));return;}
      const index=result.index;
      body.append(el("p","muted",index?"本轮已保存整体向量和 "+index.fragments+" 个片段向量。":"本轮暂时没有本地向量。"));
      if (!result.items.length)body.append(el("p","","本轮没有可显示的历史来源。"));
      const choices=el("form","");
      result.items.forEach((item,i)=>{
        const card=el("article","");
        if(item.submitted){
          card.append(el("strong","","本轮提交给模型的摘录"),el("div","",item.submitted));
          const more=el("details","");
          more.append(el("summary","muted","查看来源摘要"),el("div","",item.summary));
          card.append(more);
        }else{
          card.append(el("small","muted","来源摘要 · 未保留本轮提交摘录"),el("div","",item.summary));
        }
        if(result.items.length>1){
          for(const [name,text] of [["positive","更相关"],["negative","较少相关"]]){
            const label=el("label",""), radio=el("input");
            radio.type="radio";radio.name=name;radio.value=item.id;
            label.append(radio,document.createTextNode(text));
            card.append(label);
          }
        }
        choices.append(card);
      });
      body.append(choices);
      async function change(fields){
        const response=await post(endpoint,{...data,...fields,confirm:true});
        if(response.ok) await refresh();
        else toast("操作未生效，请重新核对来源。","error");
      }
      if(result.items.length>1)body.append(action("确认比较",async()=>{
        const pair=Object.fromEntries(new FormData(choices));
        if(!pair.positive || !pair.negative || pair.positive===pair.negative)
          return toast("请为两条不同的来源各选一项。","warn");
        await change({...pair,action:"compare"});
      },true));
      if(result.event)body.append(action("撤销上次比较",()=>change({action:"retract", event:result.event})));
    }
    await refresh();
  }));
}
