  const check=(ok,message)=>{ if(!ok)throw Error(message); };
  const tick=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
  const id=[], port=one("#flow-viewport");
  const node=i=>one('.flow-node[data-id="'+id[i]+'"]');
  const rect=i=>node(i).getBoundingClientRect();
  const close=(a,b)=>Math.abs(a-b)<0.1;
  const layer=one("#flow-guides");
  const count=()=>layer.firstElementChild.getAttribute("d")?.match(/M/g)?.length||0;
  const key=(type,key)=>port.dispatchEvent(new KeyboardEvent(type,{key,bubbles:true}));
  const pointer=(target,type,x,y,altKey=false)=>target.dispatchEvent(new PointerEvent(type,{
    pointerId:7,clientX:x,clientY:y,button:0,buttons:type==="pointerup"?0:1,altKey,bubbles:true,cancelable:true
  }));
  function start(i) {
    const {x,y,width,height}=rect(i);
    pointer(node(i),"pointerdown",x+width/2,y+height/2);
    return (type,left,top,alt=false)=>pointer(port,type,left+width/2,top+height/2,alt);
  }
  if(!visible("#flow-viewport"))one('[data-view="flow"]').click();
  await wait(()=>visible("#flow-viewport") && layer);
  if(capture && one("#left-toggle").getAttribute("aria-expanded")==="true")one("#left-toggle").click();
  for (let i=1;i<=4;i++) {
    const response=await fetch("/api/v1/notes",{method:"POST",headers:{"content-type":"application/json"},
      body:JSON.stringify({kind:"note",title:String(i)})});
    id[i]=(await response.json()).data.note.meta.id;
  }
  window.__VA.refresh();
  await wait(()=>node(4)?.offsetWidth>0);
  one("#flow-percent").click();
  await tick();
  const box=port.getBoundingClientRect();
  const x=Math.round(box.x+(box.width-528)/2), y=Math.round(box.y+(box.height-432)/2);
  for (const [i,left,top] of [[1,x,y],[2,x+300,y],[3,x+300,y+324],[4,x+40,y+369]]) {
    start(i)("pointerup",left,top,true);
    await tick();
    check(close(rect(i).x,left)&&close(rect(i).y,top),"setup "+i);
  }
  const drag=start(4);
  drag("pointermove",x+40,y+328);
  await tick();
  check(count()===3 && close(rect(4).top,rect(3).top),"row");
  drag("pointermove",x-4,y+369);
  await tick();
  check(count()===3 && close(rect(4).x,rect(1).x),"column");
  drag("pointermove",x+4,y+328);
  await tick();
  check(count()===6 && close(rect(4).x,x) && close(rect(4).y,y+324),"both axes");
  check(getComputedStyle(layer).pointerEvents==="none","guides intercepted input");
  check(layer.lastElementChild.getAttribute("d").match(/M/g).length===15,"corner/centre dots");
  if(capture)await wait(()=>performance.now()>8000);
  key("keydown","Alt");
  await tick();
  check(!count() && close(rect(4).x,x+4),"free movement");
  key("keyup","Alt");
  await tick();
  check(count()===6 && close(rect(4).x,x),"resume snapping");
  drag("pointerup",x+4,y+328);
  await tick();
  check(!count() && close(rect(4).x,x) && close(rect(4).y,y+324),"release");
  const cross=start(3);
  cross("pointermove",x+189,y+220);
  await tick();
  check(count()===3 && close(rect(3).right,rect(2).x+114) && close(rect(3).bottom,rect(4).top),"mixed anchors");
  if(capture)await wait(()=>performance.now()>13000);
  key("keydown","Escape");
  await tick();
  check(!count() && close(rect(3).x,x+300) && close(rect(3).y,y+324),"escape");
  const {data}=await (await fetch("/api/v1/ui/flow-layout")).json();
  const saved=i=>data.nodes[id[i]];
  check(saved(4).x===saved(1).x && saved(4).y===saved(3).y && saved(3).x===saved(2).x,"saved layout");
  one("#flow-plus").click();
  await tick();
  const before=rect(3);
  const zoomDrag=start(3);
  zoomDrag("pointermove",before.x+15,before.y+5);
  await tick();
  check(count()===3 && close(rect(3).top,rect(4).top),"zoom");
  zoomDrag("pointercancel",before.x+15,before.y+5);
  await tick();
  check(!count() && close(rect(3).left,before.left),"pointercancel");
  node(3).dispatchEvent(new PointerEvent("pointerdown",{button:0,shiftKey:true,bubbles:true}));
  await tick();
  check(visible("#flow-group") && node(4).classList.contains("selected"),"select group");
  const origin=rect(4), groupDrag=start(4);
  groupDrag("pointermove",origin.x+4,origin.y+23);
  await tick();
  check(count()===2 && close(rect(4).left,rect(1).left) && close(rect(3).right,rect(2).right),"group bounds");
  check(close(rect(4).top,origin.top+23) && close(rect(3).top,rect(4).top),"group spacing");
  groupDrag("pointerup",origin.x+4,origin.y+23);
  await tick();
  check(!count() && !port.dataset.drag,"group release");
  check(!one("#flow-lines path"),"guides became connections");
