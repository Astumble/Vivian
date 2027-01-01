// 输入法候选确认不能触发发送。部分 WebEngine 版本只提供 beforeinput。
export function bindComposer(input, send) {
  let composing = false, shift = false, width = 0, frame = 0;
  const autoSize=CSS.supports("field-sizing","content");
  const fit = () => {
    frame=0;
    if (!input.clientWidth) return;
    const scroll=input.scrollTop;
    input.style.height = "auto";
    input.style.height = (input.scrollHeight + input.offsetHeight - input.clientHeight) + "px";
    input.style.overflowY = input.scrollHeight > input.clientHeight ? "auto" : "hidden";
    if(scroll && input.selectionEnd<input.value.length)input.scrollTop=scroll;
  };
  function resize(){if(!frame)frame=requestAnimationFrame(fit);}
  input.rows = 1;
  // 原生按内容定高不会为了测量瞬间折叠输入区，因而不会把对话滚离底部。
  if(autoSize){
    input.style.fieldSizing="content";
    input.style.overflowY="auto";
  }else{
    input.addEventListener("input",resize);
    input.addEventListener("focus",resize);
    new ResizeObserver(()=>{
      if(width!==input.offsetWidth){width=input.offsetWidth;resize();}
    }).observe(input);
    window.addEventListener("resize",resize);
    fit();
  }
  input.addEventListener("compositionstart", () => { composing = true; });
  input.addEventListener("compositionend", () => { composing = false; });
  input.addEventListener("blur", () => { composing = shift = false; });
  input.addEventListener("keydown", e => {
    shift = e.shiftKey;
    if (shift || composing || e.isComposing || e.keyCode === 229) return;
    if (e.key !== "Enter" && e.code !== "NumpadEnter" && e.keyCode !== 13) return;
    if (document.documentElement.dataset.send==="ctrl" && !e.ctrlKey && !e.metaKey) return;
    e.preventDefault();
    if (!e.repeat) send();
  });
  input.addEventListener("keyup", () => { shift = false; });
  input.addEventListener("beforeinput", e => {
    if (shift || composing || e.isComposing || !e.cancelable || document.documentElement.dataset.send==="ctrl") return;
    if (["insertLineBreak","insertParagraph"].includes(e.inputType)) {
      e.preventDefault();
      send();
    }
  });
}

export function setDraft(input, value) {
  input.value = value;
  input.dispatchEvent(new Event("input"));
}

// 文本仅驻留在此窗口。切换时一起保存选区，避免把甲会话的输入带进乙会话。
export function draftBuffer(input) {
  const drafts=new Map();
  let node=null;
  function select(next){
    if(next===node)return;
    if(node && input.value){
      drafts.set(node,{text:input.value,start:input.selectionStart,end:input.selectionEnd,top:input.scrollTop});
    }
    node=next;
    const draft=drafts.get(next);
    drafts.delete(next);
    setDraft(input,draft?.text || "");
    if(draft){
      input.setSelectionRange(draft.start,draft.end);
      input.scrollTop=draft.top;
    }
  }
  function recover(id,text){
    if(node===id){
      if(!input.value)setDraft(input,text);
    }else if(!drafts.has(id)){
      drafts.set(id,{text,start:text.length,end:text.length,top:0});
    }
  }
  function forget(id){
    drafts.delete(id);
    if(node===id){setDraft(input,"");node=null;}
  }
  return {select,recover,forget};
}
