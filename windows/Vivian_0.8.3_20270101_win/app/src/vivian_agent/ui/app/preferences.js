import {el,post} from "./api.js";
import {state} from "./store.js";
import {load,apply,studio} from "./studio.js";
import {$,button,icon} from "./desktop-icons.js";
import {colorChoices,shortcutList,aboutVivian} from "./preference-display.js";
import {configureDeepSeek} from "./runtime-chat.js";
import {runningNotes} from "./notes.js";
import {account,avatar,refreshAccount,authenticate,thumbnail} from "./account.js";

const pages=[
  ["account","个人资料","user","账户 头像 昵称 用户名 邮箱 登录"],
  ["general","常规","settings","项目 保存位置 工作目录 文件夹 模型 API"],
  ["appearance","外观","style","主题 配色 缩放 动效 密度 个性化"],
  ["navigation","工作区","folder","文件 展开 文件夹 类型 侧栏"],
  ["keyboard","键盘快捷键","keyboard","发送 换行 聊天 快捷键"],
  ["privacy","数据与隐私","shield","本地 日志 存储 轨迹 审批"],
  ["status","系统状态","flow","故障排除 客户端"],
  ["tasks","任务管理器","clock","运行 进度 对话"],
  ["guide","用户指南","help","帮助 文档"],
  ["news","新功能","style","更新"],
  ["about","关于 Vivian","user","版本"]
];

