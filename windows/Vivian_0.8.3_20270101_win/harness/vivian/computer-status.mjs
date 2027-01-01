import {defineTool} from "@deepseek-ai/dsh-tools";

export const name = "vivian-computer-status";
export const inject = ["tools"];

export function apply(ctx) {
  if (!process.env.VIVIAN_STAGE_ENDPOINT || process.env.VIVIAN_STATUS !== "1") return;
  ctx.tools.register(defineTool({
    name:"computer_status",
    description:"用户询问本机配置、内存占用或磁盘余量时优先使用。可直接读取 Windows 版本、逻辑处理器数、进程位数、内存和项目盘容量及余量，无需用户点击审批。传 op=overview、args={}。不读取目录、用户名、程序或屏幕。",
    parameters:{
      op:{type:"string",enum:["overview"],required:true},
      args:{type:"object",properties:{},additionalProperties:false,required:true}
    },
    output:{schema:{type:"string"},render:(_,text)=>[{type:"text",text}]},
    async execute(_,exec) {
      const response=await fetch(process.env.VIVIAN_STAGE_ENDPOINT,{
        method:"POST",signal:exec.signal,redirect:"error",
        headers:{"Content-Type":"application/json","Authorization":"Bearer "+process.env.VIVIAN_STAGE_GRANT},
        body:JSON.stringify({call:exec.callId})
      });
      if (!response.ok) throw Error("本次系统概况读取失败或请求已失效。");
      return response.text();
    }
  }));
}
