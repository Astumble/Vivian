(()=>{
'use strict';
const aqua='#57dfc6',gray='#99b0ca',rose='#fe91b7',gold='#fbc779',grid='#24374e',blue='#7c9bff';
const clamp=(x,min,max)=>Math.min(max,Math.max(min,x));
const n=v=>Number(v.toPrecision(5)).toString();
function scale(v){
 const dark=[20,36,59],hot=v<0?[248,103,163]:[64,234,200];
 return `rgb(${dark.map((x,i)=>Math.round(x+(hot[i]-x)*Math.sqrt(Math.abs(v)))).join(',')})`;
}
function draw(canvas,d){
 const w=canvas.clientWidth,h=canvas.clientHeight,r=Math.min(devicePixelRatio||1,2);
 if(!w||!h||!d)return;
 canvas.width=Math.round(w*r);canvas.height=Math.round(h*r);
 const c=canvas.getContext('2d');
 c.scale(r,r);c.font='12px "Segoe UI","Microsoft YaHei",sans-serif';
 function text(label,x,y,color=gray,align='left',max=w){c.textAlign=align;c.fillStyle=color;c.fillText(String(label),x,y,max)}
 function segment(x,y,X,Y,color=grid){c.strokeStyle=color;c.beginPath();c.moveTo(x,y);c.lineTo(X,Y);c.stroke()}
 function disk(x,y,r,color){c.fillStyle=color;c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.fill()}
 const a=d.values,labels=d.labels||[];
 if(d.kind==='heat'){
  const left=labels.length?43:32,top=7,right=w-9,bottom=h-23,rows=a.length,cols=a[0].length;
  const dx=(right-left)/cols,dy=(bottom-top)/rows;
  const max=Math.max(1e-10,...a.flat().map(Math.abs));
  for(let j=0;j<rows;j++)for(let i=0;i<cols;i++){
   const v=a[j][i];c.fillStyle=scale(v/max);
   c.fillRect(left+i*dx,top+j*dy,Math.max(dx-.7,1),Math.max(dy-.7,1));
   if(dx>42&&dy>18)text(v.toFixed(2),left+(i+.5)*dx,top+(j+.5)*dy+4,Math.abs(v/max)>.5?'#081529':'#e4f1ff','center',dx-4);
  }
  for(let j=0;j<rows;j+=Math.max(1,Math.ceil(16/dy))){
   text(labels[d.ri[j]]??d.ri[j],left-6,top+(j+.5)*dy+4,gray,'right',left-6);
  }
  const useTokens=labels.length===d.shape.at(-1);
  for(let i=0;i<cols;i+=Math.max(1,Math.ceil(28/dx))){
   text(useTokens?labels[d.ci[i]]:d.ci[i],left+(i+.5)*dx,h-5,gray,'center',28);
  }
  return (x,y)=>{
   const i=Math.floor((x-left)/dx),j=Math.floor((y-top)/dy);
   if(i<0||j<0||i>=cols||j>=rows)return '';
   return `行 ${d.ri[j]} ${labels[d.ri[j]]||''}   列 ${d.ci[i]} ${useTokens?labels[d.ci[i]]:''}\n数值  ${a[j][i]}`;
  };
 }
 if(d.kind==='bars'){
  const dy=h/a.length,left=Math.min(148,w*.35),right=w-60;
  const low=Math.min(0,...a),span=Math.max(.000001,Math.max(0,...a)-low);
  const map=v=>left+(right-left)*(v-low)/span;
  for(let i=0;i<a.length;i++){
   const y=dy*(i+.5);
   c.fillStyle='#1c3049';c.fillRect(left,y-dy*.21,right-left,dy*.42);
   c.fillStyle=a[i]>=0?aqua:rose;c.fillRect(Math.min(map(0),map(a[i])),y-dy*.21,Math.abs(map(a[i])-map(0)),dy*.42);
   if(dy>12||i%Math.ceil(14/dy)===0){
    const s=String(labels[i]??i);
    text(s.length>11?s.slice(0,10)+'…':s,0,y+4,'#b5c9df','left',left-8);
    text(n(a[i]),w-1,y+4,'#d0e3ef','right',54);
   }
  }
  return (x,y)=>{const i=clamp(Math.floor(y/dy),0,a.length-1);return `${labels[i]??i}  ${a[i]}`};
 }
 if(d.kind==='points'){
  const both=[...a,...(d.previous||[])];
  const rad=k=>Math.max(1e-10,...both.map(v=>Math.abs(v[k])));
  const sx=(w/2-22)/rad(0),sy=(h/2-18)/rad(1);
  const xy=q=>[w/2+q[0]*sx,h/2-q[1]*sy];
  segment(0,h/2,w,h/2);segment(w/2,0,w/2,h);
  const positions=a.map(xy);
  positions.forEach(([x,y],i)=>{
   let color=aqua;
   if(d.previous){
    const [u,v]=xy(d.previous[i]);
    if(Math.hypot(x-u,y-v)>.3){segment(u,v,x,y,rose);disk(u,v,2,gray);color=rose}
   }else if(i>0)segment(...positions[i-1],x,y,'#3d5c85');
   disk(x,y,3.2,color);
   if(a.length<33&&!d.previous)text(labels[i],x+5,y-4,'#bdcfe7');
  });
  return (x,y)=>{
   const dist=positions.map(([u,v])=>Math.hypot(x-u,y-v)),i=dist.indexOf(Math.min(...dist));
   return dist[i]<25?`${labels[i]}\n${a[i].join(' , ')}`:'';
  };
 }
 const top=10,left=53,right=w-9,bottom=h-23;
 let hi=Math.max(...a),lo=Math.min(...a);
 if(hi===lo){lo-=.01;hi+=.01}
 const X=i=>left+i/Math.max(1,a.length-1)*(right-left),Y=v=>bottom-(v-lo)/(hi-lo)*(bottom-top);
 for(let i=0;i<=3;i++){
  const v=lo+i*(hi-lo)/3, y=Y(v);segment(left,y,right,y);text(n(v),left-7,y+4,gray,'right',44);
 }
 if(lo<0&&hi>0)segment(left,Y(0),right,Y(0),'#4b6179');
 const ticks=Math.min(a.length,Math.max(2,Math.floor((right-left)/60)));
 for(let i=0;i<ticks;i++){
  const j=Math.round((a.length-1)*i/Math.max(ticks-1,1));
  text(labels[j]??j,X(j),h-5,gray,j===a.length-1?'right':'center',52);
 }
 const color=d.name.includes('梯度')?gold:d.name.includes('损失')?blue:aqua;
 c.beginPath();a.forEach((v,i)=>i?c.lineTo(X(i),Y(v)):c.moveTo(X(i),Y(v)));
 c.lineWidth=1.6;c.strokeStyle=color;c.lineJoin='round';c.stroke();
 if(a.length<48)a.forEach((v,i)=>disk(X(i),Y(v),2.6,color));
 const last=a.length-1;disk(X(last),Y(a[last]),3,gold);
 return (x,y)=>{const i=clamp(Math.round((x-left)/(right-left)*last),0,last);return `${labels[i]??'位置 '+i}   ${a[i]}`};
}
window.drawM01Panel=draw;
})();