export async function settings(section,commands,onSave){
  if($("preferences"))return;
  const data=await load();
  if(!data || $("preferences"))return;
  const initial=account(), user={...initial}, options={...data.preferences};
  let key=data.key,theme=data.theme,library=data.library,dirty=false,busy=false,revision=0;
  const d=el("dialog","pref-shell");
  d.id="preferences";
  d.setAttribute("aria-label","设置");
  const nav=el("aside"), main=el("main"), content=el("div","pref-content"), foot=el("footer");
  const message=el("output");
  message.setAttribute("role","status");
  const save=button("check","保存更改",submit,"btn primary");
  save.disabled=true;
  const back=button("back","返回应用",close),cancel=button(null,"取消",close,"btn");
  const stay=button(null,"继续编辑",()=>confirmDiscard(false),"btn pref-stay");
  const discard=button(null,"放弃更改",()=>d.close(),"btn danger pref-discard");
  stay.hidden=discard.hidden=true;
  function confirmDiscard(asking){
    cancel.hidden=save.hidden=content.inert=nav.inert=asking;
    stay.hidden=discard.hidden=!asking;
    message.textContent=asking?"要放弃未保存的更改吗？":dirty?"有未保存的更改":"";
    (asking?stay:cancel).focus();
  }
  function close(){
    if(busy)return;
    if(!discard.hidden)return confirmDiscard(false);
    if(dirty)return confirmDiscard(true);
    d.close();
  }
  const search=el("input");
  search.type="search";
  search.placeholder="搜索设置";
  search.setAttribute("aria-label","搜索设置");
  const field=el("div","prefs-search");
  field.append(icon("search"),search);
  const categories=el("div","pref-sections");
  categories.setAttribute("aria-label","设置分类");
  categories.setAttribute("role","navigation");
  nav.append(back,field,categories);
  const links=[];
  for(const [id,title,glyph,tags] of pages){
    const item=button(glyph,title,()=>show(id));
    item.dataset.category=id;
    item.dataset.match=(title+tags).toLowerCase();
    links.push(item);
    categories.append(item);
  }
  const none=el("small","muted","没有匹配的设置");
  none.hidden=true;
  categories.append(none);
  search.oninput=()=>{
    const q=search.value.toLowerCase().trim();
    for(const item of links)item.hidden=!item.dataset.match.includes(q);
    const first=links.find(b=>!b.hidden);
    none.hidden=!!first;
    if(first && q && !first.classList.contains("chosen"))show(first.dataset.category);
  };
  search.onkeydown=e=>{
    if(e.isComposing||e.keyCode===229)return;
    if(e.key==="Enter"||e.key==="ArrowDown"){
      e.preventDefault();links.find(b=>!b.hidden)?.focus();
    }
    if(e.key==="Escape"&&search.value){
      e.preventDefault();e.stopPropagation();search.value="";search.oninput();
    }
  };
  categories.onkeydown=e=>{
    if(!["Home","End","ArrowUp","ArrowDown","ArrowLeft","ArrowRight"].includes(e.key))return;
    const visible=links.filter(b=>!b.hidden);
    const current=visible.indexOf(e.target);
    if(current<0)return;
    e.preventDefault();
    const delta=["ArrowUp","ArrowLeft"].includes(e.key)?-1:1;
    const index=e.key==="Home"?0:e.key==="End"?visible.length-1:(current+delta+visible.length)%visible.length;
    visible[index].focus();
  };
  d.onkeydown=e=>{
    if(e.isComposing||e.keyCode===229||e.altKey||e.shiftKey||!(e.ctrlKey||e.metaKey))return;
    if(e.key.toLowerCase()==="s"){
      e.preventDefault();e.stopPropagation();
      if(!save.hidden&&!save.disabled&&!e.repeat)submit();
    }
  };
  foot.append(message,cancel,save,stay,discard);
  main.append(content,foot);
  d.append(nav,main);
  d.oncancel=e=>{e.preventDefault();close();};
  d.onclose=()=>{preview(data.theme,data.preferences);d.remove();};
  document.body.append(d);
  d.showModal();
  show(section||"general");

  function preview(color,opts){
    Object.assign(document.documentElement.dataset,{theme:color,density:opts.density,
      motion:String(opts.motion),labels:String(opts.labels)});
  }
  const changedOptions=()=>key!==data.key || theme!==data.theme || library.trim()!==data.library ||
    Object.keys(options).some(k=>options[k]!==data.preferences[k]);
  const changedUser=()=>Object.keys(user).some(k=>user[k]!==initial[k]);
  function change(){
    dirty=changedOptions()||changedUser();
    save.disabled=busy||!dirty;
    message.textContent=dirty?"有未保存的更改":"";
    preview(theme,options);
  }
  function row(title,hint,control){
    const box=el("div","pref-row"),desc=el("div");
    desc.append(el("strong",null,title));
    if(hint)desc.append(el("small",null,hint));
    box.append(desc);
    if(control){
      control.setAttribute("aria-label",title);
      box.append(control);
    }
    content.append(box);
    return box;
  }
  function choices(title,description,items,current,update){
    const select=el("select");
    for(const [value,text] of Object.entries(items))select.add(new Option(text,value));
    select.value=String(current);
    select.onchange=()=>{update(select.value);change();};
    row(title,description,select);
    return select;
  }
  function toggle(title,hint,k){
    const input=el("input","pref-toggle");
    input.type="checkbox";
    input.checked=options[k];
    input.onchange=()=>{options[k]=input.checked;change();};
    row(title,hint,input);
  }
  function profile(){
    const photo=el("div","photo-line");
    const upload=el("input");
    upload.type="file";
    upload.accept="image/jpeg,image/png,image/webp";
    upload.hidden=true;
    const render=()=>photo.replaceChildren(avatar(user),upload,
      button(null,"更换头像",()=>upload.click(),"btn"),
      button(null,"移除",()=>{user.avatar="";change();render();},"btn"));
    upload.onchange=async()=>{
      const f=upload.files[0];
      if(!f)return;
      busy=save.disabled=true;
      try{user.avatar=await thumbnail(f);change();render();}
      catch{message.textContent="请使用 5 MB 以内的 JPG、PNG 或 WebP 图片。";}
      finally{upload.value="";busy=false;save.disabled=!dirty;}
    };
    render();content.append(photo);
    for(const [label,k,limit,hint] of [["显示名称","name",40,"用于左下角的本地资料卡"],["用户名","handle",30,"选填，不含 @"],["电子邮箱","email",160,"选填，仅在本机保存"]]){
      const input=el("input");
      input.name=k;
      input.autocomplete="off";
      input.maxLength=limit;
      input.value=user[k];
      input.oninput=()=>{user[k]=input.value;change();};
      row(label,hint,input);
    }
    row("账户登录","暂未连接身份服务，不需要输入密码。",
      button("login",$("profile-button").dataset.signed==="true"?"退出登录":"登录",()=>authenticate(message),"btn"));
  }
  function general(){
    row("当前项目",data.path);
    const path=el("input");
    path.value=library;
    path.id="library-path";
    path.setAttribute("aria-label","新项目保存位置");
    path.oninput=()=>{library=path.value;change();};
    const box=row("新项目保存位置","修改后不会移动现有项目。",button("folder","选择文件夹",()=>{
      const picked=window.prompt("Vivian.selectProjectFolder","");
      if(picked){path.value=library=picked;change();}
    },"btn"));
    box.after(path);
    row("DeepSeek Harness","密钥由 Windows 加密。下一次发送时读取，BGE 向量由本机计算。",
      button(null,"设置密钥",configureDeepSeek,"btn"));
    row("版本","VivianAgent 0.8.3 · 桌面工作台");
  }
  function appearance(){
    const colors=colorChoices(theme,value=>{theme=value;change();});
    row("界面配色","切换后即时预览，保存后应用于当前项目。",colors).classList.add("pref-samples");
    choices("列表密度","调整项目栏中的行距。",{compact:"紧凑",regular:"标准",relaxed:"宽松"},options.density,v=>options.density=v);
    choices("界面缩放","保存后应用，视图菜单可临时调整。",Object.fromEntries([80,90,100,110,120,130,140].map(n=>[n,n+"%"])),options.zoom,v=>options.zoom=Number(v));
    toggle("界面动效","关闭后减少过渡动画。","motion");
  }
  function keyboard(){
    choices("新聊天","全局系统热键保持不变。",{n:"Ctrl + N",j:"Ctrl + J",m:"Ctrl + M"},key,v=>{
      key=v;$("new-binding").textContent="Ctrl+"+key.toUpperCase();
    }).id="new-key";
    choices("发送消息","Shift + Enter 始终换行。",{enter:"Enter",ctrl:"Ctrl + Enter"},options.send,v=>options.send=v);
    content.append(shortcutList(commands,key));
  }
  async function status(seq){
    row("当前项目",data.path);
    row("项目内容",state.notes.length+" 个节点 · "+state.edges.length+" 条连线");
    const info=await post("/desktop/seats",{action:"status",room:""});
    if(seq!==revision||!d.open)return;
    row("本机服务",info.ok?"已连接":"读取失败，请重新启动本机服务。");
    row("已发现的客户端",info.ok?Object.values(info.clients).join("、")||"未发现外部客户端":"不可用");
    row("故障排除","命令行客户端能被识别时仍需核对登录、目录和工具权限。蜂巢任务无结果时请先查看席位轨迹。");
  }
  function tasks(){
    const active=new Set([...document.querySelectorAll(".flow-node.graph-current")].map(n=>n.dataset.id));
    row("当前窗口","显示本窗口正在执行的对话和画布节点。蜂巢席位请在任务板中查看。",button(null,"刷新",()=>show("tasks"),"btn"));
    for(const [title,ids] of [["对话",runningNotes],["画布",active]]){
      const names=state.notes.filter(n=>ids.has(n.id)).map(n=>n.title);
      row(title+" · "+names.length,names.join("、")||"暂无运行中的任务");
    }
  }
  function show(id){
    revision++;
    const index=pages.findIndex(p=>p[0]===id);
    for(const b of links){
      const match=b.dataset.category===id;
      b.classList.toggle("chosen",match);
      if(match){
        b.setAttribute("aria-current","page");
        b.scrollIntoView({block:"nearest",inline:"nearest"});
      }else b.removeAttribute("aria-current");
    }
    content.dataset.section=id;
    content.replaceChildren(el("h2",null,pages[index][1]),el("p","muted",id==="account"?"资料保存在本机的 Vivian 安装目录，所有项目共用。":"Vivian   /   "+data.title));
    content.scrollTop=0;
    if(id==="account")profile();
    if(id==="general")general();
    if(id==="appearance")appearance();
    if(id==="keyboard")keyboard();
    if(id==="navigation"){
      toggle("展开工作区","打开项目时直接显示文件列表。","files");
      toggle("显示文件类型","在文件名右侧显示脚本、对话等类型。","labels");
      row("整理文件","拖动对话、笔记或脚本到文件夹。右键可置顶、移动或删除。");
    }
    if(id==="privacy"){
      row("项目存储",data.path);
      row("资料与设备","显示名称、头像和可选联系方式保存在程序目录 native_app/.runtime/profile.json。请勿分享整个安装目录。");
      row("执行记录","项目下的 .fusion-workbench/activity 保存本地明文轨迹。删除节点后可能仍保留，外发前请检查。");
      row("文件与权限","浏览文件不会改变节点工作目录。执行本地脚本前请检查代码、数据与审批范围。");
    }
    if(id==="guide"){
      row("项目与文件","同一工作区可以有多张流程图。点击图名切换标签，关闭标签会保留文件。");
      row("工作流画布","用加号或右键创建节点。拖动时按住 Alt 暂停吸附，方向键微调，F 显示整张图。按 Ctrl+G 查找节点，回车定位，Ctrl+Enter 打开。");
      row("笔记与对话","Ctrl+Shift+M 预览笔记，Ctrl+Shift+F 查找当前对话、笔记或文件内容。悬停对话左侧的短线预览提问，单击跳转。");
      row("运行与审批","在画布按 Ctrl+Shift+E 打开运行设置。发送消息不代表同意执行工具，请先核对工具名称、内容和范围。");
      row("快捷操作","按 Ctrl+K 打开命令面板，按 Ctrl+F 在项目栏中查找，按 Ctrl+, 进入设置。");
    }
    if(id==="news"){
      row("对话与阅读","输入草稿随会话单独保留在窗口里。可在长对话中逐处查找、返回最新消息，或从总结跳回原轮次。");
      row("笔记编辑","可以预览排版，写入遇到其他修改时先比较两个版本。");
      row("画布对齐","边缘和中心线会同时提示接近的位置，支持撤销和重做节点移动与尺寸更改。");
      row("蜂巢协作","各个房间单独记住草稿与接收人，点击依赖图节点可直接查看对应任务。");
      row("桌面菜单","在顶部切换画布与对话、回到上一项或调整缩放。");
      row("本机资料与个性化","点击左下角头像设置名称和图片，也可以选择主题色、列表密度和发送方式。");
    }
    if(id==="about"){
      content.append(aboutVivian());
      row("本地工作台","在项目中管理笔记、对话、脚本和协作流程。",button(null,"用户指南",()=>show("guide"),"btn"));
    }
    if(id==="status")status(revision);
    if(id==="tasks")tasks();
  }
  async function submit(){
    if(busy||!dirty||save.hidden)return;
    busy=save.disabled=content.inert=nav.inert=true;
    message.textContent="正在保存…";
    try{
      let profileSaved=false;
      if(changedUser()){
        const result=await studio({action:"save-profile",profile:user});
        if(!result.ok){show("account");message.textContent=result.error;return;}
        await refreshAccount();
        Object.assign(initial,user);
        profileSaved=true;
      }
      if(changedOptions()){
        const result=await studio({action:"settings",key,theme,library:library.trim(),preferences:options});
        if(!result.ok){message.textContent=(profileSaved?"本机资料已保存，项目设置未保存。":"")+(result.error||"保存失败，请重试。");return;}
        if(options.files!==data.preferences.files)$("active-project").open=options.files;
        apply(result);
        Object.assign(data,result);
        onSave();
      }
      dirty=false;
      d.close();
    }finally{
      busy=content.inert=nav.inert=false;
      save.disabled=!dirty;
      if(d.open)save.focus();
    }
  }
}
