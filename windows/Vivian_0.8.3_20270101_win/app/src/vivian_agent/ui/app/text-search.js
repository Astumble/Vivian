// 同一段的行内加粗、行内代码可连续匹配。段落、表格单元、按钮之间不拼字。
const indexByBody=new WeakMap();
const maxHits=10000;
function paragraphs(body){
  if(!indexByBody.has(body)){
    const blocks=[];
    if(body.matches("pre"))blocks.push(body);
    else for(const child of body.children){
      if(child.matches(".text-break"))continue;
      if(child.matches("ul,ol,blockquote"))blocks.push(...child.children);
      else if(child.matches(".code-panel"))blocks.push(child.querySelector(".session-code"));
      else if(child.matches(".table-scroll"))blocks.push(...child.querySelectorAll("th,td"));
      else blocks.push(child);
    }
    indexByBody.set(body,blocks.map(node=>({node,text:node.textContent})));
  }
  return indexByBody.get(body);
}

export function findRange({node,start,length}){
  const walker=document.createTreeWalker(node,NodeFilter.SHOW_TEXT);
  const range=new Range();
  let pos=0,started=false;
  while(walker.nextNode()){
    const text=walker.currentNode;
    const end=pos+text.length;
    if(!started && start<end){
      range.setStart(text,start-pos);
      started=true;
    }
    if(started && start+length<=end){
      range.setEnd(text,start+length-pos);
      return range;
    }
    pos=end;
  }
  return null;
}

export function reveal(range,node,host){
  const pane=node===host?host:node.closest(".session-code,.table-scroll");
  if(pane){
    const box=pane.getBoundingClientRect(),word=range.getBoundingClientRect();
    if(word.left<box.left||word.right>box.right)
      pane.scrollLeft+=word.left-box.left-Math.min(40,box.width*.18);
    if(word.top<box.top||word.bottom>box.bottom)
      pane.scrollTop+=word.top-box.top-box.height*.4;
  }
  if(pane===host)return;
  const top=range.getBoundingClientRect().top-host.getBoundingClientRect().top;
  host.scrollTop+=top-host.clientHeight*.36;
}

// 聊天与预览按只读块检索。可编辑正文及会反复填充的文件容器用本次文本，不加入缓存。
export function matchText(query,bodies,literal){
  const matches=[];
  if(!query)return {matches,more:false};
  const pattern=new RegExp(query.replace(/[.*+?^$()|[\]{}\\]/g,"\\$&"),"giu");
  for(const body of bodies){
    const blocks=literal===undefined?paragraphs(body):[{node:body,text:literal}];
    for(const {node,text} of blocks){
      for(let hit;(hit=pattern.exec(text));){
        if(matches.length===maxHits)return {matches,more:true};
        matches.push({row:body.parentElement,node,start:hit.index,length:hit[0].length});
      }
    }
  }
  return {matches,more:false};
}
