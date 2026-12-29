import {bounds} from "./flow-geometry.js";

const SNAP_PX = 6, EPSILON = 1e-7;

function anchors(points) {
  const {x,y,cx,cy,w,h} = bounds(points);
  return {x:[x,cx,x+w], y:[y,cy,y+h]};
}

// Pick the closest translation on each axis independently. For equal distances
// prefer matching like anchors (e.g. centre to centre), then the lower coordinate.
function nearest(axis, moving, fixed, delta, range) {
  let best = delta, distance = range, priority = Infinity;
  for (const target of fixed) {
    for (let i=0; i<3; i++) {
      for (let j=0; j<3; j++) {
        const shift = target[axis][j] - moving[axis][i];
        const d = Math.abs(shift-delta), rank = Math.abs(i-j);
        if (d > distance || (d === distance && (rank > priority || (rank === priority && shift >= best)))) continue;
        best = shift;
        distance = d;
        priority = rank;
      }
    }
  }
  return best;
}

// An edge contributes its two corners. A centre contributes just one dot.
function addMarks(marks, cross, index, offset) {
  if (index === 1) marks.add(cross[1]+offset);
  else {
    marks.add(cross[0]+offset);
    marks.add(cross[2]+offset);
  }
}

function collect(guides, axis, cross, moving, fixed, delta, offset) {
  for (let i=0; i<3; i++) {
    const at = moving[axis][i] + delta;
    const marks = new Set();
    for (const target of fixed) {
      for (let j=0; j<3; j++) {
        if (Math.abs(at-target[axis][j]) < EPSILON) addMarks(marks,target[cross],j,0);
      }
    }
    if (!marks.size) continue;
    addMarks(marks,moving[cross],i,offset);
    guides.push({axis,at,marks:[...marks].sort((a,b)=>a-b)});
  }
}

// Snapshot the selection once. Every movement is relative to pointer-down,
// so snapping never accumulates drift or changes the spacing within a group.
export function createAlignment(selection, others) {
  const moving = anchors(selection), fixed = others.map(node => anchors([node]));
  return (screenX,screenY,zoom=1,free=false) => {
    const guides = [];
    const x = screenX/zoom, y = screenY/zoom;
    if (free || !fixed.length) return {dx:x,dy:y,guides};
    const dx = nearest("x",moving,fixed,x,SNAP_PX/zoom);
    const dy = nearest("y",moving,fixed,y,SNAP_PX/zoom);
    collect(guides,"x","y",moving,fixed,dx,dy);
    collect(guides,"y","x",moving,fixed,dy,dx);
    return {dx,dy,guides};
  };
}

// The overlay uses screen coordinates so line weights and dots retain their
// size at every zoom level. Two paths avoid rebuilding SVG nodes on each frame.
export function drawGuides(svg, guides, view) {
  const segments = [], dots = new Set();
  for (const {axis,at,marks} of guides) {
    const points = marks.map(value => {
      const x = axis === "x" ? at : value, y = axis === "y" ? at : value;
      return (view.x+x*view.s)+" "+(view.y+y*view.s);
    });
    segments.push("M"+points[0]+"L"+points.at(-1));
    for (const point of points) dots.add("M"+point+"h0");
  }
  svg.firstElementChild.setAttribute("d",segments.join(""));
  svg.lastElementChild.setAttribute("d",[...dots].join(""));
}
