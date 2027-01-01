// 每个窗口按节点保存 task 及其对照版本。存储额度不足也不阻断编辑或向本地服务保存。
// 原有 sessionStorage 键名保持兼容；绝不把正文迁移到 localStorage、其他项目或日志。
export function noteDrafts(){
  const opened=new Map(),cleared=new Set();
  const key=id=>"draft/"+id+"/task";

  function read(id){
    if(opened.has(id))return opened.get(id);
    if(cleared.has(id))return null;
    try{
      const text=sessionStorage.getItem(key(id));
      if(text===null)return null;
      const value={text,base:sessionStorage.getItem(key(id)+"/base"),temporary:false};
      opened.set(id,value);
      return value;
    }catch{return null;}
  }

  function remove(id){
    try{
      sessionStorage.removeItem(key(id));
      sessionStorage.removeItem(key(id)+"/base");
      cleared.delete(id);
    }catch{cleared.add(id);}
  }

  function write(id,text,base){
    const previous=opened.get(id);
    const value={text,base,temporary:false};
    opened.set(id,value);
    try{
      if(!previous || previous.temporary || previous.base!==base){
        if(base===null)sessionStorage.removeItem(key(id)+"/base");
        else sessionStorage.setItem(key(id)+"/base",base);
      }
      sessionStorage.setItem(key(id),text);
      cleared.delete(id);
    }catch{
      value.temporary=true;
      // 防止重新打开页面时读到上一稿或不匹配的基线。
      remove(id);
    }
    return value;
  }

  function forget(id){
    opened.delete(id);
    remove(id);
  }
  return {read,write,forget};
}
