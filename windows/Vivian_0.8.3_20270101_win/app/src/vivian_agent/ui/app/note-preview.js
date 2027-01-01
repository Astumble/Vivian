import {messageText} from "./session-text.js";
import {icon,$} from "./desktop-icons.js";

// 预览只读当前输入框中的字符串。退出后原输入框、选区和撤销栈继续使用。
export function notePreview(finder){
  const toggle=$("toggle-preview"),editor=$("md-editor"),output=$("md-preview"),count=$("md-count");
  let active=false,node=null,source=null,scroll=0,timer=0;
  function describe(){
    clearTimeout(timer);
    if(!active){count.textContent="";return;}
    let chars=0,lines=1;
    for(const ch of editor.value){
      if(ch==="\n")lines++;
      if(ch.trim())chars++;
    }
    count.textContent=(output.hidden?"Markdown":"只读预览")+" · "+lines+" 行 · "+chars+" 字符";
  }
  function render(){
    if(source===editor.value)return;
    source=editor.value;
    const content=messageText({role:"agent",text:source});
    if(!source.trim())content.textContent="还没有正文。";
    output.replaceChildren(content);
    finder.refresh(output);
  }
  function setPreview(show,focus=false){
    finder.close();
    toggle.setAttribute("aria-pressed",String(show));
    toggle.title=(show?"回到编辑":"预览 Markdown")+" · Ctrl+Shift+M";
    toggle.replaceChildren(icon(show?"style":"book"));
    if(show)scroll=editor.scrollTop;
    editor.hidden=show;
    output.hidden=!show;
    if(show){
      render();
      output.scrollTop=0;
      if(focus)output.focus({preventScroll:true});
    }else{
      source=null;
      output.replaceChildren();
      if(focus){
        editor.focus({preventScroll:true});
        editor.scrollTop=scroll;
      }
    }
    describe();
  }
  function select(next){
    active=!!next;
    toggle.hidden=!active;
    if(next!==node){
      node=next;
      setPreview(false);
    }else{
      if(!output.hidden)render();
      else finder.refresh(editor);
      describe();
    }
  }
  toggle.onclick=()=>setPreview(output.hidden,true);
  editor.addEventListener("input",()=>{
    clearTimeout(timer);
    timer=setTimeout(describe,160);
  });
  $("editor-main").addEventListener("keydown",e=>{
    if(!active || e.defaultPrevented || e.isComposing || e.keyCode===229)return;
    const toggleKey=e.ctrlKey && e.shiftKey && !e.altKey && e.key.toLowerCase()==="m";
    const exit=e.key==="Escape" && $("document-find").hidden && !output.hidden && (output.contains(e.target) || e.target===toggle);
    if(toggleKey || exit){
      e.preventDefault();
      e.stopPropagation();
      setPreview(output.hidden,true);
    }
  });
  return {select};
}
