'use strict';
// 内部移动不经过桌面的文件拖入入口。保留点击和中键关闭行为。
window.inspectorDrag=function(handle,{start,move,end}){
 handle.draggable=false;
 handle.addEventListener('pointerdown',e=>{
  if(e.button!==0||e.target.closest('.tabClose,.trackHead button')||e.isPrimary===false)return;
  const id=e.pointerId,x=e.clientX,y=e.clientY;
  let active=false;
  function update(ev){
   if(ev.pointerId!==id)return;
   if(!active){
    if(Math.hypot(ev.clientX-x,ev.clientY-y)<5)return;
    active=true;
    if(handle.hasPointerCapture?.(id)===false&&ev.isTrusted)handle.setPointerCapture(id);
    document.body.classList.add('isDragging');
    start(ev);
   }
   ev.preventDefault();move(ev);
  }
  function cancel(ev){if(ev.key==='Escape')finish(null)}
  function blur(){finish(null)}
  function blockClick(event){event.preventDefault();event.stopImmediatePropagation()}
  function finish(ev){
   if(ev&&ev.pointerId!==id)return;
   document.removeEventListener('pointermove',update,true);
   document.removeEventListener('pointerup',finish,true);
   document.removeEventListener('pointercancel',finish,true);
   document.removeEventListener('keydown',cancel,true);
   window.removeEventListener('blur',blur);
   if(!active)return;
   if(handle.hasPointerCapture(id))handle.releasePointerCapture(id);
   document.body.classList.remove('isDragging');
   document.addEventListener('click',blockClick,true);
   setTimeout(()=>document.removeEventListener('click',blockClick,true),0);
   end(ev?.type==='pointerup'?ev:null);
  }
  document.addEventListener('pointermove',update,true);
  document.addEventListener('pointerup',finish,true);
  document.addEventListener('pointercancel',finish,true);
  document.addEventListener('keydown',cancel,true);
  window.addEventListener('blur',blur);
 });
};
// One page element per module. Analysis tabs share the view and have separate session state.
window.createInspectorWorkspace=function({offline,onSwitch,onOverlay}){
 const byId=id=>document.getElementById(id), list=byId('tabList'), popup=byId('workspaceMenu');
 const pages=new Map(), tabs=[], recent=[], help=byId('workspaceHelp');
 let current=null,serial=0,analysisNumber=1,owner=null;
 const button=(label,cls='')=>{
  const el=document.createElement('button');
  el.type='button';el.textContent=label;el.className=cls;
  return el;
 };
 const icons={
  close:'M4 4L12 12M12 4L4 12',pin:'M6 2H10V6L12 8V9H4V8L6 6ZM8 9V14',
  open:'M2 2H14V14H2ZM6 2V14M9 6L11 8L9 10',down:'M4 6L8 10L12 6'
 };
 function icon(name){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox','0 0 16 16');svg.setAttribute('aria-hidden','true');
  const path=document.createElementNS(svg.namespaceURI,'path');path.setAttribute('d',icons[name]);svg.append(path);
  return svg;
 }
 for(const [id,name] of Object.entries({closeExplorer:'close',pinExplorer:'pin',showExplorer:'open',tabPicker:'down'}))
   byId(id).append(icon(name));
 function revealTab(t){
  t?.wrapper.scrollIntoView({block:'nearest',inline:'nearest'});
 }
 // 改变窗口宽度和快速收放左栏时，都保留当前页的完整标签及关闭按钮。
 const keepTabInView=()=>revealTab(current);
 new ResizeObserver(keepTabInView).observe(list);
 // 同一帧内收起再展开时，标签区的最终尺寸不变，但滚动位置已被压缩。
 if(!offline)new MutationObserver(keepTabInView).observe(byId('explorer'),{attributeFilter:['hidden']});
 function focusTab(t){
  if(!t)return;
  t.button.focus({preventScroll:true});
  revealTab(t);
 }
 function select(t,focus=false){
  const prev=current;
  if(prev!==t){
   if(prev)prev.scroll=document.querySelector('main.wrap').scrollTop;
   current=t;
   for(const {page} of pages.values())page.hidden=page!==t?.page;
   byId('noTabs').hidden=!!t;
   document.body.dataset.panel=t?.id||'none';
   for(const entry of tabs){
    const active=entry===t;
    entry.button.classList.toggle('selected',active);
    entry.wrapper.classList.toggle('selected',active);
    entry.button.setAttribute('aria-selected',String(active));
    entry.button.tabIndex=active?0:-1;
   }
   if(t)t.page.setAttribute('aria-labelledby',t.button.id);
  }
  onSwitch(t,prev);
  if(prev!==t)document.querySelector('main.wrap').scrollTop=t?.scroll||0;
  if(focus)focusTab(t);
  else revealTab(t);
 }
 function move(t,to){
  const from=tabs.indexOf(t);
  if(from<0||to===from||to<0||to>=tabs.length)return;
  tabs.splice(from,1);tabs.splice(to,0,t);
  list.insertBefore(t.wrapper,tabs[to+1]?.wrapper||null);
  focusTab(t);
 }
 function mount(t,position=tabs.length){
  const wrapper=document.createElement('div'),main=button(t.title,'tabLabel'),close=button('','tabClose');
  wrapper.className='sheet';wrapper.setAttribute('role','presentation');
  main.id='sheet-'+(++serial);main.dataset.nav=t.id;main.setAttribute('role','tab');
  main.tabIndex=-1;main.setAttribute('aria-controls',t.id);main.setAttribute('aria-selected','false');
  main.title=t.title;
  close.append(icon('close'));close.title='关闭 '+t.title;
  close.setAttribute('aria-label',close.title);close.tabIndex=-1;
  Object.assign(t,{wrapper,button:main});
  main.onclick=()=>select(t,true);
  close.onclick=()=>dismiss(t);
  wrapper.onauxclick=e=>{if(e.button===1){e.preventDefault();dismiss(t)}};
  wrapper.oncontextmenu=e=>{e.preventDefault();showMenu('tab',main,e,t)};
  let target=null;
  inspectorDrag(wrapper,{
   start(){select(t,true)},
   move(e){
    const rect=list.getBoundingClientRect();
    if(e.clientX>rect.right-16)list.scrollLeft+=15;
    else if(e.clientX<rect.left+16)list.scrollLeft-=15;
    const over=document.elementFromPoint(e.clientX,e.clientY)?.closest('.sheet');
    const next=tabs.find(a=>a.wrapper===over&&a!==t);
    if(next===target)return;
    target?.wrapper.classList.remove('before','after');target=next;
    if(target)target.wrapper.classList.add(tabs.indexOf(t)<tabs.indexOf(target)?'after':'before');
   },
   end(e){
    if(e&&target)move(t,tabs.indexOf(target));
    target?.wrapper.classList.remove('before','after');target=null;
   }
  });
  wrapper.append(main,close);
  list.insertBefore(wrapper,tabs[position]?.wrapper||null);
  tabs.splice(position,0,t);
  return t;
 }
 function register(page){
  const id=page.id,title=page.dataset.inspectorTab?.trim();
  if(offline&&page.classList.contains('desk'))return;
  if(!id||!title||pages.has(id))throw Error('模块需要唯一的 id 和标签名称');
  page.hidden=true;page.setAttribute('role','tabpanel');
  const module={id,title,page};
  pages.set(id,module);
  return mount({...module,home:true});
 }
 function open(id,focus=false){
  if(!pages.has(id))return;
  let t=tabs.find(item=>item.id===id&&item.home);
  if(!t){
   const index=recent.findIndex(s=>s.tab.id===id&&s.tab.home);
   if(index>=0)t=mount(recent.splice(index,1)[0].tab);
   else t=mount({...pages.get(id),home:true});
  }
  select(t,focus);
 }
 function addAnalysis(){
  if(offline)return;
  const t=mount({...pages.get('monitor'),title:'分析 ('+(++analysisNumber)+')',home:false});
  select(t,true);
 }
 function dismiss(t=current){
  const pos=tabs.indexOf(t);
  if(pos<0)return;
  t.wrapper.remove();tabs.splice(pos,1);
  recent.unshift({tab:t,pos});
  if(recent.length>12)recent.pop();
  if(t===current)select(tabs[Math.min(pos,tabs.length-1)]||null,true);
  if(!tabs.length)byId('chooseModule').focus();
 }
 function restore(){
  const item=recent.shift();
  if(item)select(mount(item.tab,Math.min(tabs.length,item.pos)),true);
 }
 list.onwheel=e=>{
  if(e.deltaY&&list.scrollWidth>list.clientWidth){e.preventDefault();list.scrollLeft+=e.deltaY}
 };
 const entry=(label,fn,key='',disabled=false,checked=false)=>({label,fn,key,disabled,checked});
 const execute=(id,label,shortcut='')=>entry(label,()=>byId(id).click(),shortcut,byId(id).disabled);
 const monitor=(label,action,shortcut='',checked=false)=>entry(label,()=>{
  if(current?.id!=='monitor')open('monitor');
  window.monitorUI?.command?.(action);
 },shortcut,false,checked);
 function entries(kind,t){
  const modules=Array.from(pages.values(),m=>entry(m.title,()=>open(m.id,true),'',false,current?.id===m.id));
  const activeTabs=tabs.map((s,i)=>entry(s.title,()=>select(s,true),i<9?'Ctrl+'+(i+1):'',false,s===current));
  const closed=modules.filter((_,i)=>!tabs.some(s=>s.home&&s.id===Array.from(pages.keys())[i]));
  const newPage=entry('新建分析页',addAnalysis,'Ctrl+T');
  const reopen=entry('重新打开关闭的标签',restore,'Ctrl+Shift+T',!recent.length);
  switch(kind){
   case 'file':return [execute('folder','导入文件夹…','Ctrl+O'),execute('zip','导入 ZIP…'),
    execute('sync','同步为新版'),null,execute('export','导出文件对比报告…')];
   case 'analysis':return [newPage,monitor('打开全部模块图表','all'),null,
    monitor(byId('freeze').textContent,'freeze','F8'),monitor('回到最新','latest'),monitor('复位时间轴','reset','Home'),
    monitor('清空此来源所有分析页','clear'),null,entry('进入模型单测',()=>open('models'))];
   case 'view':return [...modules,...(offline?[]:[null,
    monitor('图表资源管理器','explorer','Ctrl+B',!document.body.classList.contains('noExplorer')),
    monitor('详细信息','details'),monitor('分析设置','settings'),monitor('诊断控制台','console'),
    null,monitor('还原面板布局','layout')])];
   case 'tab':return [entry('关闭标签',()=>dismiss(t),'Ctrl+W'),reopen,null,
    entry('向左移动',()=>move(t,tabs.indexOf(t)-1),'',tabs.indexOf(t)===0),
    entry('向右移动',()=>move(t,tabs.indexOf(t)+1),'',tabs.indexOf(t)===tabs.length-1)];
   case 'window':return [...(offline?[]:[newPage]),entry('关闭当前标签',()=>dismiss(),'Ctrl+W',!current),reopen,
     ...(activeTabs.length?[null,...activeTabs]:[]),...(closed.length?[null,...closed.map(m=>({...m,label:'打开 '+m.label}))]:[])];
   case 'help':return [entry('快捷操作与说明',showHelp,'F1')];
  }
 }
 function overlay(){
  onOverlay(!popup.hidden||help.open);
 }
 function hideMenu(returnFocus=false,notify=true){
  const was=owner;
  if(!was)return;
  popup.hidden=true;owner=null;
  was.setAttribute('aria-expanded','false');popup.replaceChildren();
  if(returnFocus)was.focus({preventScroll:true});
  if(notify)overlay();
 }
 function showMenu(kind,anchor,where=null,t=current){
  if(owner===anchor&&!where){hideMenu(true);return}
  hideMenu(false,false);
  owner=anchor;anchor.setAttribute('aria-expanded','true');
  const r=anchor.getBoundingClientRect();
  for(const item of entries(kind,t)){
   if(!item){popup.append(document.createElement('hr'));continue}
   const b=button(item.label);
   b.setAttribute('role','menuitem');b.disabled=item.disabled;
   b.classList.toggle('checked',!!item.checked);
   if(item.key){const k=document.createElement('kbd');k.textContent=item.key;b.append(k)}
   b.onclick=()=>{hideMenu(true,false);item.fn();overlay()};
   popup.append(b);
  }
  popup.hidden=false;overlay();
  popup.style.left=Math.max(2,Math.min(where?.clientX??r.left,innerWidth-popup.offsetWidth-4))+'px';
  popup.style.top=Math.max(2,Math.min(where?.clientY??r.bottom,innerHeight-popup.offsetHeight-4))+'px';
  popup.querySelector('button:not(:disabled)')?.focus({preventScroll:true});
 }
 function showHelp(){
  const rows=offline?[
   ['报告范围','本文件只含快照元数据，离线可查看统计、筛选文件和核对指纹。'],
   ['文件对比','点分组或模块查看清单。逐行差异需回到桌面测试台。']
  ]:[
   ['打开图表','单击左侧条目切换当前图表，双击或拖到分析区可上下对照多个模块。'],
   ['新建与切换','Ctrl+T 新建分析页。Ctrl+Tab 切换，Ctrl+W 关闭，Ctrl+Shift+T 恢复。'],
   ['排列面板','拖动标题可调整顺序。拖动分隔线调整尺寸，双击分隔线复位。'],
   ['时间范围','在下方时间轴滚轮缩放，图内用 Ctrl + 滚轮。横向拖选，Shift 拖动平移。点“回到最新”恢复本页跟随并清除筛选。'],
   ['数据来源','现场、独立演示和本机实验分开显示。F8 暂停当前页，后台仍在接收。'],
   ['本次连接','每个来源的分析页只在内存保留最近 1,200 条事件。清空影响同一来源的全部分析页，断线或新建对话清除对应旧图。'],
   ['版本与训练','切换或关闭标签不会停止测试。停止操作请回到相应模块。']
  ];
  byId('helpText').replaceChildren(...rows.map(([title,text])=>{
   const p=document.createElement('p'),b=document.createElement('b');b.textContent=title;p.append(b,text);return p;
  }));
  help.showModal();overlay();
 }
 for(const b of document.querySelectorAll('[data-menu]')){
  b.setAttribute('aria-haspopup','menu');b.setAttribute('aria-expanded','false');
  if(b.closest('#menus'))b.setAttribute('role','menuitem');
  b.onclick=()=>showMenu(b.dataset.menu,b);
  b.onpointerenter=()=>{if(owner?.closest('#menus')&&b!==owner&&b.closest('#menus'))showMenu(b.dataset.menu,b)};
  b.onkeydown=e=>{if(e.key==='ArrowDown'){e.preventDefault();showMenu(b.dataset.menu,b)}};
 }
 function adjacentMenu(from,offset){
  const buttons=[...byId('menus').children].filter(el=>el.offsetWidth);
  return buttons[(buttons.indexOf(from)+offset+buttons.length)%buttons.length];
 }
 byId('menus').addEventListener('keydown',e=>{
  if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();adjacentMenu(e.target,e.key==='ArrowLeft'?-1:1).focus()}
 });
 popup.onkeydown=e=>{
  const options=[...popup.querySelectorAll('button:not(:disabled)')],pos=options.indexOf(e.target);
  if(e.key==='Escape'||e.key==='Tab')hideMenu(true);
  else if(['ArrowLeft','ArrowRight'].includes(e.key)&&owner?.closest('#menus')){
   const b=adjacentMenu(owner,e.key==='ArrowLeft'?-1:1);showMenu(b.dataset.menu,b);
  }else if(['ArrowDown','ArrowUp','Home','End'].includes(e.key)){
   const i=({Home:0,End:options.length-1,ArrowDown:pos+1,ArrowUp:pos-1})[e.key];
   options[(i+options.length)%options.length]?.focus();
  }else return;
  e.preventDefault();e.stopPropagation();
 };
 document.addEventListener('pointerdown',e=>{if(owner&&!popup.contains(e.target)&&!owner.contains(e.target))hideMenu()});
 window.addEventListener('blur',()=>hideMenu());
 window.addEventListener('resize',()=>hideMenu());
 byId('newAnalysis').onclick=addAnalysis;
 byId('chooseModule').onclick=()=>showMenu('window',byId('tabPicker'));
 byId('closeHelp').onclick=()=>help.close();help.onclose=overlay;
 document.addEventListener('keydown',e=>{
  if(e.defaultPrevented||e.isComposing||e.altKey||e.metaKey||!popup.hidden||document.querySelector('dialog[open]')||
     window.M01?.visible||!byId('mask').hidden)return;
  const k=e.key.toLowerCase(),ctrl=e.ctrlKey;
  if(ctrl&&k==='t'&&e.shiftKey)restore();
  else if(ctrl&&k==='t'&&!offline)addAnalysis();
  else if(ctrl&&k==='w')dismiss();
  else if(ctrl&&k==='o'&&!offline)byId('folder').click();
  else if(ctrl&&k==='b'&&!offline)monitor('','explorer').fn();
  else if(ctrl&&/^[1-9]$/.test(k)&&tabs[+k-1])select(tabs[+k-1],true);
  else if(e.key==='F1')showHelp();
  else if(e.key==='F8'&&current?.id==='monitor')byId('freeze').click();
  else if(e.key==='Home'&&!ctrl&&current?.id==='monitor'&&!e.target.closest?.('input,textarea,select,button,[role=slider],[role=separator]'))
   monitor('','reset').fn();
  else if(tabs.length&&(ctrl&&k==='tab'||e.target.closest?.('#tabList')&&['ArrowLeft','ArrowRight','Home','End'].includes(e.key))){
   const dx=k==='tab'?(e.shiftKey?-1:1):k==='arrowleft'?-1:1;
   const at=k==='home'?0:k==='end'?tabs.length-1:(tabs.indexOf(current)+dx+tabs.length)%tabs.length;
   select(tabs[at],true);
  }else return;
  e.preventDefault();
 });
 const order=['monitor','models','labSpace','summary','files'];
 const index=el=>order.includes(el.id)?order.indexOf(el.id):order.length;
 [...document.querySelectorAll('[data-inspector-tab]')].sort((a,b)=>index(a)-index(b)).forEach(register);
 return {open,register,addAnalysis,restore,dismiss,get current(){return current},
  get sessions(){return [...tabs,...recent.map(r=>r.tab)].map(t=>t.session).filter(Boolean)}, get entries(){return tabs.slice()}, get overlay(){return !!owner||help.open}};
};
