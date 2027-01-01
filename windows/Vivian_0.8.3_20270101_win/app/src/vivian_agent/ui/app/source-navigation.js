// 选区始终以 textarea 的 UTF-16 偏移计算。行号按可见范围绘制，不复制整篇源码。
import {icon} from "./desktop-icons.js";
import {el} from "./api.js";

const escaped=text=>text.replace(/[.*+?^$&{}()|[\]\\]/g,"\\$&");

export function sourceNavigation(dialog,changed){
  const $=id=>dialog.querySelector("#code-"+id);
  const area=dialog.querySelector("textarea"), rail=$("gutter"), position=$("position");
  const bar=$("search"), line=$("line"), query=$("query"), hits=$("hits");
  let starts=[0],found=[],current=-1,frame=0,height=22,padding=14,last="",caretLine=0,layoutKey="";
  for(const [id,key] of [["find","search"],["prev","up"],["next","down"],["close","close"]]){
    $(id).append(icon(key));
  }

  function lineOf(offset){
    let lo=0,hi=starts.length;
    while(lo+1<hi){
      const mid=lo+((hi-lo)>>1);
      if(starts[mid]<=offset)lo=mid;
      else hi=mid;
    }
    return lo;
  }
  function draw(){
    frame=0;
    if(!dialog.open)return;
    const begin=Math.max(0,Math.floor((area.scrollTop-padding)/height));
    const end=Math.min(starts.length,begin+Math.ceil(area.clientHeight/height)+3);
    const key=[begin,end,caretLine,height].join(":");
    if(layoutKey!==key){
      layoutKey=key;
      const lines=[];
      for(let i=begin;i<end;i++)lines.push(el("span",i===caretLine?"active":"",String(i+1)));
      rail.firstElementChild.replaceChildren(...lines);
    }
    rail.firstElementChild.style.transform="translateY("+(padding+begin*height-area.scrollTop)+"px)";
    area.style.backgroundPositionY=(padding+caretLine*height-area.scrollTop)+"px";
  }
  function schedule(){if(!frame)frame=requestAnimationFrame(draw);}
  function selection(){
    const a=area.selectionStart,b=area.selectionEnd;
    const point=area.selectionDirection==="backward"?a:b;
    caretLine=lineOf(point);
    const text="行 "+(caretLine+1)+"，列 "+(point-starts[caretLine]+1)+(a===b?"":" · 已选 "+(b-a));
    if(position.textContent!==text)position.textContent=text;
    changed();
    schedule();
  }
  function move(a,b){
    const index=lineOf(a);
    area.focus({preventScroll:true});
    area.setSelectionRange(a,b);
    const y=index*height+padding;
    if(y<area.scrollTop+height||y+height>area.scrollTop+area.clientHeight)
      area.scrollTop=Math.max(0,y-area.clientHeight*.33);
    if(a===starts[index]) area.scrollLeft=0;
    else if(area.scrollWidth>area.clientWidth){
      const probe=$("measure");
      probe.textContent=last.slice(starts[index],a);
      const x=probe.getBoundingClientRect().width;
      probe.textContent="";
      if(x<area.scrollLeft || x>area.scrollLeft+area.clientWidth-70)area.scrollLeft=Math.max(0,x-area.clientWidth*.3);
    }
    selection();
  }
  function showLine(n,whole=false){
    if(!Number.isInteger(n)||n<1||n>starts.length)return false;
    const start=starts[n-1];
    move(start,whole?(n===starts.length?last.length:starts[n]-1):start);
    return true;
  }
  function feedback(){
    hits.textContent=query.value?(found.length?(current+1)+" / "+found.length:"无匹配"):"";
    $("prev").disabled=$("next").disabled=!found.length;
  }
  function index(){
    found=[];
    current=-1;
    if(query.value){
      const re=new RegExp(escaped(query.value),"gi");
      let match;
      while((match=re.exec(last)))found.push(match.index);
      current=found.findIndex(offset=>offset>=area.selectionStart);
      if(current<0&&found.length)current=0;
    }
    feedback();
  }
  function find(delta){
    if(!found.length)return;
    const at=found[current];
    if(at===area.selectionStart&&area.selectionEnd===at+query.value.length)
      current=(current+delta+found.length)%found.length;
    else{
      const pos=found.findIndex(offset=>offset>=area.selectionStart);
      current=delta>0?Math.max(0,pos):pos>0?pos-1:found.length-1;
    }
    move(found[current],found[current]+query.value.length);
    feedback();
  }
  function close(){
    bar.hidden=true;
    area.focus({preventScroll:true});
    selection();
  }
  function open(go){
    if(area.disabled)return;
    bar.hidden=false;
    line.hidden=!go;
    for(const element of [query,hits,$("prev"),$("next")])element.hidden=go;
    if(go){
      line.placeholder="行号（1–"+starts.length+"）";
      line.value=String(caretLine+1);
      line.removeAttribute("aria-invalid");
      line.focus();line.select();
    }else{
      const selected=last.slice(area.selectionStart,area.selectionEnd);
      if(selected&&!selected.includes("\n")&&selected.length<=200)query.value=selected;
      index();query.focus();query.select();
    }
  }
  function sync(){
    last=area.value;
    starts=[0];
    for(let n=last.indexOf("\n");n!==-1;n=last.indexOf("\n",n+1))starts.push(n+1);
    const digits=Math.max(2,String(starts.length).length);
    const width=(digits+3)+"ch";
    if(rail.style.width!==width)rail.style.width=width;
    line.max=String(starts.length);
    if(!bar.hidden&&!query.hidden)index();
    selection();
  }
  function reset(){
    query.value="";
    bar.hidden=true;
    area.scrollTop=area.scrollLeft=0;
    area.setSelectionRange(0,0);
    sync();
  }
  const resize=new ResizeObserver(()=>{
    const style=getComputedStyle(area);
    height=parseFloat(style.lineHeight);
    padding=parseFloat(style.paddingTop);
    schedule();
  });
  resize.observe(area);
  dialog.addEventListener("close",()=>{resize.disconnect();cancelAnimationFrame(frame);},{once:true});
  area.addEventListener("scroll",schedule,{passive:true});
  for(const event of ["select","selectionchange","keyup","pointerup"])area.addEventListener(event,selection);
  area.addEventListener("input",sync);
  rail.onpointerdown=event=>{
    if(event.button!==0||area.disabled)return;
    event.preventDefault();
    showLine(Math.floor((event.clientY-rail.getBoundingClientRect().top+area.scrollTop-padding)/height)+1,true);
  };
  $("find").onclick=()=>open(false);
  position.onclick=()=>open(true);
  $("close").onclick=close;
  $("next").onclick=()=>find(1);
  $("prev").onclick=()=>find(-1);
  query.oninput=index;
  line.oninput=()=>line.removeAttribute("aria-invalid");
  dialog.addEventListener("keydown",event=>{
    if(event.defaultPrevented||event.isComposing||event.keyCode===229||event.altKey)return;
    const key=event.key.toLowerCase(),ctrl=event.ctrlKey||event.metaKey;
    if(ctrl&&!event.shiftKey&&["g","f"].includes(key)){
      event.preventDefault();open(key==="g");return;
    }
    if(key==="f3"){
      event.preventDefault();
      if(bar.hidden||query.hidden)open(false);
      else find(event.shiftKey?-1:1);
      return;
    }
    if(bar.hidden)return;
    if(key==="escape"){event.preventDefault();close();return;}
    if(key!=="enter" || ![query,line].includes(event.target))return;
    event.preventDefault();
    if(event.target===query)find(event.shiftKey?-1:1);
    else if(showLine(Number(line.value)))close();
    else line.setAttribute("aria-invalid","true");
  });
  return {reset,selection};
}
