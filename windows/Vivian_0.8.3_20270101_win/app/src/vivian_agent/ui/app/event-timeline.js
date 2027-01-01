import {el} from "./api.js";

const timeFormat=new Intl.DateTimeFormat("zh-CN",{hour12:false,hour:"2-digit",minute:"2-digit",second:"2-digit"});
export const clock=n=>Number.isFinite(n)?timeFormat.format(n):"—";
export const duration=n=>n<1000?n+" ms":n<60000?(n/1000).toFixed(1)+" 秒":Math.floor(n/60000)+" 分 "+Math.floor(n/1000%60)+" 秒";

// 追加事件、载入更早记录、输入搜索词都不改变同一条记录的含义。
// 不把图表的标识、区间和筛选状态混进原始事件 JSON。
const intervals=new WeakMap(),keys=new WeakMap(),latencies=new WeakMap();
export const latencyOf=e=>latencies.get(e)??e.latency;
const rawKey=e=>JSON.stringify([e.run,e.at,e.type,e.tool_call_id]);
export const eventKey=e=>keys.get(e)||rawKey(e);

const tracks={general:"事件",model:"模型",tool:"工具",approval:"审批"};
const pairs=new Map([
  ["model","modelEnd"],["ToolCallRequested","ToolResult"],["ApprovalRequested","Approval"]
]);
const endTypes=new Set(pairs.values());
function channel(e){
  if(e.type==="Approval"||e.type==="ApprovalRequested")return "approval";
  if(e.type==="model"||e.type==="modelEnd")return "model";
  if(e.tool_call_id||["ToolCallRequested","ToolResult","file","arguments","output"].includes(e.type))return "tool";
  return "general";
}

export function indexRun(events){
  const occurrences=new Map(),starts=new Map();
  for(const e of events){
    const signature=rawKey(e);
    const count=occurrences.get(signature)||0;
    occurrences.set(signature,count+1);
    keys.set(e,signature+"-"+count);
    intervals.delete(e);
    latencies.delete(e);
    if(!Number.isFinite(e.at)||(!pairs.has(e.type)&&!endTypes.has(e.type)))continue;
    const lane=channel(e);
    const token=lane==="model"?e.step??"":e.tool_call_id;
    if(token==null)continue;
    const key=lane+"/"+token;
    if(pairs.has(e.type)){starts.set(key,e);continue;}
    const first=starts.get(key);
    if(!first||pairs.get(first.type)!==e.type||first.at>e.at)continue;
    starts.delete(key);
    intervals.set(first,e.at-first.at);
    if(e.type!=="Approval")latencies.set(e,e.at-first.at);
  }
}

function relocate(host,button){
  const target=[...host.querySelectorAll(".event-row")].find(row=>row.dataset.event===button.dataset.event);
  if(!target)return;
  target.open=true;
  const head=target.firstElementChild;
  head.focus({preventScroll:true});
  const strip=host.querySelector(".time-strip");
  const inset=getComputedStyle(strip).position==="sticky"?strip.offsetHeight:0;
  const room=host.clientHeight-inset;
  host.scrollTop+=head.getBoundingClientRect().top-host.getBoundingClientRect().top-inset-Math.max(6,room*.24);
}

export function timeline(rows,host,labels,journal){
  const strip=el("details","time-strip");
  const caption=el("summary","time-summary");
  const readout=el("span","time-readout");
  const points=rows.filter(e=>Number.isFinite(e.at)).sort((a,b)=>a.at-b.at);
  if(!points.length)return document.createDocumentFragment();
  const start=points[0].at;
  const end=points.reduce((n,e)=>Math.max(n,e.at+(intervals.get(e)||0)),start);
  const span=Math.max(1,end-start);
  const totalSpan=end===start?clock(start):"跨度 "+duration(end-start);
  const message=clock(start)+(end>start?" – "+clock(end):"");
  readout.textContent=message;
  caption.append(el("strong","",totalSpan),el("span","",points.length+" 条事件"),readout);
  strip.append(caption);
  strip.open=journal.chartOpen;
  caption.onclick=()=>{journal.chartOpen=!strip.open;};

  const bars=new Map(),buttons=[];
  const fragment=document.createDocumentFragment();
  for(const [name,label] of Object.entries(tracks)){
    const track=el("div","time-track");
    const bar=el("div","time-bars");
    track.dataset.kind=name;
    track.append(el("span","",label),bar);
    bars.set(name,bar);
  }
  function reveal(button){
    readout.textContent=button.title;
    strip.style.setProperty("--cursor",button.style.left);
    strip.classList.add("inspecting");
  }
  function blur(){
    if(strip.contains(document.activeElement)&&document.activeElement.matches(".segment")){
      reveal(document.activeElement);
    }else{
      readout.textContent=message;
      strip.classList.remove("inspecting");
    }
  }
  points.forEach((e,i)=>{
    const name=channel(e), ms=intervals.get(e)||0;
    const button=el("button","segment"+(ms?" interval":""));
    button.type="button";
    button.style.left=99*(e.at-start)/span+"%";
    button.style.width=99*ms/span+"%";
    button.dataset.event=eventKey(e);
    button.dataset.elapsed=String(ms);
    button.tabIndex=i===0?0:-1;
    const note=name==="tool"&&ms?"含可能的审批等待":"";
    const time=clock(e.at)+"."+String(e.at%1000).padStart(3,"0");
    button.title=[time,labels[e.type]||e.type,e.name,ms?duration(ms):"",note].filter(Boolean).join(" · ");
    button.setAttribute("aria-label",button.title+"，查看事件记录");
    button.onpointerenter=()=>reveal(button);
    button.onpointerleave=blur;
    button.onfocus=()=>{
      if(button.tabIndex!==0){
        const old=strip.querySelector(".segment[tabindex='0']");
        if(old)old.tabIndex=-1;
        button.tabIndex=0;
      }
      reveal(button);
    };
    button.onblur=blur;
    button.onclick=()=>relocate(host,button);
    button.onkeydown=event=>{
      if(event.altKey||event.metaKey||event.ctrlKey||event.shiftKey)return;
      const next={ArrowLeft:i-1,ArrowRight:i+1,Home:0,End:buttons.length-1}[event.key];
      if(!Number.isInteger(next))return;
      event.preventDefault();
      buttons[next]?.focus({preventScroll:true});
    };
    buttons.push(button);
    bars.get(name).append(button);
  });
  for(const bar of bars.values())if(bar.childElementCount)fragment.append(bar.parentElement);
  strip.append(fragment);
  return strip;
}
