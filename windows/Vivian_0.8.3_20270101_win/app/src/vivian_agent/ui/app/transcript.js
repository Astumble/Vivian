// 只给当前笔记保留一套消息 DOM。轨迹刷新、页签切换及流式输出不能替换未变化的正文。
import {el} from "./api.js";
import {copyButton,messageText} from "./session-text.js";
import {portrait} from "./portrait.js";
import {attachSources} from "./local-memory.js";
import {appendPluginOffer} from "./plugins.js";
import {drawTask,configureDeepSeek} from "./runtime-chat.js";

function makeReply(note,message,journal){
  const row=el("div","chat-msg "+message.role);
  if(message.run)journal?.summary(row,message.run);
  row.append(messageText(message));
  if(message.role!=="agent")return row;
  if(message.failure)row.classList.add("failed-reply");
  journal?.files(row,message.run);
  appendPluginOffer(row,message.text);
  const actions=el("div","reply-actions");
  actions.append(copyButton(message.text,"复制回复"),el("span","",message.meta || "Vivian"));
  if (message.failure?.startsWith("DEEPSEEK_KEY_") || message.failure==="DEEPSEEK_AUTH") {
    const setup=el("button","configure-deepseek","设置 DeepSeek 密钥");
    setup.type="button";
    setup.onclick=configureDeepSeek;
    actions.append(setup);
  }
  attachSources(actions,note,message.run);
  row.append(actions);
  return row;
}

function greeting(){
  const welcome=el("div","chat-welcome");
  welcome.append(portrait("chat"),el("b",null,"今天想聊点什么？"));
  return welcome;
}

function matches(old,message,events){
  if(!old || old.events!==events)return false;
  const prior=old.message;
  return prior===message || (prior.role===message.role && prior.text===message.text &&
    prior.meta===message.meta && prior.run===message.run && prior.failure===message.failure);
}

function restoreExpanded(old,row){
  const opened=new Set([...old.querySelectorAll("details[open]")].map(box=>box.dataset.event));
  if(!opened.size)return;
  for(const box of row.querySelectorAll("details"))if(opened.has(box.dataset.event))box.open=true;
}

export function transcript(conversation){
  const host=document.getElementById("chat-messages");
  const {layout}=conversation;
  const panel=document.getElementById("chat-panel");
  const footer=document.getElementById("task-summary");
  let current=null,records=[],live=null,welcome,liveEvents=null,waiting=false;
  function reset(){
    layout.reset();
    host.replaceChildren();
    footer.replaceChildren();
    footer.hidden=true;
    records=[];
    live=liveEvents=null;
    waiting=false;
    welcome=current=null;
    panel.classList.remove("is-greeting");
    delete host.dataset.node;
  }
  // The live task already has a stable host. A text or approval update cannot change history.
  function updateTask(note,journal){
    if(!live || current!==note)return false;
    const follow=host.scrollHeight-host.scrollTop-host.clientHeight<70;
    drawLive(note,journal);
    if(follow)host.scrollTop=host.scrollHeight;
    return true;
  }
  function drawLive(note,journal){
    const task=drawTask(live,note);
    const events=task?.run ? journal?.runs.get(task.run) : undefined;
    if(liveEvents!==events || waiting!==!!task?.waiting){
      waiting=!!task?.waiting;
      liveEvents=events;
      journal?.footer(footer,events,waiting);
    }
  }
  function draw(note,messages,deliveries,journal,busy){
    const changed=note!==current;
    const empty=!messages.length && !deliveries.length && !busy;
    if(changed || (empty && !welcome)){
      // 切换时编辑器可能已清空旧会话。只有旧内容仍在时才需要重置。
      if(current!==null)reset();
      current=note;
      host.dataset.node=note;
    }
    if(empty){
      if(!welcome){
        welcome=greeting();
        panel.classList.add("is-greeting");
        host.append(welcome);
        conversation.update([]);
      }
      return;
    }
    const initial=changed || !!welcome;
    const top=initial?0:host.scrollTop;
    const follow=initial || host.scrollHeight-top-host.clientHeight<70;
    const additions=!changed && messages.length>records.length;
    if(!busy && !footer.hidden){footer.hidden=true;footer.replaceChildren();}
    if(welcome){welcome.remove();welcome=null;panel.classList.remove("is-greeting");}
    const pending=document.createDocumentFragment();
    const rows=deliveries.length?[...messages,...deliveries]:messages;
    let historyChanged=changed || rows.length!==records.length || !!busy!==!!live;
    for(let i=0;i<rows.length;i++){
      const message=rows[i],old=records[i];
      const events=message.run?journal?.runs.get(message.run):undefined;
      if(matches(old,message,events))continue;
      historyChanged=true;
      const row=makeReply(note,message,journal);
      if(old){
        restoreExpanded(old.row,row);
        old.row.replaceWith(row);
      }else pending.append(row);
      records[i]={message,row,events};
    }
    while(records.length>rows.length)records.pop().row.remove();
    if(pending.firstChild)host.insertBefore(pending,live);
    if(busy){
      if(!live){
        live=el("div","runtime-layer");
        host.append(live);
      }
      drawLive(note,journal);
    }else if(live){
      live.remove();
      live=liveEvents=null;
    }
    if(historyChanged)layout.sync();
    // 回车时先插入气泡。原本在页尾的用户在下一次绘制前跟随，不在事件中再量一次高度。
    const followOnFrame=follow && busy && additions && !!messages.at(-1)?.unsaved;
    if(follow && !followOnFrame)host.scrollTop=host.scrollHeight;
    else if(!follow && Math.abs(host.scrollTop-top)>1)host.scrollTop=top;
    if(historyChanged)conversation.update(messages,additions && !follow,followOnFrame);
  }
  return {reset,draw,updateTask};
}
