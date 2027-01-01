import {el} from "./api.js";
import {icon} from "./desktop-icons.js";
import {emit} from "./store.js";
import {inspectSession} from "./session-journal.js";
import {sourceNavigation} from "./source-navigation.js";

const markup=[
  '<div class="code-layout">',
  '<aside aria-label="脚本文件"></aside><section>',
  '<div class="code-toolbar"><div class="code-address">',
  '<button id="code-files" class="btn" title="显示文件列表" aria-label="显示文件列表"></button>',
  '<input class="code-path" autocomplete="off" spellcheck="false" aria-label="文件相对路径" placeholder="相对路径，例如 src/main.py">',
  '</div><div class="code-actions">',
  '<button id="code-find" class="btn" title="在当前文件中查找（Ctrl+F）" aria-label="查找"></button>',
  '<button class="btn" id="script-audit">轨迹</button>',
  '<button class="btn" id="review-selection" disabled>审查选区</button>',
  '<button id="write-file" class="btn primary" title="只保存文本，不执行脚本（Ctrl+S）" disabled>保存</button>',
  '</div></div>',
  '<div id="code-search" role="search" hidden>',
  '<input id="code-query" placeholder="查找当前文件" aria-label="查找当前文件" maxlength="200" autocomplete="off">',
  '<input id="code-line" type="number" min="1" aria-label="跳转到行">',
  '<span id="code-hits" role="status"></span>',
  '<button class="btn" id="code-prev" aria-label="上一处" title="上一处（Shift+F3）"></button>',
  '<button class="btn" id="code-next" aria-label="下一处" title="下一处（F3）"></button>',
  '<button class="btn" id="code-close" aria-label="关闭查找" title="关闭（Esc）"></button></div>',
  '<div class="code-page"><div id="code-gutter" title="单击行号选中整行" aria-hidden="true"><div></div></div>',
  '<span aria-hidden="true" id="code-measure"></span>',
  '<textarea wrap="off" spellcheck="false" autocapitalize="off" aria-label="源码" autocomplete="off"></textarea></div>',
  '</section></div>',
  '<div class="code-bottom"><button id="code-position" title="跳转到行（Ctrl+G）"></button>',
  '<span id="code-encoding"></span></div>'
].join("");

