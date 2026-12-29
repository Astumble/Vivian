import {el} from "./api.js";

// 只渲染本地文本，不加载消息中的 HTML、图片或外部资源。
function inline(parent,line){
  for(const token of line.split(/(\*\*[^*]+\*\*|`[^`]+`)/g)){
    if(token.startsWith("**")&&token.endsWith("**")&&token.length>4)parent.append(el("strong","",token.slice(2,-2)));
    else if(token.startsWith("`")&&token.endsWith("`")&&token.length>2)parent.append(el("code","",token.slice(1,-1)));
    else parent.append(token);
  }
}
export function messageText(message){
  if(message.role!=="agent" || message.text.length>80000)return el("pre","chat-text",message.text);
  const body=el("div","chat-text agent-text");
  let code=null,list=null;
  for(const line of message.text.split("\n")){
    if(line.startsWith("```")){
      if(code)code=null;
      else{code=el("pre","session-code");body.append(code);}
      list=null;
      continue;
    }
    if(code){code.append(line+"\n");continue;}
    const heading=line.match(/^(#{1,4})\s+(.+)/);
    const bullet=line.match(/^\s*[-*]\s+(.+)/);
    if(bullet){
      if(!list){list=el("ul");body.append(list);}
      const li=el("li");inline(li,bullet[1]);list.append(li);
      continue;
    }
    list=null;
    if(heading){
      const tag=el("h"+Math.min(4,heading[1].length+1));inline(tag,heading[2]);body.append(tag);
    }else{
      const text=el("div");inline(text,line||"\u00a0");body.append(text);
    }
  }
  return body;
}
