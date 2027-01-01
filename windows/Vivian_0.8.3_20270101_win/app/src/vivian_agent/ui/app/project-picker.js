import {el,toast} from "./api.js";
import {icon} from "./desktop-icons.js";
import {emit,state} from "./store.js";

const templates=[
  ["","空白流程图","从一个节点开始","flow"],
  ["wiki","知识管理","整理笔记与来源索引","book"],
  ["code","软件开发","审查补丁和检查报告","script"],
  ["files","文件整理","预览清单，保留回滚记录","folder"],
  ["analysis","数据分析","并行汇总与校验 CSV","nodes"]
];
const options=[
  '<label for="diagram">项目名称</label>',
  '<input id="diagram" required maxlength="80" autocomplete="off" placeholder="例如，资料整理">',
  '<div class="template-heading">工作流模板</div>',
  '<div id="template-cards" role="group" aria-label="工作流模板"></div>',
  '<select id="template" aria-label="工作流模板"></select>',
  '<div id="try-template" hidden>',
  '<label><input type="checkbox" id="sample">添加本地示例，便于试用</label>',
  '<div id="analysis-options" hidden>',
  '<label><input type="checkbox" id="analysis-review">通过校验后交蜂巢复核（需另接成员）</label>',
  '<label><input type="checkbox" id="analysis-grant">为新图的两个脚本节点分别开启危险权限区</label>',
  '<small>每步仍需批准。本机 Python 可以访问文件和网络。仅运行可信代码。</small></div></div>',
  '<details class="project-destination"><summary>保存位置<span>默认项目目录</span></summary>',
  '<div class="project-path"><input id="project-address" aria-label="项目保存位置" autocomplete="off" placeholder="选择父目录，留空使用默认位置"></div>',
  '<small id="diagram-path"></small></details>'
].join("");
const catalog=[
  '<div class="catalog-heading"><input type="search" id="project-filter" aria-label="筛选项目" autocomplete="off" placeholder="查找项目">',
  '<button type="button" class="btn" id="previous">查找旧版流程图</button></div>',
  '<div id="catalog" aria-label="项目列表"></div>',
  '<p class="muted" id="catalog-empty" hidden>未找到匹配的项目</p>',
  '<label for="diagram">打开其他项目</label>',
  '<div class="project-path"><input id="diagram" required autocomplete="off" placeholder="流程图目录或 Vivian.flow.json 路径"></div>'
].join("");
let opening=false;

