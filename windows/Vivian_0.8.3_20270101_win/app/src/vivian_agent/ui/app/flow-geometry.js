export const W = 228, H = 108;
export const clamp = (v, min, max) => Math.min(max, Math.max(min, v));

export function bounds(points) {
  const x = Math.min(...points.map(p => p.x)), y = Math.min(...points.map(p => p.y));
  const w = Math.max(...points.map(p => p.x + W * p.s)) - x;
  const h = Math.max(...points.map(p => p.y + H * p.s)) - y;
  return { x, y, w, h, cx: x + w/2, cy: y + h/2 };
}

export function overlaps(p, rect) {
  return p.x <= rect.x + rect.w && p.x + W*p.s >= rect.x &&
         p.y <= rect.y + rect.h && p.y + H*p.s >= rect.y;
}

// 工具条是固定像素宽度，节点随缩放变化。都投影到画布可视区域，避免逐个读取 DOM 尺寸。
export function toolbarPosition({width,height,w,h,view,nodes,selection,r,controls}){
  const margin=7,gap=12;
  const left=view.x+r.x*view.s,right=left+r.w*view.s;
  const top=view.y+r.y*view.s,bottom=top+r.h*view.s;
  const cx=(left+right-w)/2,cy=(top+bottom-h)/2;
  const candidates=[
    [cx,top-h-gap],[cx,bottom+gap],[right+gap,cy],[left-w-gap,cy],
    [cx,margin],[cx,height-h-margin],[margin,cy],[width-w-margin,cy],
    [margin,margin],[width-w-margin,margin],[margin,height-h-margin],[width-w-margin,height-h-margin]
  ];
  const obstacles=controls.filter(c=>c.w&&c.h).map(c=>({...c,priority:100}));
  for(const [id,p] of nodes){
    const scale=p.s*view.s, x=view.x+p.x*view.s,y=view.y+p.y*view.s;
    const w=W*scale,h=H*scale;
    if(x>width||y>height||x+w<0||y+h<0)continue;
    obstacles.push({x,y,w,h,priority:selection.has(id)?10:1});
  }
  let best,penalty=Infinity;
  for(const [a,b] of candidates){
    const x=Math.round(clamp(a,margin,width-w-margin));
    const y=Math.round(clamp(b,margin,height-h-margin));
    let cost=0;
    for(const cell of obstacles){
      const dx=Math.min(x+w,cell.x+cell.w+6)-Math.max(x,cell.x-6);
      const dy=Math.min(y+h,cell.y+cell.h+6)-Math.max(y,cell.y-6);
      if(dx>0&&dy>0)cost+=dx*dy*cell.priority;
      if(cost>=penalty)break;
    }
    if(!cost)return {x,y};
    if(cost<penalty){penalty=cost;best={x,y};}
  }
  return best;
}

export function scaleGroup(points, factor) {
  const { cx, cy } = bounds(points);
  const ratio = clamp(factor, Math.max(...points.map(p => .35/p.s)), Math.min(...points.map(p => 3/p.s)));
  for (const p of points) {
    p.x = cx + (p.x - cx) * ratio;
    p.y = cy + (p.y - cy) * ratio;
    p.s = clamp(p.s * ratio, .35, 3);
  }
}

// Connected notes follow the direction of flow. Fill unused rows for cycles and isolated notes.
export function arrange(nodes, ids, edges) {
  const pending = new Set(ids);
  const levels = new Map();
  while (pending.size) {
    let progress = false;
    for (const id of pending) {
      const incoming = edges.filter(e => e.to === id).map(e => e.from);
      if (incoming.some(key => pending.has(key))) continue;
      levels.set(id, Math.max(0, ...incoming.map(key => (levels.get(key) || 0) + 1)));
      pending.delete(id);
      progress = true;
    }
    if (!progress) {
      const id = pending.values().next().value;
      pending.delete(id);
      levels.set(id, 0);
    }
  }
  let free = 0;
  for (const [id, level] of levels) {
    if (nodes.has(id)) continue;
    const linked = edges.some(e => e.from === id || e.to === id);
    const column = linked ? level : free++ % Math.ceil(Math.sqrt(ids.length));
    const p = { x: column * 320, y: 0, s: 1 };
    while ([...nodes.values()].some(q => overlaps(q, { x:p.x-24, y:p.y-24, w:W+48, h:H+48 }))) p.y += 172;
    nodes.set(id, p);
  }
}

export const normals = { top:[0,-1], right:[1,0], bottom:[0,1], left:[-1,0] };

export function anchor(node, side) {
  const [u,v] = normals[side];
  return { x:node.x + W*node.s*(1+u)/2, y:node.y + H*node.s*(1+v)/2, u, v };
}

export function closestSide(node, point) {
  const x = point.x - node.x, y = point.y - node.y;
  const distances = [Math.abs(y), Math.abs(W*node.s-x), Math.abs(H*node.s-y), Math.abs(x)];
  const d = Math.min(...distances);
  return { side:Object.keys(normals)[distances.indexOf(d)], distance:d };
}

export function curve(start, end, both=false, lane=0) {
  const {x,y,u,v} = start;
  const {x:tx,y:ty,u:i=-u,v:k=-v} = end;
  const bend = clamp(Math.hypot(tx-x,ty-y)*.44, 16, 220);
  const arrow = (a,b,m,n) => "M"+(a+9*m-4*n)+" "+(b+9*n+4*m)+"L"+a+" "+b+
    "L"+(a+9*m+4*n)+" "+(b+9*n-4*m);
  const ox = Math.abs(tx-x)<Math.abs(ty-y) ? lane : 0, oy = ox ? 0 : lane;
  return "M"+x+" "+y+"C"+[x+bend*u+ox,y+bend*v+oy,tx+bend*i+ox,ty+bend*k+oy,tx,ty].join(" ")+
    arrow(tx,ty,i,k)+(both ? arrow(x,y,u,v) : "");
}

export function edgePath(a, b, both, fromSide, toSide, lane=0) {
  if (a === b) {
    const start = anchor(a,"right"), end = anchor(a,"top");
    const r = 95+Math.abs(lane)*1.5;
    return "M"+start.x+" "+start.y+"C"+[start.x+r,start.y,end.x,end.y-r*2,end.x,end.y].join(" ")+
      "m-5 -9l5 9l5 -9";
  }
  const dx = b.x + W*b.s/2 - (a.x + W*a.s/2);
  const dy = b.y + H*b.s/2 - (a.y + H*a.s/2);
  const vertical = Math.abs(dx) < W * (a.s+b.s)/2;
  const [from,to] = vertical ? (dy<0 ? ["top","bottom"] : ["bottom","top"]) :
    (dx<0 ? ["left","right"] : ["right","left"]);
  return curve(anchor(a,fromSide || from),anchor(b,toSide || to),both,lane);
}
