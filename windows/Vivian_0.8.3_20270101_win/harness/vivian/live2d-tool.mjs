import {defineTool} from "@deepseek-ai/dsh-tools";

export const name = "vivian-live2d";
export const inject = ["tools"];
export function apply(ctx) {
  if (!process.env.VIVIAN_STAGE_ENDPOINT || process.env.VIVIAN_LIVE2D==="0") return;
  ctx.tools.register(defineTool({
    name:"live2d",
    description:"经用户逐次审批调用本机 Live2D v1。传 op 和 args 对象。用 api.help 查看参数。"+
      "runtime.start/stop, state.get, pet.set(enabled), motion.perform(scene: greet/think/work/success/failure/comfort/idle/quiet), "+
      "motion.stop, emotion.set, speech.sync, character.create/list, layer.generate/import/create/split/edit/redo/list/check, "+
      "physics.set, model.bind/build/preview/register/load/inspect/calibrate, training.start/history/activate/infer/feedback/mode, "+
      "task.status/list/cancel/resume。只能用项目内素材和相对路径。不要发送原文或私人资料。预览版仍需人工审核。",
    parameters:{
      op:{type:"string", required:true},
      args:{type:"object",properties:{},additionalProperties:true,required:true}
    },
    output:{schema:{type:"string"},render:(_,text)=>[{type:"text",text}]},
    async execute(_,exec) {
      const response=await fetch(process.env.VIVIAN_STAGE_ENDPOINT,{
        method:"POST", signal:exec.signal, redirect:"error",
        headers:{"Content-Type":"application/json","Authorization":"Bearer "+process.env.VIVIAN_STAGE_GRANT},
        body:JSON.stringify({call:exec.callId})
      });
      if (!response.ok) throw Error("Live2D 授权已失效或参数无效");
      return response.text();
    }
  }));
}
