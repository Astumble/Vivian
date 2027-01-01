import {el,toast} from "./api.js";
import {orchestrate} from "./api-v1.js";
import {state} from "./store.js";
import {python,required} from "./graph-scripts.js";

const issues = {
  SCRIPT_FILE:"检查脚本和数据文件的路径、大小及 UTF-8 编码",
  SCRIPT_INPUT:"数据格式无效，请检查 CSV 列或 JSON 内容",
  PERMISSION_DENIED:"检查节点权限、脚本审批权限及全局急停",
  AGENT_NOT_FOUND:"执行器不可用，请检查本机安装及配置",
  ROOM_MISSING:"绑定的房间不可用，请重新关联",
  ROOM_PAUSED:"房间已暂停，请核对后手动恢复",
  OUTPUT_DENIED:"无法写入 Runs，请检查路径与节点权限",
  DIRECTORY_INVALID:"工作目录无效或包含链接",
  INVALID_ARGUMENT:"节点与执行方式不匹配，请检查配置"
};

export async function reviewPlan(plan,title,agentName,locate,errors) {
  const d=el("dialog","studio-panel graph-check");
  const heading=el("div","studio-top"), cancel=el("button","btn","返回编辑");
  cancel.onclick=()=>d.close();
  const project=el("strong",null,"运行前检查 · "+(state.project||"当前项目"));
  project.title=project.textContent;
  heading.append(project,cancel);
  const info=el("div","muted","正在核对连线、权限和依赖…");
  info.setAttribute("role","status");
  d.append(heading,info);
  document.body.append(d);
  d.showModal();
  const closed=new Promise(resolve=>d.onclose=()=>{d.remove();resolve(d.returnValue==="start");});
  const result=await orchestrate({action:"preflight",plan});
  if(!d.open)return false;
  if(!result.ok || !result.data?.checks){
    info.textContent=errors[result.error?.code]||"检查失败，请确认服务连接。未启动运行。";
    return closed;
  }
  const {checks,cyclic}=result.data;
  const count=checks.filter(x=>x.error).length;
  info.replaceChildren(el("strong",null,count?count+" 项阻塞":"检查通过"),
    el("span",null,checks.length+" 个节点 · 上限 "+plan.limit+" 步"+(cyclic?" · 含回路":"")));
  info.classList.add("check-summary");
  info.toggleAttribute("data-blocked",count>0);
  const steps=el("div","check-steps");
  for(const item of checks){
    const key=item.node, s=plan.steps[key];
    const row=el("section");
    const name=el("button","graph-route",(key===plan.entry?"入口 · ":"")+title(key));
    name.title="返回画布并定位此节点";
    name.onclick=()=>{d.close();locate(key);};
    const confirmation=s.review||required(s.agent)?"需逐步批准":"自动";
    row.append(name,el("span",null,agentName(s.agent)+" · "+confirmation+" → "+title(s.next)));
    if(s.match)row.append(el("div",null,(python(s.agent)?"校验失败，最多返工 "+s.retries+" 次":"包含「"+s.contains+"」")+" → "+title(s.match)));
    if(python(s.agent))row.append(el("small",null,[s.file,s.parallel,s.source].filter(Boolean).join(" · ")+" → result.json"));
    if(s.agent==="note-report")row.append(el("small",null,"写入 report.md 和节点日志"));
    if(item.directory){
      const path=el("details","check-dir");
      path.append(el("summary",null,"工作目录"),el("small","muted",item.directory));
      row.append(path);
    }
    if(item.warning)row.append(el("div","warn",item.warning));
    if(item.error){
      const message=item.error==="PERMISSION_DENIED" && python(s.agent)
        ? "点击上方节点名称，核对脚本审批权限与全局急停状态" : issues[item.error]||item.error;
      row.append(el("div","check-error",message));
    }
    steps.append(row);
  }
  if(state.projectPath){
    const path=el("details","check-dir");
    path.append(el("summary",null,"项目目录"),el("small","muted",state.projectPath));
    steps.append(path);
  }
  d.append(steps);
  if(checks.some(x=>["python-script","note-report"].includes(plan.steps[x.node].agent)))
    d.append(el("small","muted","产物保存在 Runs/运行编号/步骤/。Python 以本机用户权限执行，批准前请核对代码。"));
  if(!count){
    const testOnly=checks.length>0 && checks.every(item=>plan.steps[item.node].agent==="stub");
    const start=el("button","btn primary",cyclic?"确认回路并启动":testOnly?"确认预演":"确认启动");
    start.onclick=()=>d.close("start");
    d.append(start);
  }else toast("请先处理阻塞项，点击节点名可定位");
  return closed;
}
