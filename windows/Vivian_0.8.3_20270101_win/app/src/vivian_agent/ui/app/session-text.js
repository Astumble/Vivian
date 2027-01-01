import {el,toast} from "./api.js";
import {icon} from "./desktop-icons.js";
import {renderCode} from "./code-colors.js";

// 只在主动点击时写入原文。按钮文本由 CSS 呈现，查找消息时不包含控件或语言标识。
export function copyButton(text,label){
  const button=el("button","copy-text");
  button.type="button";
  button.title=label;
  button.setAttribute("aria-label",label);
  button.append(icon("copy"));
  let timer=0;
  button.onclick=async()=>{
    try{
      await navigator.clipboard.writeText(text);
      clearTimeout(timer);
      button.replaceChildren(icon("check"));
      button.setAttribute("aria-label","已复制");
      button.classList.add("copied");
      timer=setTimeout(()=>{
        button.replaceChildren(icon("copy"));
        button.classList.remove("copied");
        button.setAttribute("aria-label",label);
      },1600);
    }catch{toast("复制失败，请选中文本后按 Ctrl+C","warn");}
  };
  return button;
}

// 只创建固定标签并写入文本节点。模型输出的 HTML、链接、图片均不会触发请求。
function inline(parent,line){
  for(const token of line.split(/(\*\*[^*]+\*\*|\x60[^\x60]+\x60)/g)){
    if(token.startsWith("**")&&token.endsWith("**")&&token.length>4)parent.append(el("strong","",token.slice(2,-2)));
    else if(token.startsWith("\x60")&&token.endsWith("\x60")&&token.length>2)parent.append(el("code","",token.slice(1,-1)));
    else if(token)parent.append(token);
  }
  return parent;
}

function codePanel(language,lines){
  const block=el("div","code-panel");
  const head=el("div","code-panel-head");
  const value=lines.join("\n");
  const type=language.match(/^[a-z0-9_+#.-]{1,30}(?=\s|$)/i)?.[0] || "代码";
  head.dataset.language=type;
  head.append(copyButton(value,"复制代码"));
  const pre=el("pre","session-code");
  renderCode(pre,type,value);
  pre.setAttribute("aria-label",type);
  pre.tabIndex=0;
  block.append(head,pre);
  return block;
}

function cells(line){
  line=line.trim();
  if(!line.includes("|"))return [];
  const values=[];
  let code=false,cell="";
  for(let i=0;i<line.length;i++){
    const char=line[i];
    if(char==="\\" && line[i+1]==="|"){cell+="|";i++;continue;}
    if(char==="\x60")code=!code;
    if(!code && char==="|"){
      if(i)values.push(cell.trim());
      cell="";
    }else cell+=char;
  }
  if(cell || !line.endsWith("|"))values.push(cell.trim());
  return values;
}

function pipeTable(body,lines,start){
  const rule=cells(lines[start+1]);
  if(rule.length<2 || rule.length>64 || !rule.every(v=>/^:?-{3,}:?$/.test(v)))return start;
  const heading=cells(lines[start]);
  if(heading.length!==rule.length)return start;
  const table=el("table");
  const wrapper=el("div","table-scroll");
  wrapper.tabIndex=0;
  function append(section,data,kind){
    const row=el("tr");
    data.forEach((value,index)=>{
      const format=rule[index];
      const align=format.endsWith(":") ? (format.startsWith(":") ? "center" : "right") : "left";
      const cell=inline(el(kind),value);
      cell.style.textAlign=align;
      if(kind==="th")cell.scope="col";
      row.append(cell);
    });
    section.append(row);
  }
  append(table.createTHead(),heading,"th");
  const rows=table.createTBody();
  let end=start+1;
  while(end+1<lines.length){
    const data=cells(lines[end+1]);
    if(data.length!==rule.length)break;
    append(rows,data,"td");
    end++;
  }
  wrapper.append(table);
  body.append(wrapper);
  return end;
}

export function messageText(message){
  if(message.role!=="agent" || message.text.length>80000)return el("pre","chat-text",message.text);
  const lines=message.text.split(/\r?\n/);
  if(lines.length>3000)return el("pre","chat-text",message.text);
  const body=el("div","chat-text agent-text");
  let list=null,quote=null;
  for(let i=0;i<lines.length;i++){
    const line=lines[i];
    const mark=line.match(/^ {0,3}(\x60{3,}|~{3,})(.*)$/);
    if(mark){
      const code=[];
      while(++i<lines.length){
        const end=lines[i].trim();
        if(end.startsWith(mark[1]) && !end.split(mark[1][0]).join(""))break;
        code.push(lines[i]);
      }
      body.append(codePanel(mark[2].trim(),code));
      list=quote=null;
      continue;
    }
    const bullet=line.match(/^\s*(?:[-*+] |(\d{1,8})[.)] )\s*(.+)/);
    if(bullet){
      const type=bullet[1]?"ol":"ul";
      if(list?.localName!==type){
        list=el(type);
        if(bullet[1])list.start=Number(bullet[1]);
        body.append(list);
      }
      const check=bullet[2].match(/^\[([ xX])\]\s+(.*)/);
      if(check){
        const row=el("li","task-row"),marker=el("span","task-check");
        marker.setAttribute("role","checkbox");
        marker.setAttribute("aria-readonly","true");
        marker.setAttribute("aria-checked",String(check[1]!==" "));
        marker.setAttribute("aria-label",check[1]!==" "?"已完成":"未完成");
        if(check[1]!==" ")marker.append(icon("check"));
        row.append(marker,inline(el("span"),check[2]));
        list.append(row);
      }else list.append(inline(el("li"),bullet[2]));
      quote=null;
      continue;
    }
    list=null;
    if(line.startsWith(">")){
      if(!quote){quote=el("blockquote");body.append(quote);}
      quote.append(inline(el("div"),line.slice(1).trimStart()||"\u00a0"));
      continue;
    }
    quote=null;
    if(line.includes("|") && lines[i+1]?.includes("---")){
      const end=pipeTable(body,lines,i);
      if(end!==i){i=end;continue;}
    }
    const heading=line.match(/^(#{1,4})\s+(.+)/);
    if(heading)body.append(inline(el("h"+Math.min(4,heading[1].length+1)),heading[2]));
    else if(!line.trim())body.append(el("div","text-break","\u00a0"));
    else body.append(inline(el("div"),line));
  }
  return body;
}
