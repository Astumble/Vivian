// 只记本窗口内的位置和大小。节点内容、连线及其他文件操作不在画布撤销范围内。
export function layoutHistory(nodes){
  const past=[],future=[];
  let lastTime=0;
  function snapshot(ids){
    return [...ids].map(id=>[id,{...nodes.get(id)}]);
  }
  function record(before,series=""){
    if(!before.length)return;
    const after=snapshot(before.map(([id])=>id));
    const same=before.every(([,p],i)=>{
      const [,q]=after[i];
      return q.x===p.x && q.y===p.y && q.s===p.s;
    });
    if(same)return;
    const now=performance.now(),last=past.at(-1);
    if(series && series===last?.series && now-lastTime<440 && before.length===last.after.length &&
      before.every(([id],i)=>id===last.after[i][0])){
      last.after=after;
    }else{
      past.push({before,after,series});
      if(past.length>60)past.shift();
    }
    lastTime=now;
    future.length=0;
  }
  function step(redo=false){
    const source=redo?future:past;
    lastTime=0;
    while(source.length){
      const op=source.pop();
      const points=redo?op.after:op.before;
      if(points.some(([id])=>!nodes.has(id)))continue;
      for(const [id,p] of points)Object.assign(nodes.get(id),p);
      (redo?past:future).push(op);
      return points.map(([id])=>id);
    }
    return null;
  }
  return {snapshot,record,step};
}
