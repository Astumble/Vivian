// 只在长对话中延后绘制离屏回复。先由引擎排版一次，再记录真实高度，避免按估值跳转。
export function historyLayout(host){
  const supported=CSS.supports("content-visibility","auto") && CSS.supports("contain-intrinsic-block-size","1px");
  if(!supported)return {sync(){},reset(){},measure(){}};
  const pending=new Set();
  let observed=new Set(),width=0,windowHeight=0,frame=0;

  function remember(row,height){
    if(!height)return;
    const value=height+"px";
    if(row.style.containIntrinsicBlockSize!==value){
      row.style.containIntrinsicBlockSize=value;
      row.classList.add("measured");
    }
  }

  // 代码块高度取决于窗口高度，正文折行取决于消息可用宽度。尺寸未变时复用上次测量。
  function measure(){
    if(!observed.size || !host.clientHeight)return;
    const reflow=width!==host.clientWidth || windowHeight!==innerHeight;
    if(!reflow && !pending.size)return;
    width=host.clientWidth;
    windowHeight=innerHeight;
    if(reflow)host.classList.remove("sized-history");
    const rows=reflow?[...observed]:[...pending].filter(row=>observed.has(row));
    pending.clear();
    const heights=rows.map(row=>row.getBoundingClientRect().height);
    rows.forEach((row,i)=>remember(row,heights[i]));
    host.classList.add("sized-history");
  }

  // 在下一帧才写入占位尺寸，不在 ResizeObserver 分发期间改变任何几何属性。
  const resize=new ResizeObserver(entries=>{
    for(const {target,borderBoxSize} of entries){
      const height=borderBoxSize[0].blockSize;
      if(height && height+"px"!==target.style.containIntrinsicBlockSize)pending.add(target);
    }
    if(pending.size && !frame)frame=requestAnimationFrame(()=>{frame=0;measure();});
  });
  function reset(){
    resize.disconnect();
    cancelAnimationFrame(frame);
    frame=0;
    pending.clear();
    observed.clear();
    host.classList.remove("sized-history");
    width=0;
  }
  function sync(){
    if(host.childElementCount<64){
      if(observed.size)reset();
      return;
    }
    const next=new Set(host.querySelectorAll(":scope > .chat-msg.agent"));
    for(const row of observed)if(!next.has(row))resize.unobserve(row);
    for(const row of next)if(!observed.has(row)){
      pending.add(row);
      resize.observe(row,{box:"border-box"});
    }
    observed=next;
    // 只追加提问时没有新回复需要占位。宽度和窗口变化由同一帧的 track 检查。
    if(pending.size)measure();
  }
  return {sync,reset,measure};
}
