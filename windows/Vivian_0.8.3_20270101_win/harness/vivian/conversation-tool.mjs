import {defineTool} from "@deepseek-ai/dsh-tools";

export const name = "vivian-conversation";
export const inject = ["tools"];
export function apply(ctx) {
  if (!process.env.VIVIAN_STAGE_ENDPOINT || process.env.VIVIAN_CONVERSATION !== "1") return;
  ctx.tools.register(defineTool({
    name:"conversation",
    description:"仅在用户要求时，经逐次审批访问当前会话。history {start:1,limit:10} 查询已完成轮次的脱敏摘录，"+
      "jump {round:1} 让会话窗口定位该轮，summaries {} 获取最近的模型总结，"+
      "summarize {} 额外调用 DeepSeek 总结已完成问答并追加到队列，可能计费。不传会话 ID 或总结正文。",
    parameters:{
      op:{type:"string",enum:["history","jump","summaries","summarize"],required:true},
      args:{type:"object",properties:{},additionalProperties:true,required:true}
    },
    output:{schema:{type:"string"},render:(_,text)=>[{type:"text",text}]},
    async execute(_,exec) {
      const response=await fetch(process.env.VIVIAN_STAGE_ENDPOINT,{
        method:"POST",signal:exec.signal,redirect:"error",
        headers:{"Content-Type":"application/json","Authorization":"Bearer "+process.env.VIVIAN_STAGE_GRANT},
        body:JSON.stringify({call:exec.callId})
      });
      if (!response.ok) throw Error("会话操作未完成，请检查授权、轮次和模型状态。");
      return response.text();
    }
  }));
}
