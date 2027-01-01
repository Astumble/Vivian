'use strict';
window.createInspectorPlots=function({fmt,when,names,units,colorOf}){
 const grid='#dce1e6',ink='#425162',blue='#225fd0';
 function canvas(c){
  const w=c.clientWidth,h=c.clientHeight,d=Math.min(devicePixelRatio||1,Math.sqrt(3145728/Math.max(1,w*h)));
  if(!w||!h)return null;
  if(c.width!==Math.round(w*d)||c.height!==Math.round(h*d)){c.width=Math.round(w*d);c.height=Math.round(h*d)}
  const g=c.getContext('2d');
  g.setTransform(d,0,0,d,0,0);g.clearRect(0,0,w,h);
  g.font='11px "Segoe UI","Microsoft YaHei UI"';g.textBaseline='middle';
  const label=(v,x,y,align='left',color=ink,limit=w)=>{
   g.textAlign=align;g.fillStyle=color;g.fillText(v,x,y,Math.max(1,limit))
  };
  const stroke=(x1,y1,x2,y2,color=grid)=>{
   g.strokeStyle=color;g.beginPath();
   g.moveTo(Math.floor(x1)+.5,Math.floor(y1)+.5);
   g.lineTo(Math.floor(x2)+.5,Math.floor(y2)+.5);
   g.stroke();
  };
  return {g,w,h,label,stroke};
 }
 function frame(c,range,widths=[range.inset??9,10]){
  const plot=canvas(c);if(!plot)return null;
  const {w}=plot,[l,right]=widths;
  const start=range.start,end=range.end,span=Math.max(1,end-start);
  const size=Math.max(1,w-l-right);
  return {...plot,start,end,l,r:l+size,span,hits:[],clusters:[],
   x:t=>l+size*(t-start)/span,t:x=>start+Math.min(1,Math.max(0,(x-l)/size))*span};
 }
 function ticks(plot,bottom,axisOnly=false){
  const {span,l,r,x,start,end,stroke,label}=plot;
  const duration=ms=>fmt(+(span<2000?ms:ms/1000).toFixed(4));
  const tip=duration(end-start)+(span<2000?' ms':' s');
  const raw=span/Math.max(2,Math.floor((r-l)/69)),base=10**Math.floor(Math.log10(raw));
  const step=[1,2,5,10].find(a=>a*base>=raw)*base;
  stroke(l,bottom,r,bottom,'#a3a8ae');
  for(let n=0;n<=Math.ceil(span/step)*5;n++){
   const px=x(start+n*step/5);
   if(px>r+.1)break;
   if(!axisOnly&&n%5===0)stroke(px,3,px,bottom,'#e5e7ea');
   stroke(px,bottom,px,bottom+(n%5===0?5:3),'#858b90');
   if(n%5===0&&px<r-12-tip.length*6)label(duration(n*step/5),px,bottom+12,n?'center':'left');
  }
  label(tip,r,bottom+12,'right');
 }
 function overlay(plot,range,bottom){
  const {x,l,r,g,stroke}=plot;
  if(range.brush){
   const a=Math.max(l,x(range.brush[0])),b=Math.min(r,x(range.brush[1]));
   if(a<=b){
    g.fillStyle='#347ecc23';g.fillRect(a,0,b-a,bottom);
    stroke(a,0,a,bottom,'#2563a9');stroke(b,0,b,bottom,'#2563a9');
   }
  }
  if(range.marker!=null){
   const px=x(range.marker);
   if(px>=l&&px<=r){
    g.setLineDash([4,2]);stroke(px,0,px,bottom,'#085ba9');g.setLineDash([]);
    g.fillStyle='#085ba9';g.beginPath();g.moveTo(px-4,0);g.lineTo(px+4,0);g.lineTo(px,6);g.fill()
   }
  }
 }
 const streamId=row=>[row.source,row.pid,row.run,row.link].join('/');
 const trainingMetrics=new Set(['loss','grad','progress','steps','delta']);
 function seriesLine(plot,rows,field,top,bottom,color,showValue=false){
  if(rows.length===0)return;
  const {x,g,label}=plot;
  let hi=-Infinity,lo=Infinity;
  for(const r of rows){const v=r.values[field];hi=Math.max(hi,v);lo=Math.min(lo,v)}
  const base=Math.min(0,lo),ceiling=Math.max(0,hi),scale=(bottom-top)/(ceiling-base||1);
  g.beginPath();
  const paths=new Map(),training=trainingMetrics.has(field);
  for(const r of rows){
   const px=x(r.time),py=bottom-(r.values[field]-base)*scale;
   if(showValue&&r.channel)plot.hits.push([px,py,r]);
   const id=streamId(r),old=paths.get(id);
   const sameJob=old?.group===r.group&&(!training&&!r.values.opid&&!old?.opid||old?.opid===r.values.opid);
   if(old&&sameJob&&old.time<=r.time){
    g.moveTo(old.x,old.y);g.lineTo(px,py);
   }else if(old&&rows.length>=55){
    g.fillStyle=color;g.fillRect(old.x-1.5,old.y-1.5,3,3);
   }
   paths.set(id,{x:px,y:py,time:r.time,opid:r.values.opid,group:r.group});
  }
  g.strokeStyle=color;g.lineWidth=1.45;g.stroke();g.lineWidth=1;
  g.fillStyle=color;
  if(rows.length<55){
   for(const r of rows)g.fillRect(Math.round(x(r.time))-1.5,Math.round(bottom-(r.values[field]-base)*scale)-1.5,3,3)
  }else for(const point of paths.values())g.fillRect(point.x-2,point.y-2,4,4);
  if(showValue){
   label(fmt(+ceiling.toPrecision(4)),plot.l-6,top,'right',ink,plot.l-10);
   label(fmt(+base.toPrecision(4)),plot.l-6,bottom-3,'right',ink,plot.l-10);
  }
 }
 function raster(plot,entries,top,bottom,mini=false,scroll=0){
  const {x,g,stroke,l,r}=plot;
  // 在左侧图例收起时，利用纵轴标注模块，确保最末一行也能看见。
  const compact=!mini&&l>=50&&entries.length>1;
  if(compact){
   scroll=0;
   if(bottom-top<entries.length*12)entries=entries.filter(([,rows])=>rows.length);
  }
  const step=Math.max(mini||compact?0:18,(bottom-top)/Math.max(1,entries.length));
  const s=Math.max(1.4,Math.min(mini?2.1:3.3,step*.3));
  g.save();g.beginPath();g.rect(0,top,plot.w,bottom-top);g.clip();
  entries.forEach(([key,items],i)=>{
   const cy=top+step*(i+.5)-scroll;
   if(cy+s<top||cy-s>bottom)return;
   if(compact&&i%Math.max(1,Math.ceil(11/step))===0)plot.label(names[key],l-5,cy,'right',ink,l-8);
   stroke(l,cy,r,cy,mini?'#e1e1e1':'#d3d8de');
   // 像素间距不足时合并标记，保留每条事件的原始时间和选择入口。
   const groups=[];
   for(const row of items){
    const px=x(row.time);
    if(!mini)plot.hits.push([px,cy,row]);
    const prev=groups.at(-1);
    if(!mini&&prev&&px-prev.x<19)prev.rows.push(row);
    else groups.push({x:px,rows:[row]});
   }
   for(const group of groups){
    const n=group.rows.length,px=group.x;
    g.fillStyle=colorOf(key);g.beginPath();
    if(n===1){
     g.moveTo(px-s,cy);g.lineTo(px,cy-s*1.25);g.lineTo(px+s,cy);g.lineTo(px,cy+s*1.25);g.closePath();g.fill();
    }else{
     const h=Math.max(5,Math.min(14,step-2)),width=n>=100?24:16;
     const center=Math.max(l,Math.min(plot.w-width/2-1,(px+x(group.rows.at(-1).time))/2));
     plot.clusters.push({x:center,y:cy,w:width,h,rows:group.rows});
     g.roundRect(center-width/2,cy-h/2,width,h,h/2);g.fill();
     if(h>=10)plot.label(String(n),center,cy,'center','#fff',width-3);
    }
   }
  });
  g.restore();
 }
 function preview(c,entries,now){
  const plot=frame(c,{start:now-60000,end:now},[Math.min(69,c.clientWidth*.39),6]);if(!plot)return;
  const {w,h,stroke,label,l,r,x,g}=plot;
  const recent=entries.map(([k,rows])=>[k,rows.filter(r=>r.time>=plot.start&&r.time<=plot.end)]);
  const active=recent.filter(([,rows])=>rows.length);
  if(!active.length){
   for(let i=1;i<4;i++)stroke(0,i*h/4,w,i*h/4,'#eaeced');
   for(let i=1;i<6;i++)stroke(w*i/6,0,w*i/6,h,'#eaeced');
   label(entries.some(([,a])=>a.length)?'近 60 秒无新采样':'等待采样',w/2,h/2,'center','#697380');return;
  }
  // Events from heterogeneous modules do not share a scale. Bucket only by display pixel.
  const limit=Math.max(1,Math.floor(h/14)),slots=active.slice(0,limit);
  if(active.length>limit)slots[limit-1]=['more',active.slice(limit-1).flatMap(([,rows])=>rows)];
  const step=h/slots.length;
  slots.forEach(([key,events],i)=>{
   const y=(i+.5)*step;
   label(key==='more'?'其他 '+(active.length-limit+1):names[key],2,y,'left',ink,l-6);
   stroke(l,y,r,y,'#d9e2ea');
   const bins=new Map();
   for(const item of events){
    const px=Math.round(x(item.time)/4)*4;
    bins.set(px,(bins.get(px)||0)+1);
   }
   g.fillStyle=colorOf(key);
   for(const [px,n] of bins){
    const height=Math.min(step-2,6+3*Math.log2(n));
    g.fillRect(px-1.5,y-height/2,3,height)
   }
  });
 }
 function metric(key,rows){
  if(key==='llm')return '';
  const preferred={agent:'output',flow:'steps',vad:'score',cam:'score',predict:'grad'}[key];
  const fields=[...new Set(['loss',preferred,'ms','score','steps','updates','hits','count','grad','progress'].filter(Boolean))];
  // 优先画连续的实测序列，避免一条完成事件的总耗时盖住整轮训练。
  let single='';
  for(const field of fields){
   let n=0;
   for(const row of rows){
    if(!Number.isFinite(row.values[field])||field==='ms'&&row.phase==='start')continue;
    if(++n>1)return field;
    if(!single)single=field;
   }
  }
  return single;
 }
 // Keep the zero line fixed. Never connect two sources, a stop, a gap, or audio-only valence.
 function expression(c,rows,range,mini=false){
  const plot=frame(c,range,mini?[5,5]:[34,12]);if(!plot)return;
  const {g,h,l,r,x,label,stroke}=plot,top=mini?4:10,bottom=h-(mini?4:23);
  const y=v=>top+(1-v)*(bottom-top)/2;
  for(const v of (mini?[0]:[1,.5,0,-.5,-1])){
   stroke(l,y(v),r,y(v),v===0?'#98acbf':'#e6ecf2');
   if(!mini)label(String(v),l-6,y(v),'right');
  }
  if(!mini)ticks(plot,bottom);
  for(const [field,color] of [['arousal','#ad590e'],['valence','#1468b5']]){
   const prev=new Map();
   g.fillStyle=g.strokeStyle=color;g.lineWidth=mini?1.4:1.9;
   g.beginPath();
   for(const row of rows){
    const id=streamId(row),v=row.values[field];
    if(row.phase!=='update'||!Number.isFinite(v)||field==='valence'&&!(row.values.mask&5)){
     prev.delete(id);continue
    }
    const px=x(row.time),py=y(v),past=prev.get(id);
    if(past&&row.time-past.time<=3000&&row.time>=past.time){
     g.moveTo(past.px,past.py);g.lineTo(px,py);
    }
    g.fillRect(px-1.8,py-1.8,3.6,3.6);
    prev.set(id,{px,py,time:row.time});
    plot.hits.push([px,py,row])
   }
   g.stroke();g.lineWidth=1;
  }
  if(!mini){
   if(!plot.hits.length)label('等待有效的表达信号',(l+r)/2,(top+bottom)/2,'center');
   overlay(plot,range,bottom)
  }
  return plot
 }
 function line(c,rows,field,range,color){
  const plot=frame(c,range,[54,10]);if(!plot)return;
  const {h,w,l,r,label,stroke}=plot,top=10,bottom=h-23;
  for(let i=0;i<=4;i++){
   const y=bottom-(bottom-top)*i/4;stroke(l,y,r,y)
  }
  ticks(plot,bottom);
  const points=rows.filter(r=>Number.isFinite(r.values[field])&&(field!=='ms'||r.phase!=='start'));
  if(!points.length)label('此时间段内没有数值',w/2,h/2,'center');
  else seriesLine(plot,points,field,top,bottom-1,color,true);
  overlay(plot,range,bottom);
  return plot
 }
 function activity(c,items,range,scroll=0){
  const plot=frame(c,range);if(!plot)return;
  const bottom=plot.h-22;
  ticks(plot,bottom);
  raster(plot,items,0,bottom,false,scroll);
  if(!items.some(([,a])=>a.length))plot.label(range.empty||'此时间段内没有事件',plot.w/2,bottom/2,'center',ink,plot.w-14);
  overlay(plot,range,bottom);
  return plot;
 }
 function rate(c,items,range){
  // 先按秒分箱。长时间段合并整秒，避免空档生成无界的绘图数据。
  const width=Math.max(1000,Math.ceil((range.end-range.start)/600000)*1000);
  const count=Math.max(1,Math.ceil((range.end-range.start)/width));
  const bins=Array.from({length:count},(_,i)=>({
   time:Math.min(range.end,range.start+(i+.5)*width),values:{rate:0}
  }));
  for(const r of items){
   const i=Math.min(count-1,Math.floor((r.time-range.start)/width));
   bins[i].values.rate+=1000/width
  }
  const plot=line(c,items.length?bins:[],'rate',range,blue);
  if(plot)plot.binSeconds=width/1000;
  return plot
 }
 function ruler(c,range){
  const plot=frame(c,range);if(!plot)return;
  ticks(plot,7,true);overlay(plot,range,plot.h);
  return plot;
 }
 function nearest(plot,x,y,selected=null){
  for(const group of plot?.clusters||[]){
   if(Math.abs(x-group.x)<=group.w/2+2&&Math.abs(y-group.y)<=group.h/2+1){
    const i=group.rows.indexOf(selected);
    return group.rows[i<1?group.rows.length-1:i-1];
   }
  }
  let best=null,distance=8*8;
  for(const [px,py,item] of plot?.hits||[]){
   const d=(x-px)**2+(y-py)**2;
   if(d<=distance){best=item;distance=d}
  }
  return best;
 }
 function bars(c,data,percent=false){
  const plot=canvas(c);if(!plot)return;
  const {g,w,h,label}=plot;
  if(!data.length){label('暂无本轮数值',w/2,h/2,'center');return}
  const max=percent?1:Math.max(.00001,...data.flatMap(x=>[Math.abs(x[1]),Math.abs(x[2]||0)]));
  const step=h/data.length,x=Math.min(94,w*.32),width=Math.max(8,w-x-61),bar=Math.min(9,step*.52);
  if(step<14)g.font='10px "Segoe UI","Microsoft YaHei UI"';
  data.forEach(([name,value,extra,color],i)=>{
   const y=(i+.5)*step;
   label(name,3,y,'left',ink,x-7);g.fillStyle='#e9edf1';g.fillRect(x,y-bar/2,width,bar);
   g.fillStyle=value<0?'#d07431':color||blue;
   g.fillRect(x,y-bar/2,width*Math.min(1,Math.abs(value)/max),bar);
   if(Number.isFinite(extra)){g.fillStyle='#6a319e';g.fillRect(x+width*Math.abs(extra)/max-1,y-step*.34,2,step*.68)}
   label(percent?(value*100).toFixed(1)+'%':fmt(value),w-4,y,'right','#25344b',56)
  });
 }
 function projection(space,scaleLabel){
 let anchor=null,scene=null,camera=null,frame=0,plotted=[];
 function project(){
  frame=0;
  if(!scene||!space.isConnected||space.hidden)return;
  const {yaw,pitch,zoom}=camera;
  const plot=canvas(space);if(!plot)return;
  const {g,w,h,label}=plot,v=scene;
  let cx=w/2,cy=h/2,scale=1;
  const c=Math.cos(yaw),s=Math.sin(yaw),a=Math.sin(pitch),b=Math.cos(pitch);
  const radius=Math.max(.002,...v.scores.flatMap((_,i)=>['0','1'].map(t=>Math.hypot(v['x'+t][i],v['y'+t][i],v['z'+t][i]))));
  function point(x,y,z){
   const horizontal=c*x-s*z,depth=s*x+c*z;
   return [cx+horizontal*scale,cy-(b*y-a*depth)*scale,(a*y+b*depth)/radius]
  }
  function segment(p,q,color,width=1){
   g.beginPath();g.moveTo(p[0],p[1]);g.lineTo(q[0],q[1]);g.strokeStyle=color;g.lineWidth=width;g.stroke()
  }
  function dot(p,color,r){
   g.beginPath();g.arc(p[0],p[1],r,0,2*Math.PI);g.fillStyle=color;g.fill()
  }
  const bounds=v.scores.flatMap((_,i)=>['0','1'].map(t=>point(v['x'+t][i],v['y'+t][i],v['z'+t][i])));
  const xs=[0,...bounds.map(p=>p[0]-cx)],ys=[0,...bounds.map(p=>p[1]-cy)];
  const left=Math.min(...xs),right=Math.max(...xs),top=Math.min(...ys),bottom=Math.max(...ys);
  scale=zoom*Math.min((w-80)/Math.max(.001,right-left),(h-45)/Math.max(.001,bottom-top),h*1.4/radius);
  cx-=(left+right)*scale/2;cy-=(top+bottom)*scale/2;
  for(let i=0;i<3;i++){
   const axis=[0,0,0];axis[i]=Math.min(radius,h*.39/scale);
   const tip=point(...axis);segment(point(...axis.map(x=>-x)),tip,'#b9d1da');
   label('XYZ'[i],tip[0]+5,tip[1])
  }
  const nodes=v.scores.map((score,i)=>({i,p:point(v.x0[i],v.y0[i],v.z0[i]),q:point(v.x1[i],v.y1[i],v.z1[i])}));
  plotted=nodes;
  let changes=0;
  for(const {i,p,q} of nodes.sort((l,r)=>l.q[2]-r.q[2])){
   const moved=['x','y','z'].some(k=>v[k+1][i]!==v[k+0][i]);
   if(moved){
    changes++;dot(p,'#baa2ef',4);segment(p,q,'#7446b8',2);
    const t=Math.atan2(q[1]-p[1],q[0]-p[0]);
    if(Math.hypot(p[0]-q[0],p[1]-q[1])>10)for(const u of [t-.43,t+.43])
     segment(q,[q[0]-Math.cos(u)*9,q[1]-Math.sin(u)*9],'#8362bb',1.5)
   }
   dot(q,i<8?'#078474':'#76b5b8',3.8+1.3*q[2]);
  }
  const placed=[[cx+14,cy+12]];
  dot([cx,cy],'#e77332',5);label('查询',cx+14,cy+12,'center','#a94817');
  for(const {i,q} of nodes.filter(n=>n.i<8).sort((a,b)=>a.i-b.i)){
   for(const [dx,dy] of [[15,-7],[-15,-7],[15,9],[-15,9],[0,-20],[0,21],[28,0],[-28,0]]){
    const x=q[0]+dx,y=q[1]+dy;
    if(y<8||y>h-8||x<12||x>w-12||placed.some(([a,b])=>Math.abs(a-x)<25&&Math.abs(b-y)<15))continue;
    if(nodes.some(n=>Math.abs(n.q[0]-x)<12&&Math.abs(n.q[1]-y)<9))continue;
    placed.push([x,y]);segment(q,[x,y],'#bad4d2');label('#'+(i+1),x,y,'center','#08675e');break
   }
  }
  scaleLabel.textContent=nodes.length+' 个候选 · '+changes+' 个位移';
 }
 function rotate(){if(!frame)frame=requestAnimationFrame(project)}
 return {
  draw(data,view){scene=data;camera=view;project()},
  clear(){
   cancelAnimationFrame(frame);frame=0;anchor=scene=camera=null;plotted=[];
   space.title='';canvas(space);
  },
  down(e){
   anchor=[e.clientX,e.clientY,camera.yaw,camera.pitch];
   space.setPointerCapture(e.pointerId);
  },
  release(){anchor=null},
  move(e){
   if(!anchor){
    const hit=plotted.findLast(n=>Math.hypot(n.q[0]-e.offsetX,n.q[1]-e.offsetY)<8);
    space.title=hit?'候选 '+(hit.i+1)+' · 个人 '+fmt(scene.scores[hit.i])+(scene.base?.[hit.i]!=null?' · 基础 '+fmt(scene.base[hit.i]):''):'拖动旋转 · 滚轮缩放 · 双击复位';
    return;
   }
   camera.yaw=anchor[2]+(e.clientX-anchor[0])*.012;
   camera.pitch=Math.max(-1.52,Math.min(1.52,anchor[3]+(e.clientY-anchor[1])*.012));rotate()
  },
  wheel(e){camera.zoom=Math.max(.3,Math.min(8,camera.zoom*Math.exp(-e.deltaY*.001)));rotate()},
  reset(){Object.assign(camera,{yaw:.55,pitch:-.38,zoom:1});rotate()}
 }

 }
 return {line,expression,activity,rate,ruler,nearest,metric,bars,projection,preview}
};
