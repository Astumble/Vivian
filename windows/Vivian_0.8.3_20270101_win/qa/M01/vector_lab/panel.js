import {initMemory, attachSources} from "../../../app/src/vivian_agent/ui/app/local-memory.js";
import {el, toast} from "../../../app/src/vivian_agent/ui/app/api.js";

const $=id=>document.getElementById(id);
new QWebChannel(qt.webChannelTransport, channel=>{
  const bridge=channel.objects.lab;
  const waiting=new Map();
  let seq=0;
  function request(data){
    return new Promise(resolve=>{
      waiting.set(++seq,resolve);
      bridge.panel(seq,JSON.stringify(data));
    });
  }
  bridge.response.connect((id,text)=>{
    const resolve=waiting.get(id);
    if(resolve){waiting.delete(id);resolve(JSON.parse(text))}
  });
  // 原组件仍按桌面端契约请求 /desktop/memory。仅将本窗口的传输接到进程内同一个处理器。
  window.fetch=async(path,opts)=>{
    if(path!=='/desktop/memory'||opts.method!=='POST')throw Error('仅限记忆面板');
    return new Response(JSON.stringify(await request(JSON.parse(opts.body))));
  };
  initMemory();
  $('input').onsubmit=async event=>{
    event.preventDefault();
    const question=$('ask').value,answer=$('reply').value;
    $('submit').disabled=true;
    try{
      const result=await request({action:'turn',question,answer});
      if(!result.anchor){toast(result.error||'写入失败');return}
      $('input').reset();
      const card=el('article'),links=el('div','row');
      card.append(el('strong','',question),el('p','',answer),links);
      attachSources(links,result.note,result.anchor);
      $('empty').hidden=true;$('turns').prepend(card);
    }finally{$('submit').disabled=false}
  };
});
