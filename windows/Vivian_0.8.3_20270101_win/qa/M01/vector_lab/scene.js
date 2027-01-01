"use strict";
class VectorScene {
  constructor(canvas, pick) {
    this.el=canvas; this.ctx=canvas.getContext('2d',{alpha:false}); this.pick=pick;
    this.layer='pos'; this.nodes=[]; this.drawn=[];
    this.home(); this.tip=document.querySelector('#tooltip');
    this.fx=document.createElement('canvas');
    this.fx.style.cssText='position:absolute;inset:0;width:100%;height:100%;pointer-events:none';
    this.el.style.willChange='auto';
    canvas.after(this.fx);this.overlay=this.fx.getContext('2d');
    this.switches=['grid','vectors','paths'].map(k=>document.getElementById(k));
    this.callback=t=>{this.queued=false;this.animate(t)};
    this.wake=()=>{
      clearTimeout(this.rest);
      if(!this.queued){this.queued=true;requestAnimationFrame(this.callback)}
    };
    this.idle=ms=>{this.rest=setTimeout(this.wake,ms)};
    this.rates=[];
    this.resize=new ResizeObserver(()=>this.fit()); this.resize.observe(canvas);
    canvas.onpointerdown=e=>{
      this.wake();
      canvas.setPointerCapture(e.pointerId);
      this.drag=[e.clientX,e.clientY,this.yaw,this.pitch]; this.tip.hidden=true;
    };
    canvas.onpointermove=e=>{
      this.wake();
      if(this.drag) {
        const [x,y,a,b]=this.drag;
        this.yaw=a+(e.clientX-x)*.008; this.pitch=Math.max(-1.55,Math.min(1.55,b+(e.clientY-y)*.008));
        canvas.style.cursor='grabbing'; return;
      }
      const hit=this.nearest(e);
      const same=this.hover===hit?.id;
      this.hover=hit?.id; canvas.style.cursor=hit?'pointer':'grab'; this.tip.hidden=!hit;
      if(hit) {
        if(!same){
          this.tip.textContent=this.frame.indexed||this.frame.space?hit.title+'\n'+hit.answer:hit.title+'\n'+hit.answer+'\n个人相似度 '+hit.cos.toFixed(4)+'   位移 '+hit.delta.toFixed(4);
          this.tipBox=[this.tip.offsetWidth,this.tip.offsetHeight];
        }
        const x=Math.max(8,Math.min(e.offsetX+16,this.w-this.tipBox[0]-10));
        const y=Math.max(8,Math.min(e.offsetY+12,this.h-this.tipBox[1]-10));
        this.tip.style.cssText='left:0;top:0;transform:translate('+x+'px,'+y+'px)';
      }
    };
    canvas.onpointerup=e=>{
      this.wake();
      const d=this.drag; this.drag=null; canvas.style.cursor='grab';
      if(d && Math.hypot(e.clientX-d[0],e.clientY-d[1])<5){
        const hit=this.nearest(e); if(hit)this.pick(hit.id);
      }
    };
    canvas.onpointercancel=()=>{this.drag=null;this.wake()};
    canvas.onpointerleave=()=>{this.hover=null;this.tip.hidden=true;this.wake()};
    canvas.onwheel=e=>{e.preventDefault(); this.zoomBy(Math.exp(-e.deltaY*.001))};
    canvas.ondblclick=()=>this.home();
    this.switches.forEach(box=>box.addEventListener('change',this.wake));
    this.wake();
  }
  home(){this.yaw=-.8;this.pitch=.32;this.zoom=1;this.focus=false;this.wake?.()}
  focusHits(){
    if(!this.frame?.target[this.layer])return;
    this.focus=!this.focus;
    this.zoom=1;
    if(this.focus){
      const q=this.frame.target[this.layer];
      const span=Math.max(.04,...this.nodes.filter(n=>this.byRank.has(n.id))
        .map(n=>Math.hypot(...n[this.layer].map((x,i)=>x-q[i]))));
      this.zoom=Math.max(.6,Math.min(5,.83*this.radius/span));
    }
  }
  zoomBy(f){this.zoom=Math.max(.42,Math.min(5,this.zoom*f));this.wake()}
  nearest(e){
    let best, d=16;
    for(const [n,p] of this.drawn){
      const r=Math.hypot(p[0]-e.offsetX,p[1]-e.offsetY);
      if(r<d){d=r;best=n}
    }
    return best;
  }
  fit(){
    const box=this.el.getBoundingClientRect();
    // Keep the backing store aligned with device pixels during drag. A smaller canvas
    // makes the Qt software compositor resample the entire layer on every pointer move.
    const ratio=window.devicePixelRatio||1;
    const d=Math.min(ratio,Math.sqrt(6291456/Math.max(1,box.width*box.height)));
    this.el.style.imageRendering=d<ratio?'pixelated':'auto';
    this.fx.style.imageRendering=this.el.style.imageRendering;
    this.w=box.width; this.h=box.height;
    this.el.width=Math.round(this.w*d);this.el.height=Math.round(this.h*d);this.ctx.setTransform(d,0,0,d,0,0);
    // 不透明画布调整尺寸后默认为黑色，第一帧到达前也要保持白底。
    if(embeddedLab){this.ctx.fillStyle='#fff';this.ctx.fillRect(0,0,this.w+1,this.h+1)}
    this.fx.width=this.el.width;this.fx.height=this.el.height;this.overlay.setTransform(d,0,0,d,0,0);
    this.cacheKey=null;
    this.wake();
  }
  set(frame){
    this.wake();
    this.frame=frame; this.nodes=frame.nodes;this.tip.hidden=true;this.hover=null;
    // 小样本新写入时同步更新视野。比较和撤销沿用同一坐标系与缩放。
    if(!this.extents||frame.field||frame.kind==='写入并检索'||frame.kind==='联动写入'){
      this.extents={};
      for(const layer of ['raw','pos']){
        this.extents[layer]=Math.max(.12,frame.target[layer]?Math.hypot(...frame.target[layer]):0,...this.nodes.filter(n=>n[layer]).map(n=>Math.hypot(...n[layer])));
      }
    }
    this.byRank=new Map(frame.hits.map(h=>[h.id,h.rank]));
    this.moving=new Set(this.nodes.filter(n=>n.delta>.00001).sort((a,b)=>b.delta-a.delta).slice(0,12).map(n=>n.id));
    this.textSizes=new Map();
    this.cacheKey=null;
    this.started=performance.now();
  }
  project(v){
    const x=v[0]-this.center[0],y=v[1]-this.center[1],z=v[2]-this.center[2];
    const a=x*this.cosa+z*this.sina,b=-x*this.sina+z*this.cosa;
    const depth=(b*this.cosb+y*this.sinb)/this.radius;
    const k=this.scale/(1-depth*.16);
    return [this.w*.5+a*k,this.h*.53-(y*this.cosb-b*this.sinb)*k,depth];
  }
  line(a,b,color,width=1,dash=[]){
    const g=this.ctx;
    g.strokeStyle=color; g.lineWidth=width;g.setLineDash(dash);g.beginPath();
    g.moveTo(a[0],a[1]);g.lineTo(b[0],b[1]);g.stroke();g.setLineDash([]);
  }
  ball(p,r,fill,stroke,width=1){
    const g=this.ctx;
    g.beginPath();g.arc(p[0],p[1],r,0,2*Math.PI);
    if(fill){g.fillStyle=fill;g.fill()}
    if(stroke){g.lineWidth=width;g.strokeStyle=stroke;g.stroke()}
  }
  arrow(a,b,col,width=1,offset=0,flow=0){
    let x=b[0]-a[0],y=b[1]-a[1],len=Math.hypot(x,y);
    if(len<offset+2)return;
    x/=len;y/=len;
    const end=[b[0]-offset*x,b[1]-offset*y],s=Math.min(8,(len-offset)*.42);
    this.line(a,end,col,width);
    for(const i of [-1,1])this.line(end,[end[0]-x*s+y*i*.46*s,end[1]-y*s-x*i*.46*s],col,width);
    if(flow)this.ball([a[0]+x*(len-offset)*flow,a[1]+y*(len-offset)*flow],2.2,'#adfff5');
  }
  label(text,x,y,fg,bg,font='12px "Microsoft YaHei UI"',pad=7){
    const g=this.ctx;g.font=font;const w=g.measureText(text).width+2*pad;
    x=Math.min(this.w-w-5,Math.max(5,x));
    if(bg){g.fillStyle=bg;g.beginPath();g.roundRect(x,y-11,w,22,5);g.fill()}
    g.fillStyle=fg;g.textAlign='left';g.textBaseline='middle';g.fillText(text,x+pad,y+.5);
  }
  axes(){
    const r=this.radius;
    const pt=(x,y,z)=>this.project([r*x,r*y,r*z]);
    for(let i=-8;i<=8;i++){
      let a=i/8;
      const col=i%4?'#6382a31d':'#7ba3c52f';
      this.line(pt(-1,-.56,a),pt(1,-.56,a),col);
      this.line(pt(a,-.56,-1),pt(a,-.56,1),col);
    }
    const o=pt(0,0,0);
    for(let i=0;i<3;i++){
      const v=[0,0,0];v[i]=1.05;
      const to=pt(...v);this.line(o,pt(...v.map(x=>-x)),'#89acc765',1,[4,5]);
      this.arrow(o,to,'#91b3d0a0',1.1);
      this.label('XYZ'[i],to[0]-10,to[1]-12,embeddedLab?'#4a6079':'#b0c9e3',null,'bold 13px Consolas');
      for(let k=-4;k<=4;k++) this.ball(pt(...v.map(x=>x*k/5)),1.3,'#819bb7a0');
    }
    if(!this.frame.space)this.ball(o,3,'#abc9e3');
  }
  animate(t){
    if(!this.frame||!this.w||document.hidden||this.suspended){
      this.idle(100);
      return;
    }
    // 解开 Qt 的低帧率限制后，用时间预算给输入和其他视图留出空隙。
    if(t<this.nextDue){this.idle(Math.max(1,this.nextDue-t));return}
    this.nextDue=t+15;
    this.last=t;
    const [grid,shifts,paths]=this.switches;
    const key=[this.yaw,this.pitch,this.zoom,this.focus,this.layer,this.selected,this.hover,
      grid.checked,shifts.checked,paths.checked].join('|');
    const moving=key!==this.cacheKey||t-this.started<750;
    if(moving){
      if(!this.inMotion)this.fx.hidden=true;
      this.inMotion=true;
      this.paint(t,grid.checked,shifts.checked,paths.checked);
      this.cacheKey=t-this.started<720?null:key;
    }else{
      if(this.inMotion){this.fx.hidden=!this.frame.target[this.layer];this.paint(t,grid.checked,shifts.checked,paths.checked)}
      this.inMotion=false;
    }
    // 待机时只有查询光环和路径光点在动。无查询时保留静态图，不重复清屏。
    if(moving || this.drag)this.wake();
    else this.idle(this.frame.target[this.layer]?48:90);
    if(!moving && !this.frame.target[this.layer]){
      if(this.rates.length){
        this.rates=[];
        const readout=document.getElementById('vectorFPS');
        if(readout)readout.textContent='静止';
      }
      return;
    }
    if(!moving && t<this.effectDue)return;
    this.effectDue=t+50;
    this.rates.push(t);
    if(t-this.rates[0]>=1000){
      const readout=document.getElementById('vectorFPS');
      if(readout)readout.textContent=Math.round((this.rates.length-1)*1000/(t-this.rates[0]))+' FPS';
      this.rates=[t];
    }
    const fx=moving?this.ctx:this.overlay;
    if(!moving)fx.clearRect(0,0,this.w,this.h);
    if(!this.frame.target[this.layer])return;
    const q=this.project(this.frame.target[this.layer]);
    const pulse=(t%2100)/2100;
    fx.strokeStyle='rgba(255,196,100,'+(.48*(1-pulse))+')';fx.lineWidth=1.4;
    fx.beginPath();fx.arc(q[0],q[1],17+pulse*16,0,Math.PI*2);fx.stroke();
    if(paths.checked){
      fx.fillStyle=embeddedLab?'#086e68':'#acffef';fx.beginPath();
      for(const [p,rank] of this.flow){
        const f=(t/1800+rank*.22)%1,x=p[0]+(q[0]-p[0])*f,y=p[1]+(q[1]-p[1])*f;
        fx.moveTo(x+2.3,y);fx.arc(x,y,2.3,0,Math.PI*2);
      }
      fx.fill();
    }
  }
  paint(t,grid,shifts,paths){
    const g=this.ctx, layer=this.layer, q=this.frame.target[layer];
    g.fillStyle=embeddedLab?'#ffffff':'#0e1d30';g.fillRect(0,0,this.w+1,this.h+1);
    this.center=this.focus?q:[0,0,0];
    this.radius=this.extents[layer];
    this.scale=Math.min(this.w*.42,this.h*.403)*this.zoom/this.radius;
    this.cosa=Math.cos(this.yaw);this.sina=Math.sin(this.yaw);
    this.cosb=Math.cos(this.pitch);this.sinb=Math.sin(this.pitch);
    const age=t-this.started, step=1-Math.pow(1-Math.min(1,age/720),3);
    const target=q?this.project(q):null;
    if(grid&&(target||this.nodes.length))this.axes();
    const showShift=layer==='pos' && shifts;
    const moving=this.moving;
    const points=this.nodes.map(n=>{
      let v=n[layer];
      if(layer==='pos' && step<1)v=v.map((x,i)=>n.prev[i]+step*(x-n.prev[i]));
      return [n,this.project(v)];
    }).sort((a,b)=>a[1][2]-b[1][2]);
    this.drawn=points;this.flow=[];
    if(this.frame.space&&paths){
      const previous=new Map(points.map(([n,p])=>[n.id,p]));
      for(const [n,p] of points){
        const from=previous.get(n.previous);
        if(from)this.line(from,p,n.current?'#2065ae9e':'#8da5c177',n.current?1.6:1);
      }
    }
    for(const [n,p] of points){
      const rank=this.byRank.get(n.id);
      if(!rank)continue;
      if(paths&&target){
        this.flow.push([p,rank]);
        this.arrow(p,target,embeddedLab?'#138579cb':rank===1?'#6efee7c9':'#54d9ced0',rank===1?2:1.2,15);
      }
    }
    if(showShift)for(const [n,p] of points){
      if(!moving.has(n.id)&&!(n.id===this.selected && n.delta>.00001))continue;
      const old=this.project(n.prev);
      this.ball(old,3.6,embeddedLab?'#fff':'#301a34',embeddedLab?'#b73370':'#ff90bcdf',1.35);
      this.arrow(old,p,embeddedLab?'#b73370':'#ff81b4',2.2,8);
    }
    for(const [n,p] of points){
      const rank=this.byRank.get(n.id),chosen=this.selected===n.id, hot=n.id===this.hover;
      const r=(rank?6.7:4.3)+p[2]*1.6+(chosen||hot?1:0);
      if(rank||chosen||hot||n.current){
        this.ball(p,r+5,rank?'#53efdd22':'#9aaeff22');
        this.ball(p,r,embeddedLab?(rank?'#08776c':'#1569b3'):rank?'#61ead6':'#a3c5fc','#cefff6',1.2);
        if(chosen||hot)this.ball(p,r+5,null,embeddedLab?'#125da2':'#edfaff',1.3);
      } else {
        const light=Math.round(67+p[2]*17);
        this.ball(p,r,'hsl(213 52% '+light+'%)');
      }
    }
    const used=target?[[target[0]-18,target[1]-42,70,60]]:[];
    for(const [n,p] of points){
      used.push([p[0]-7,p[1]-7,14,14]);
      if(showShift&&moving.has(n.id)){
        const old=this.project(n.prev);
        used.push([old[0]-5,old[1]-5,10,10]);
      }
    }
    const sorted=points.filter(([n])=>this.byRank.has(n.id)||n.id===this.selected);
    for(const [n,p] of sorted.sort(([a],[b])=>(this.byRank.get(a.id)||99)-(this.byRank.get(b.id)||99))){
      const rank=this.byRank.get(n.id);
      if(!rank&&this.selected!==n.id)continue;
      const title=n.title.length>13?n.title.slice(0,12)+'…':n.title;
      const text=(rank?'#'+rank+'  ':'')+title;
      g.font='12px "Microsoft YaHei UI"';
      if(!this.textSizes.has(text))this.textSizes.set(text,g.measureText(text).width+14);
      const w=this.textSizes.get(text);
      let x=p[0]+15,y=p[1],cost=Infinity;
      for(let step=0;step<12;step++){
        const left=p[0]+(step%2?-w-16:16);
        const top=p[1]+[0,-24,24,-48,48,-72,72,-96,96][Math.floor(step/2)];
        if(left<5||left+w>this.w-8||top<89||top>this.h-57)continue;
        let penalty=step;
        for(let j=0;j<used.length&&penalty<cost;j++){
          const box=used[j];
          if(left<box[0]+box[2]&&left+w>box[0]&&top-12<box[1]+box[3]&&top+12>box[1])penalty+=box[2]>16?100:7;
        }
        if(penalty<cost){cost=penalty;x=left;y=top}
        if(cost<=step+1)break;
      }
      used.push([x,y-12,w,24]);
      this.line(p,[x<p[0]?x+w:x,y],'#70b8c696',.8);
      if(embeddedLab)this.label(text,x,y,rank?'#07645c':'#155992','#ecf5fdf2');
      else this.label(text,x,y,rank?'#93fff2':'#c9ddff','#091a29f2');
    }
    if(!target)return;
    this.ball(target,13,'#ffbb4524',embeddedLab?'#ac5309':'#ffcb73',1.5);
    this.ball(target,6,embeddedLab?'#cb630e':'#ffcf75','#fff0cc',1);
    this.label(this.frame.targetName||(this.frame.indexed?'整轮':'查询'),target[0]-19,target[1]-31,embeddedLab?'#8c450d':'#ffdb98',embeddedLab?'#fff2d4':'#382c20ed');
  }
}