export async function pickProject(create,{panel,load,studio}){
  if(opening||document.querySelector(".project-picker[open]"))return;
  opening=true;
  let config;
  try{config=await load();}finally{opening=false;}
  if(!config||document.querySelector("dialog[open]"))return;
  const parent=state.workspaceFolder||"";
  const title=create?"新建项目":"打开项目";
  const d=panel(title,'<form><div class="project-fields">'+(create?options:catalog)+
    '</div><footer><button class="btn primary" disabled>'+(create?"在当前窗口创建":"打开")+'</button></footer></form>');
  d.classList.add("project-picker");
  d.setAttribute("aria-label",title);
  const by=s=>d.querySelector(s),field=id=>by("#"+id);
  const input=field("diagram"),address=create?field("project-address"):input;
  const primary=by("footer .primary"),out=by("output");
  by("footer").prepend(out);
  const select=el("button","btn","选择文件夹…");
  select.type="button";
  select.onclick=()=>{
    const path=window.prompt("Vivian.selectProjectFolder","");
    if(path){
      address.value=path;
      address.dispatchEvent(new Event("input",{bubbles:true}));
    }
  };
  by(".project-path").append(select);
  const validate=()=>{
    primary.disabled=!input.value.trim();
    out.textContent="";
  };
  input.oninput=validate;

  if(create){
    const template=field("template"),cards=field("template-cards");
    for(const [value,name,hint,key] of templates){
      template.add(new Option(name+" · "+hint,value));
      const button=el("button","template-choice");
      button.type="button";
      button.dataset.template=value;
      const words=el("span");
      words.append(el("strong","",name),el("small","",hint));
      button.append(icon(key),words);
      button.onclick=()=>{
        if(template.value===value)return;
        template.value=value;
        template.dispatchEvent(new Event("change"));
      };
      cards.append(button);
    }
    template.onchange=()=>{
      for(const button of cards.children)
        button.setAttribute("aria-pressed",String(button.dataset.template===template.value));
      const analysis=template.value==="analysis";
      field("try-template").hidden=!template.value;
      field("analysis-options").hidden=!analysis;
      field("sample").checked=analysis;
      // 每次切换模板都撤销未提交的权限选项。
      field("analysis-grant").checked=field("analysis-review").checked=false;
      validate();
    };
    template.onchange();
    const directory=by(".project-destination");
    const destination=parent||"工作区根目录";
    by(".project-destination span").textContent=destination;
    directory.ontoggle=()=>{
      field("diagram-path").textContent=directory.open?"新图会在当前窗口并排打开，默认保存到 "+destination:"";
    };
    address.oninput=()=>{
      by(".project-destination span").textContent=address.value.trim()?"已选其他目录":destination;
      validate();
    };
  }else{
    const filter=field("project-filter"),host=field("catalog");
    const seen=new Set();
    const rows=[];
    filter.oninput=()=>{
      const q=filter.value.trim().toLocaleLowerCase();
      for(const {item,row} of rows)row.hidden=!item.title.toLocaleLowerCase().includes(q);
      field("catalog-empty").hidden=rows.some(r=>!r.row.hidden);
    };
    function addEntries(entries){
      for(const item of entries){
        if(seen.has(item.path))continue;
        seen.add(item.path);
        const here=item.path===config.path, row=el("div","project-entry");
        const b=el("button","btn");
        b.type="button";
        const meta=here?"当前项目":item.version?"旧版 "+item.version:Number.isInteger(item.count)?item.count+" 个节点":"";
        b.append(icon("flow"),el("strong","",item.title),el("span","",meta));
        if(here)b.setAttribute("aria-current","page");
        b.onclick=()=>{
          if(item.version&&!confirm("将直接打开旧版原图，编辑会写回原目录。继续打开？"))return;
          submit(item.path,!!item.default);
        };
        const path=el("details"),toggle=el("summary","","位置");
        toggle.setAttribute("aria-label","查看「"+item.title+"」所在位置");
        path.append(toggle,el("small"));
        path.ontoggle=()=>{path.lastChild.textContent=path.open?item.path:"";};
        row.append(b,path);
        rows.push({item,row});
        host.append(row);
      }
      filter.oninput();
    }
    if(!config.rootHidden)addEntries([{path:config.path,title:config.title}]);
    addEntries(config.entries);
    field("previous").onclick=async event=>{
      const button=event.currentTarget;
      button.disabled=true;
      const result=await studio({action:"previous"});
      if(!d.open)return;
      if(!result.ok){button.disabled=false;out.textContent=result.error;return;}
      filter.value="";
      addEntries(result.entries);
      button.textContent="旧版流程图 · "+result.entries.length;
    };
    filter.onkeydown=event=>{
      if(event.key==="ArrowDown"&&!event.isComposing){
        event.preventDefault();
        host.querySelector(".project-entry:not([hidden]) button")?.focus();
      }
    };
  }
  (create?input:field("project-filter")).focus();
  by("form").onsubmit=event=>{
    event.preventDefault();
    if(!primary.disabled)submit(input.value.trim(),false);
  };
  async function submit(path,previous_default){
    if(!path||d.dataset.pending)return;
    const analysis=create&&field("template").value==="analysis";
    const data=create?{
      action:"create",parent,address:address.value.trim(),title:input.value.trim(),template:field("template").value,
      sample:!!field("template").value&&field("sample").checked,
      grant:analysis&&field("analysis-grant").checked,review:analysis&&field("analysis-review").checked
    }:{action:"open",path,previous_default};
    d.dataset.pending="true";
    d.oncancel=e=>e.preventDefault();
    const controls=[...d.querySelectorAll("input:enabled,select:enabled,button:enabled")];
    for(const control of controls)control.disabled=true;
    out.textContent="正在打开画布…";
    let result;
    try{result=await studio(data);}
    finally{
      delete d.dataset.pending;
      d.oncancel=null;
      for(const control of controls)control.disabled=false;
    }
    if(!result.ok){out.textContent=result.error;return;}
    d.close();
    emit("show-diagram",result);
    if(create&&!data.address)emit("tree-created",{kind:"project",folder:parent,path:result.path});
    if(!result.current)await load();
  }
}
