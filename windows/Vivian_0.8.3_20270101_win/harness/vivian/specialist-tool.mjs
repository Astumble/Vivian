import {defineTool} from "@deepseek-ai/dsh-tools";

export const name = "vivian-specialist";
export const inject = ["tools"];

export function apply(ctx) {
  const {VIVIAN_STAGE_ENDPOINT:endpoint, VIVIAN_STAGE_GRANT:grant,
         VIVIAN_SPECIALIST_SPEC:spec} = process.env;
  if (!spec || !endpoint || !grant) return;
  const {ops,scenes} = JSON.parse(spec);
  const description = [
    "本机按需运行特化模型，每次审批。只读项目内16位PCM WAV（最多60秒），合成只新建文件，不采集、不播放。",
    ...Object.entries(ops).map(([op,[label,help]])=>op+"（"+label+"）"+help),
    '示例 {"op":"rank","args":{"text":"桥的材料","choices":["纸桥","树叶"]}}',
    '示例 {"op":"transcribe","args":{"file":"samples/a.wav","lang":"zh"}}',
    "返回 ok、实际 op、model 和结果。检查 fallback、空结果及错误提示，失败或拒绝后不得编造或改用云服务。"
  ].join("\n");
  ctx.tools.register(defineTool({
    name:"specialist", description,
    parameters:{
      op:{type:"string",enum:Object.keys(ops),required:true},
      args:{type:"object",required:true,additionalProperties:false,properties:{
        text:{type:"string",description:"本轮要处理的文本或检索问题，最多400字"},
        choices:{type:"array",items:{type:"string"}},
        file:{type:"string",description:"已指定的项目相对 WAV 文件"},
        reference:{type:"string",description:"音色比较用的第二个项目相对 WAV 文件"},
        engine:{type:"string",enum:["auto","paraformer","whisper"]},
        lang:{type:"string",enum:["zh","en","ja"]},
        scene:{type:"string",enum:scenes}
      }}
    },
    timeoutMs:150000,
    output:{schema:{type:"string"},render:(_,text)=>[{type:"text",text}]},
    async execute(_,exec){
      const response=await fetch(endpoint,{method:"POST",redirect:"error",signal:exec.signal,
        headers:{"Content-Type":"application/json","Authorization":"Bearer "+grant},
        body:JSON.stringify({call:exec.callId})});
      if(response.status===422)throw Error((await response.json()).hint || "本机模型未完成");
      if(!response.ok)throw Error("审批已失效或操作不可用");
      return response.text();
    }
  }));
}
