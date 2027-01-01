"use strict";
const embeddedLab=new URLSearchParams(location.search).has('embedded');
document.documentElement.classList.toggle('inspectorLab',embeddedLab);
const viz = (() => {
  const palette=embeddedLab?['#076aba','#7649a9','#ad5d12','#087a70','#ad365c','#5c7412']:
    ['#59ead4','#ad96ff','#ffae6a','#69bcff','#f871a2','#d4ee7a'];
  const scale=embeddedLab?['#f4f8fc','#cae3f8','#84b9e4','#3683be','#074981']:
    ['#151931','#483381','#bb448a','#ee8459','#ffe799'];
  const colors=scale.map(h=>[1,3,5].map(i=>parseInt(h.slice(i,i+2),16)));
  const heat=Array.from({length:256},(_,n)=>{
    const v=4*n/255,i=Math.min(3,Math.floor(v));
    return 'rgb('+colors[i].map((a,j)=>Math.round(a+(colors[i+1][j]-a)*(v-i))).join(',')+')';
  });
  function visible(x){return x===' '?'␣':x==='\n'?'↵':x==='\t'?'⇥':x}
  function ctx(el){
    const w=el.clientWidth,h=el.clientHeight;
    if(!w||!h)return null;
    const d=Math.min(devicePixelRatio||1,Math.sqrt(3145728/(w*h)));
    if(el.width!==Math.round(w*d)||el.height!==Math.round(h*d)){
      el.width=Math.round(w*d);el.height=Math.round(h*d)
    }
    const g=el.getContext('2d');g.setTransform(d,0,0,d,0,0);g.clearRect(0,0,w,h);
    return {g,w,h}
  }
  function label(g,t,x,y,col='#99b2cb',align='center',sz=11){
    g.fillStyle=embeddedLab?(['#68f3dd','#fff0cd','#ffc579','#ffdc83','#ffd295'].includes(col)?'#914615':'#40546a'):col;
    g.textAlign=align;g.textBaseline='middle';
    g.font=sz+'px Consolas,"Microsoft YaHei UI",monospace';g.fillText(t,x,y)
  }
  function line(g,a,b,c,width=1){
    g.strokeStyle=c;g.lineWidth=width;g.beginPath();g.moveTo(a[0],a[1]);g.lineTo(b[0],b[1]);g.stroke()
  }
  function dot(g,p,c,r=2){g.beginPath();g.fillStyle=c;g.arc(...p.slice(0,2),r,0,Math.PI*2);g.fill()}
  const ink=(v,lift)=>heat[Math.min(255,Math.round(255*(lift?Math.sqrt(v):v)))];
  function cells(g,rows,x,y,s,lift){
    const gap=s>8?.42:0;
    g.fillStyle=embeddedLab?'#e5ebf1':'#090f19';g.fillRect(x,y,rows.length*s,rows.length*s);
    rows.forEach((row,i)=>row.forEach((v,j)=>{
      if(v!=null&&v>0){g.fillStyle=ink(v,lift);g.fillRect(x+j*s,y+i*s,s-gap,s-gap)}
    }));
  }
  function thumbnail(el,rows,lift){
    const d=Math.max(1,Math.ceil(70/rows.length)); el.width=el.height=rows.length*d;
    cells(el.getContext('2d'),rows,0,0,d,lift)
  }
  function matrix(el,f,s){
    const box=ctx(el);if(!box)return;
    const {g,w,h}=box,n=f.tokens.length,layer=f.attention[s.layer],rows=layer[s.head];
    const size=Math.min(h-23,w-35)/n,x=(w-n*size+19)/2,y=(h-n*size-21)/2+1;
    const skip=Math.max(1,Math.ceil(11/size)),c=s.token;
    if(s.links){
      const k=(h-8)/n;
      const stride=Math.max(1,Math.ceil(n/40));
      const active=[...s.heads];
      for(const head of active){
        layer[head].forEach((row,i)=>{
          if(i!==c&&i%stride)return;
          const a=i===c?1:.13;g.strokeStyle=palette[head%palette.length];
          row.forEach((v,j)=>{
            if(v==null||v<.006)return;
            g.globalAlpha=a*Math.min(1,.1+Math.sqrt(v)*1.8);
            g.lineWidth=i===c?1+4*v:.55;
            const cy=4+(i+.5)*k,dy=4+(j+.5)*k;
            g.beginPath();g.moveTo(55,cy);g.bezierCurveTo(w*.44,cy,w*.56,dy,w-55,dy);g.stroke()
          })
        });
      }
      g.globalAlpha=1;
      f.tokens.forEach((t,i)=>{
        if(i%Math.ceil(11/k)&&i!==c)return;
        const z=i===c?'#68f3dd':'#96b4c8',pos=4+(i+.5)*k;
        label(g,(i+1)+' '+visible(t).slice(0,3),48,pos,z,'right',10);
        label(g,visible(t).slice(0,3)+' '+(i+1),w-48,pos,z,'left',10)
      });
      return {x:0,y:4,size:k,links:true}
    }
    cells(g,rows,x,y,size,s.boost);
    f.tokens.forEach((t,i)=>{
      if(i%skip&&i!==c)return;
      const z=i===c?'#fff0cd':'#8198af';
      label(g,visible(t).slice(0,3),x-6,y+(i+.5)*size,z,'right',10);
      label(g,visible(t).slice(0,f.field?2:1),x+(i+.5)*size,y+size*n+11,z,'center',10)
    });
    g.lineWidth=1;g.strokeStyle=embeddedLab?'#af5008':'#fac575';g.strokeRect(x,y+c*size,size*n,size);
    if(s.key!=null){g.strokeStyle=embeddedLab?'#903469':'#72eee2';g.strokeRect(x+s.key*size,y+c*size,size,size)}
    return {x,y,size}
  }

  function stack(el,f,s){
    const box=ctx(el);if(!box)return;
    const {g,w,h}=box,n=f.tokens.length,l=f.attention.length;
    const aw=w*.69, ah=h*.67, c=Math.cos(s.yaw),d=Math.sin(s.yaw);
    const pt=(u,v,z=0)=>{
      const X=(u-.5)*c+z*d,Z=(u-.5)*d-z*c,r=s.zoom/(1+Z*.46);
      return [w*.545+X*aw*r,h*.493+((v/l-.5)*ah+Z*h*s.pitch)*r];
    };
    const pts=Array.from({length:l+1},(_,k)=>Array.from({length:n},(_,i)=>pt((i+.5)/n,k)));
    const pos=(i,k,z=0)=>z?pt((i+.5)/n,k,z):pts[k][i];
    const stride=Math.max(1,Math.ceil(l/18));
    for(let k=0;k<=l;k++){
      const a=pt(0,k),b=pt(1,k),x=pt(1,k,.082),y=pt(0,k,.082);
      const selected=k===s.layer+1;
      g.fillStyle=selected?'#fbb96b17':'#79c9ef0a';g.beginPath();g.moveTo(...a);
      g.lineTo(...b);g.lineTo(...x);g.lineTo(...y);g.closePath();g.fill();
      const col=embeddedLab?(selected?'#a75316':'#467498'):(selected?'#ffc579':'#77b4cf');
      line(g,a,b,col+'bb',1.05);line(g,b,x,col+'7a');line(g,y,x,col+'50');line(g,a,y,col+'7a');
      if(!k||k%stride===0||selected)label(g,k?'L '+String(k).padStart(2,'0'):'嵌入',a[0]-8,a[1],col,'right',11);
      g.strokeStyle=col+'45';g.lineWidth=.6;g.beginPath();
      for(let t=0;t<n;t+=Math.max(1,Math.ceil(n/64))){
        g.moveTo(...pos(t,k));g.lineTo(...pos(t,k,.08))
      }
      g.stroke();
      if(k===0)continue;
      const head=f.attention[k-1][s.head];
      const sample=Math.max(1,Math.ceil(n/48),Math.ceil(n*l/700));
      g.strokeStyle=embeddedLab?col:selected?'#ffc879':'#83d5ff';
      // 将背景线按亮度合批。当前查询词元单独按原始强度绘制。
      const bands=Array.from({length:16},()=>[]);
      for(let i=0;i<n;i++){
        if(i%sample||i===s.token)continue;
        const a=pos(i,k);
        for(let j=0;j<n;j++){
          const val=head[i][j];
          if(!val||val<.003||(j%sample&&n>60))continue;
          const b=pos(j,k-1);
          bands[Math.min(15,Math.floor((s.boost?Math.sqrt(val):val)*17))].push(a[0],a[1],b[0],b[1])
        }
      }
      g.lineWidth=.77;
      bands.forEach((v,idx)=>{
        if(!v.length)return;
        g.globalAlpha=(idx+.5)/17;g.beginPath();
        for(let j=0;j<v.length;j+=4){g.moveTo(v[j],v[j+1]);g.lineTo(v[j+2],v[j+3])}
        g.stroke()
      });
      const query=pos(s.token,k);
      head[s.token].forEach((v,j)=>{
        if(!v)return;
        g.globalAlpha=Math.min(.91,(s.boost?Math.sqrt(v):v)*2.6);
        g.lineWidth=1.55;g.beginPath();g.moveTo(...query);g.lineTo(...pos(j,k-1));g.stroke()
      });
      g.globalAlpha=1;
    }
    for(let k=0;k<=l;k++)dot(g,pos(s.token,k),embeddedLab?'#b05012':'#fff1b2',2.4);
    f.tokens.forEach((v,i)=>{
      if(i%Math.max(1,Math.ceil(n*14/(w*.65)))&&s.token!==i)return;
      const a=pos(i,l);label(g,visible(v).slice(0,f.field?2:1),a[0],a[1]+14,i===s.token?'#ffdc83':'#a4bbcd')
    })
  }
  function hidden(el,f,s){
    const box=ctx(el);if(!box)return;
    const {g,w,h}=box;
    if(!f.hidden.length)return label(g,'未采集隐藏状态 · 需要 hidden 字段',w/2,h/2);
    const pts=f.hidden.flat(),xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1]);
    const a=Math.min(...xs),b=Math.max(...xs),c=Math.min(...ys),d=Math.max(...ys);
    const scale=Math.min((w-60)/(b-a||1),(h-40)/(d-c||1));
    const to=p=>[w/2+scale*(p[0]-(a+b)/2),h/2-scale*(p[1]-(c+d)/2)];
    const grid=embeddedLab?'#e5ebf1':'#22364e66';
    for(let i=1;i<6;i++){line(g,[0,h*i/6],[w,h*i/6],grid);line(g,[w*i/6,0],[w*i/6,h],grid)}
    const offset=f.hidden.length-f.attention.length;
    for(const active of [false,true]){
      for(let t=0;t<f.tokens.length;t++){
        if((t===s.token)!==active)continue;
        const path=f.hidden.map(l=>to(l[t]));
        path.forEach((p,k)=>{
          if(k)line(g,path[k-1],p,active?(embeddedLab?'#ad5815':'#ffbf79'):'#659db447',active?1.8:1);
          dot(g,p,active?(embeddedLab?'#ad5815':'#ffcf90'):k===s.layer+offset?palette[0]:'#7ca4c160',active?3.3:1.8);
        });
        if(active){
          const p=path[s.layer+offset];dot(g,p,'#ff9956',5);
          label(g,visible(f.tokens[t]).slice(0,6)+' · L'+(s.layer+1),Math.max(35,Math.min(w-35,p[0])),p[1]-11,'#ffd295')
        }
      }
    }
  }
  function chart(el,metrics,series,breakGaps=false){
    const box=ctx(el);if(!box)return;
    const {g,w,h}=box;
    const values=metrics.flatMap(m=>series.map(([k])=>m[k])).filter(Number.isFinite);
    if(!values.length)return label(g,'未采集这项指标',w/2,h/2);
    const mx=Math.max(.00001,...values)*1.06, end=Math.max(1,...metrics.map(m=>m.step));
    const x=t=>48+(w-65)*t/end,y=t=>h-23-(h-38)*t/mx;
    for(let i=0;i<=4;i++){
      const v=i*mx/4;line(g,[48,y(v)],[w-17,y(v)],embeddedLab?'#dce1e6':'#223349');
      label(g,v.toFixed(mx<1?3:2),42,y(v),'#889eb6','right');
      label(g,String(Math.round(i*end/4)),x(i*end/4),h-8)
    }
    const lines={train_loss:'#087970',val_loss:'#7542ac',grad:'#ad5712',clip:'#65717c',delta:'#146ab4'};
    for(const [k,original] of series){
      const col=embeddedLab?(lines[k]||original):original;
      let last;
      for(const m of metrics){
        if(!Number.isFinite(m[k])){
          if(breakGaps)last=null;
          continue
        }
        const p=[x(m.step),y(m[k])];if(last)line(g,last,p,col,1.9);
        dot(g,p,col,1.75);last=p;
      }
      if(last)dot(g,last,col,3.6)
    }
  }
  return {visible,stack,matrix,hidden,chart,thumbnail,palette}
})();
