import {el} from "./api.js";

const paths={
  folderPlus:"M3 18V5a1 1 0 0 1 1-1h5l3 3h8a1 1 0 0 1 1 1v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM9 13h6m-3-3v6",
  script:"M8 7l-5 5 5 5m8-10 5 5-5 5M14 4l-4 16",
  chat:"M13 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8 M10 14l1-4 8-8 3 3-8 8-4 1z",
  notes:"M4 4h16v13H9l-5 4z M8 9h8M8 13h4",
  flow:"M3 3h7v6H3zM14 15h7v6h-7zM6.5 9v9H14M10 6h7.5v9",
  hive:"M12 2l5 3v6l-5 3-5-3V5zM7 10l-5 3v6l5 3 5-3v-5m5-4 5 3v6l-5 3-5-3",
  folder:"M3 18V5a1 1 0 0 1 1-1h5l3 3h8a1 1 0 0 1 1 1v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
  files:"M6 3h8l5 5v13H6zM14 3v6h5M9 13h7m-7 4h5",
  plus:"M12 5v14M5 12h14", search:"M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0zM15 15l6 6",
  clock:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
  next:"M9 5l7 7-7 7", back:"M15 5l-7 7 7 7", down:"M6 9l6 6 6-6",
  settings:"M4 7h8m4 0h4M4 17h3m4 0h9M16 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M11 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  user:"M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21a8 7 0 0 1 16 0",
  help:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 3l-1 1v1m0 3h.01",
  login:"M14 4h6v16h-6M3 12h12m-4-4 4 4-4 4",
  style:"M3 17l13-14 5 5L7 21H3zM13 6l5 5",
  keyboard:"M2 5h20v14H2zM6 9h1m4 0h1m4 0h1M6 12h1m4 0h1m4 0h1M8 15h8",
  shield:"M12 2l8 3v6c0 6-6 10-8 11-2-1-8-5-8-11V5zM8 12l3 3 5-6",
  check:"M4 12l5 5L20 6"
};
export function icon(key){
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 24 24");
  svg.setAttribute("aria-hidden","true");
  svg.classList.add("vi");
  const path=document.createElementNS(svg.namespaceURI,"path");
  path.setAttribute("d",paths[key]);
  svg.append(path);
  return svg;
}
export function button(key,text,fn,cls="desk-item"){
  const b=el("button",cls);
  b.type="button";
  if(key)b.append(icon(key));
  if(text)b.append(el("span","desk-label",text));
  b.onclick=fn;
  return b;
}
export const $=id=>document.getElementById(id);
export const native=action=>window.prompt("Vivian.window",action)==="ok";
