// 仅处理只读文本。用有上限的词法着色，不加载语言包、不执行代码、不生成 HTML。
const languages=new Map([
  ["py","python"],["python","python"],["js","js"],["mjs","js"],["cjs","js"],
  ["javascript","js"],["ts","js"],["typescript","js"],["json","json"]
]);
const words=s=>new Set(s.split(" "));
const keywords={
  python:words("and as assert async await break class continue def del elif else except False finally for from global if import in is lambda None nonlocal not or pass raise return True try while with yield"),
  js:words("as async await break case catch class const continue default delete do else enum export extends false finally for from function if implements import in instanceof interface let new null of private public return static super switch this throw true try type typeof undefined var void while yield"),
  json:words("true false null")
};
// 未闭合的引号或多行注释只读到行尾或末尾，不从下一个字符反复尝试解析。
const tokens={
  python:/#[^\n]*|'''[\s\S]*?(?:'''|$)|"""[\s\S]*?(?:"""|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?|[a-zA-Z_]\w*|\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?/g,
  js:/\/\/[^\n]*|\/\*[\s\S]*?(?:\*\/|$)|\x60(?:\\[\s\S]|[^\x60\\])*\x60?|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?|[a-zA-Z_$][\w$]*|\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?/g,
  json:/"(?:\\.|[^"\\\n])*"?|true|false|null|-?\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?/g
};

export function renderCode(host,language,value){
  const lang=languages.get(language.toLowerCase());
  if(!lang||value.length>24576){host.textContent=value;return;}
  const parts=[];
  let offset=0;
  for(const match of value.matchAll(tokens[lang])){
    const [text]=match, start=match.index, end=start+text.length;
    let kind;
    if(text[0]==="#"||text[0]==="/")kind="comment";
    else if(/^["'\x60]/.test(text))kind=lang==="json"&&/^\s*:/.test(value.slice(end))?"key":"string";
    else if(/^[-0-9]/.test(text))kind="number";
    else if(keywords[lang].has(text))kind="keyword";
    else if(value[end]==="(")kind="call";
    else continue;
    if(parts.length>=900){host.textContent=value;return;}
    parts.push({start,end,kind});
  }
  if(!parts.length){host.textContent=value;return;}
  const result=document.createDocumentFragment();
  for(const {start,end,kind} of parts){
    if(start>offset)result.append(value.slice(offset,start));
    const span=document.createElement("span");
    span.dataset.token=kind;
    span.textContent=value.slice(start,end);
    result.append(span);
    offset=end;
  }
  if(offset<value.length)result.append(value.slice(offset));
  host.replaceChildren(result);
}
