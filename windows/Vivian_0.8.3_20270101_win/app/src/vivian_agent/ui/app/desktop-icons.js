import {el} from "./api.js";

const paths={
  microphone:"M9 6a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0zM5 11v1a7 7 0 0 0 14 0v-1M12 19v3m-3 0h6",
  wave:"M3 10v4m4.5-8v12M12 3v18m4.5-14v10m4.5-7v4",
  face:"M3 8V5a2 2 0 0 1 2-2h3m8 0h3a2 2 0 0 1 2 2v3m0 8v3a2 2 0 0 1-2 2h-3m-8 0H5a2 2 0 0 1-2-2v-3m5-7v1.8m8-1.8v1.8M12 9v4h-1m-2.5 2.5a5.4 5.4 0 0 0 7 0",
  stop:"M7 5h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z",
  refresh:"M20 9a8.5 8.5 0 1 0-.45 7M20 3v6h-6",
  book:"M12 6C9 4 6 3 2 4v15c4-1 7 0 10 2 3-2 6-3 10-2V4c-4-1-7 0-10 2Zm0 0v15",
  arrow:"M12 20V4m-7 7 7-7 7 7",
  open:"M7 17 17 7M7 7h10v10",
  popout:"M14 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8M11 13l9-9m-4 0h4v4",
  trash:"M4 6h16M9 6V4h6v2m3 0-1 13q0 1-1 1H8q-1 0-1-1L6 6m4 4 .3 6.5M14 10l-.3 6.5",
  export:"M12 15V3M7 8l5-5 5 5M4 13v5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5",
  tasks:"m4 6 1.6 1.6L9.2 4M13 6h7M4 13l1.6 1.6L9.2 11M13 13h7M4 20h16",
  discussion:"M5 15H3V4h14v4m-2 11h-5V9h11v10h-2v2l-4-2m-7-4H6l-1 2v-2",
  copy:"M8 10a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-9a2 2 0 0 1-2-2zM15 5V4a1 1 0 0 0-1-1H5a2 2 0 0 0-2 2v9a1 1 0 0 0 1 1h1",
  nodes:"M8 6h8m-9 3v6m10-6v6M7 3a3 3 0 1 0 .01 0M17 3a3 3 0 1 0 .01 0M7 15a3 3 0 1 0 .01 0M17 15a3 3 0 1 0 .01 0",
  fit:"M4 9V4h5m6 0h5v5m0 6v5h-5M9 20H4v-5M9 9h6v6H9z",
  up:"M6 15l6-6 6 6", close:"M6 6l12 12M18 6L6 18",
  folderPlus:"M3 18V5a1 1 0 0 1 1-1h5l3 3h8a1 1 0 0 1 1 1v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM9 13h6m-3-3v6",
  script:"M8 7l-5 5 5 5m8-10 5 5-5 5M14 4l-4 16",
  chat:"M13 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8 M10 14l1-4 8-8 3 3-8 8-4 1z",
  notes:"M7 4h10a4 4 0 0 1 4 4v6a4 4 0 0 1-4 4H9l-5 3 .8-4A4 4 0 0 1 3 14V8a4 4 0 0 1 4-4zM8 9h8m-8 4h5",
  flow:"M5 3h4a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm10 11h4a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2ZM7 10v4a3 3 0 0 0 3 3h3M11 6h3a3 3 0 0 1 3 3v5",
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
