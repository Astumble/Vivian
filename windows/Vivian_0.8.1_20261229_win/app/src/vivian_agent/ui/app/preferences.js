import {el,post} from "./api.js";
import {state} from "./store.js";
import {load,apply,studio} from "./studio.js";
import {$,button,icon} from "./desktop-icons.js";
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
  const close=()=>{
    if(!busy && (!dirty || confirm("放弃还没有保存的更改？")))d.close();
  };
  const search=el("input");
  search.type="search";
  search.placeholder="搜索设置";
  search.setAttribute("aria-label","搜索设置");
  const field=el("div","prefs-search");
  field.append(icon("search"),search);
  nav.append(button("back","返回应用",close),field);
  const links=[];
  for(const [id,title,glyph,tags] of pages){
    const item=button(glyph,title,()=>show(id));
    item.dataset.category=id;
    item.dataset.match=(title+tags).toLowerCase();
    links.push(item);
    nav.append(item);
  }
  const none=el("small","muted","没有匹配的设置");
  none.hidden=true;
  nav.append(none);
  search.oninput=()=>{
    const q=search.value.toLowerCase().trim();
    for(const item of links)item.hidden=!item.dataset.match.includes(q);
    const first=links.find(b=>!b.hidden);
    none.hidden=!!first;
    if(first && q)show(first.dataset.category);
  };
  search.onkeydown=e=>{if(e.key==="Enter")links.find(b=>!b.hidden)?.focus();};
  foot.append(message,button(null,"取消",close,"btn"),save);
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
  function change(){
    dirty=true;
    message.textContent="有未保存的更改";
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
      finally{upload.value="";busy=save.disabled=false;}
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
    path.oninput=()=>{library=path.value;change();};
    const box=row("新项目保存位置","修改后不会移动现有项目。",button("folder","选择文件夹",()=>{
      const picked=window.prompt("Vivian.selectProjectFolder","");
      if(picked){path.value=library=picked;change();}
    },"btn"));
    box.after(path);
    row("DeepSeek Harness","密钥由 Windows 加密。下一次发送时读取，BGE 向量由本机计算。",
      button(null,"设置密钥",configureDeepSeek,"btn"));
    row("版本","VivianAgent 0.8.1 · 桌面工作台");
  }
  function appearance(){
    const colors=el("div","pref-colors");
    const themes={iris:"鸢尾",rose:"玫瑰",ink:"墨蓝"};
    for(const [id,name] of Object.entries(themes)){
      const chip=button(null,name,()=>{
        theme=id;change();
        for(const b of colors.children)b.setAttribute("aria-pressed",String(b===chip));
      },"theme-choice");
      chip.dataset.color=id;
      chip.setAttribute("aria-pressed",String(theme===id));
      colors.append(chip);
    }
    row("界面配色","预览后点击保存即可应用到当前项目。",colors);
    choices("列表密度","调整项目栏中的行距。",{compact:"紧凑",regular:"标准",relaxed:"宽松"},options.density,v=>options.density=v);
    choices("界面缩放","保存后应用，视图菜单可临时调整。",Object.fromEntries([80,90,100,110,120,130,140].map(n=>[n,n+"%"])),options.zoom,v=>options.zoom=Number(v));
    toggle("界面动效","关闭后减少过渡动画。","motion");
  }
  function keyboard(){
    choices("新聊天","全局系统热键保持不变。",{n:"Ctrl + N",j:"Ctrl + J",m:"Ctrl + M"},key,v=>key=v).id="new-key";
    choices("发送消息","Shift + Enter 始终换行。",{enter:"Enter",ctrl:"Ctrl + Enter"},options.send,v=>options.send=v);
    for(const [text,shortcut] of commands().filter(c=>c[1]))row(text,"",el("kbd",null,text==="新聊天"?"Ctrl+"+key.toUpperCase():shortcut));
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
    for(const b of links)b.classList.toggle("chosen",b.dataset.category===id);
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
      row("项目与文件","打开 .flow.json 项目文件进入对应画布。其他项目在独立窗口打开。");
      row("工作流画布","右键单击空白处新建节点，按住右键拖动画布。通过视图菜单或 Ctrl+Shift+E 打开运行设置。");
      row("快捷操作","按 Ctrl+K 打开命令面板，按 Ctrl+F 在项目栏中查找，按 Ctrl+, 进入设置。");
    }
    if(id==="news"){
      row("工作区","对话、笔记、脚本和项目文件可以在同一棵文件树中查找。");
      row("桌面菜单","在顶部切换画布与对话、回到上一项或调整缩放。");
      row("本机资料与个性化","点击左下角头像设置名称和图片，也可以选择主题色、列表密度和发送方式。");
    }
    if(id==="about"){
      row("关于 Vivian","VivianAgent 0.8.1 · Windows 桌面工作台");
      row("本地工作台","在项目中管理笔记、对话、脚本和协作流程。",button(null,"用户指南",()=>show("guide"),"btn"));
    }
    if(id==="status")status(revision);
    if(id==="tasks")tasks();
  }
  async function submit(){
    if(busy)return;
    busy=save.disabled=content.inert=nav.inert=true;
    message.textContent="正在保存…";
    try{
      if(JSON.stringify(initial)!==JSON.stringify(user)){
        const result=await studio({action:"save-profile",profile:user});
        if(!result.ok){show("account");message.textContent=result.error;return;}
        await refreshAccount();
        Object.assign(initial,user);
      }
      if(key!==data.key || theme!==data.theme || library!==data.library || JSON.stringify(options)!==JSON.stringify(data.preferences)){
        const result=await studio({action:"settings",key,theme,library:library.trim(),preferences:options});
        if(!result.ok){message.textContent=result.error;return;}
        if(options.files!==data.preferences.files)$("active-project").open=options.files;
        apply(result);
        Object.assign(data,result);
        onSave();
      }
      dirty=false;
      d.close();
    }finally{busy=save.disabled=content.inert=nav.inert=false;}
  }
}