/** 文件列表和保存仅调用现有的节点脚本接口。未明确保存的编辑只留在当前窗口。 */
export async function openSource(node,panel,studio,selection){
  const d=panel("脚本编辑器",markup);
  d.classList.add("script-studio");
  d.setAttribute("aria-label","脚本编辑器");
  const by=s=>d.querySelector(s);
  const file=by(".code-path"),code=by("textarea"),status=by("output"),list=by("aside");
  const save=by("#write-file"),review=by("#review-selection"),toggle=by("#code-files");
  const request=(action,extra={})=>studio({action,node:node.id,...extra});
  toggle.append(icon("folder"));
  by(".studio-top strong").prepend(icon("script"));
  by(".code-bottom").append(status);
  let loading=false,saving=false,checking=false,queued=null,opened="",rev="",baseline="",newline="\n";
  let listVersion=0;
  let edited=false,locked;
  const dirty=()=>file.value!==opened||code.value!==baseline;
  function tell(message,error=false){
    status.textContent=message;
    status.toggleAttribute("data-error",error);
    status.title=message;
  }
  function controls(){
    const changed=dirty(),selected=code.selectionEnd>code.selectionStart;
    const busy=loading||saving||checking;
    if(busy!==locked){
      locked=busy;
      toggle.disabled=busy;
      for(const b of list.children)b.disabled=busy;
    }
    const disabled=busy||!file.value.trim()||(!changed&&Boolean(rev));
    if(disabled!==save.disabled)save.disabled=disabled;
    const label=saving?"保存中":rev&&file.value!==opened?"另存为":"保存";
    if(save.textContent!==label)save.textContent=label;
    if(file.readOnly!==(saving||checking))file.readOnly=saving||checking;
    if(code.readOnly!==checking)code.readOnly=checking;
    const noReview=busy||changed||!rev||!selected;
    if(review.disabled!==noReview)review.disabled=noReview;
    const hint=changed||!rev?"保存当前文件后可审查选区":!selected?"先在源码中选中文字":"预览替换，不会自动执行";
    if(review.title!==hint)review.title=hint;
    const find=by("#code-find");
    if(find.disabled!==loading)find.disabled=loading;
    if(changed!==edited){
      edited=changed;
      d.toggleAttribute("data-modified",changed);
      if(!saving&&!loading)tell(edited?"未保存":"");
    }
  }
  function block(value){
    loading=code.disabled=file.disabled=value;
    controls();
  }
  const nav=sourceNavigation(d,controls);
  file.oninput=controls;
  function showList(open){
    d.classList.toggle("show-files",open);
    toggle.setAttribute("aria-expanded",String(open));
  }
  toggle.onclick=()=>showList(!d.classList.contains("show-files"));
  const pending=()=>saving||checking;
  function mayClose(){
    if(pending()){tell("正在处理，请稍候。");return false;}
    return !dirty()||confirm("放弃尚未保存的修改？");
  }
  d.oncancel=e=>{
    if(d.classList.contains("show-files")){showList(false);e.preventDefault();}
    else if(!mayClose())e.preventDefault();
  };
  by("button").onclick=()=>{if(mayClose())d.close();};
  function mark(){
    for(const b of list.children){
      if(b.dataset.file===opened&&opened)b.setAttribute("aria-current","page");
      else b.removeAttribute("aria-current");
    }
  }
  async function show(name,force=false){
    if(loading || (pending()&&!force))return;
    showList(false);
    if(!force&&dirty()&&!confirm("放弃当前修改并切换文件？"))return;
    block(true);
    const res=name?await request("read",{file:name}):{ok:true};
    if(!d.open)return;
    if(!res.ok){block(false);tell(res.error,true);return;}
    file.value=opened=name;
    const raw=res.content||"";
    newline=raw.includes("\r\n")?"\r\n":"\n";
    code.value=raw;
    rev=res.rev||"";
    baseline=code.value;
    by("#code-encoding").textContent=newline==="\n"?"UTF-8 · LF":"UTF-8 · CRLF";
    nav.reset();
    mark();
    block(false);
    tell("");
    (name?code:file).focus({preventScroll:true});
  }
  async function refresh(){
    const version=++listVersion;
    const res=await request("files");
    if(!d.open||version!==listVersion)return;
    if(!res.ok){tell(res.error,true);return;}
    list.replaceChildren(...["",...res.files].map(name=>{
      const b=el("button","btn");
      b.disabled=Boolean(locked);
      b.append(icon(name?"script":"plus"),el("span","",name||"新建文件"));
      b.title=name||"新建文件";
      b.dataset.file=name;
      b.onclick=()=>show(name);
      return b;
    }));
    mark();
    controls();
    return res.files;
  }
  by("#script-audit").onclick=()=>inspectSession(node.id);
  review.onclick=async()=>{
    const start=code.selectionStart,end=code.selectionEnd;
    if(loading||pending()||dirty()||!rev||start===end)return;
    checking=true;controls();
    try{
      await selection({node:node.id,file:opened,rev,start,end},code.value.slice(start,end),async()=>{
        await show(opened,true);
        if(!status.hasAttribute("data-error"))tell("修改已接受，交付记录已保存");
      });
    }finally{checking=false;controls();}
  };

  async function submit(){
    if(loading||checking||!file.value.trim()||(!saving&&save.disabled))return;
    // 连续 Ctrl+S 只追加最后一次主动保存的快照。返回后继续使用后端新给出的版本。
    queued={name:file.value,text:code.value};
    if(saving)return;
    saving=true;controls();
    try{
      while(queued&&d.open){
        const {name,text}=queued;
        queued=null;
        if(rev&&name===opened&&baseline===text)continue;
        tell("保存中…");
        const content=newline==="\n"?text:text.replaceAll("\n","\r\n");
        const result=await request("save",{file:name,content,rev:name===opened?rev:""});
        if(!result.ok){queued=null;tell(result.error,true);return;}
        opened=name;
        rev=result.rev;
        baseline=text;
        mark();
        emit("reload-files");
        if(!Array.from(list.children).some(b=>b.dataset.file===name))await refresh();
      }
      controls();
      tell(dirty()?"仍有未保存修改":"已保存");
    }finally{saving=false;controls();}
  }
  save.onclick=submit;
  d.addEventListener("keydown",e=>{
    if(e.defaultPrevented||e.isComposing||e.keyCode===229||e.altKey||e.shiftKey)return;
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="s"){
      e.preventDefault();
      if(!e.repeat)submit();
    }
  });
  block(true);
  const names=await refresh();
  block(false);
  if(!names||!d.open)return;
  if(names.length)await show(names.includes(node.title)?node.title:names[0]);
  else{
    await show("");
    if(/\.[a-z0-9]+$/i.test(node.title)){file.value=opened=node.title;code.focus();controls();}
  }
}
