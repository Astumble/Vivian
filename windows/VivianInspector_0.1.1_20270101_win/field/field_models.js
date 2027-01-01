'use strict';
// 工作台专用。数据已由 fieldSession 绑定到同一进程、运行和连接。
// 每个图的读数直接取自事件。缺失值不置零，事件顺序不充当训练步号。
const FieldModels=(()=>{
  const names={bge:'BGE 编码',affect:'情绪估计',motion:'Live2D 连续生成',stage:'Live2D 动作',predict:'回复预测',memory:'检索与个人映射',
    vad:'Silero VAD',cam:'CAM++ 声纹',asr:'Paraformer',whisper:'Whisper',tts:'GPT-SoVITS',voicefit:'音色训练',capture:'设备采集'};
  const actions=['问候','思考','专注','庆祝','关切','安慰','观察','静默'];
  names.llm='模型调用';
  const modelStep={boot:'执行器启动',ready:'执行器就绪',submit:'提交给执行器',step:'等待模型步骤返回',
    reply:'模型步骤返回',partial:'模型步骤中断',attempt:'本次尝试未产生消息'};
  const modes=['','听写','对话','面捕'];
  const reasons=['正常','设备不存在或枚举失败','设备占用','访问被拒绝','打开或启动失败','输入格式不支持',
    '未收到首帧','采集中断','未检测到人声','未识别到有效内容','本机识别失败','面捕环境或模型不可用','设备关闭失败','其他采集错误'];
  const phaseNames={start:'请求启动',running:'采集中',stopped:'已停止',skip:'跳过',fallback:'已回退',failed:'失败',
    train:'训练开始',update:'参数更新',done:'完成',result:'渲染回执',indexed:'写入',pulse:'计算采样'};
  const finite=Number.isFinite;
  const audio={
    vad:['语音活动概率','推理帧','循环状态均方根',['h','c'],'状态宽度','采样点数'],
    cam:['嵌入 L2 范数','输入序号','嵌入分布',['绝对值均值','峰值'],'嵌入维数','梅尔帧数'],
    asr:['SANM 层输出均方根','编码层','层输出分布',['绝对值均值','峰值'],'隐藏维数','时间帧数'],
    whisper:['无语音概率','分段','分段统计',['平均对数概率','压缩率'],'词元数','分段编号'],
    tts:['模块输出均方根','采样步','模块输出分布',['绝对值均值','峰值'],'输出宽度','模块']
  };
  function filters(id){
    const all=['all','最新事件'],infer=['infer','仅推理'],train=['train','仅训练'];
    switch(id){
      case 'llm':return [['all','当前回合']];
      case 'affect':return [['all','实时曲线'],['fusion','融合计算']];
      case 'motion':return [all,['infer','连续生成'],train,['layers','验证与分层'],['result','渲染回执']];
      case 'stage':return [all,infer,train,['result','渲染回执']];
      case 'predict':return [all,infer,train];
      case 'voicefit':return [train,['sovits','SoVITS 生成器'],['gpt','GPT']];
      case 'memory':return [all,['search','个人检索'],['update','映射更新'],['indexed','记忆写入']];
      case 'capture':return [all,...modes.slice(1).map((s,i)=>[String(i+1),s])];
      case 'whisper':return [all,infer,['warm','仅预热'],['pulse','内部采样']];
      case 'tts':case 'asr':return [all,infer,['warm','仅预热'],['pulse','内部采样'],['dist','激活分布']];
      case 'vad':case 'cam':return [all,['pulse','内部采样'],['dist','激活分布']];
      default:return [infer]
    }
  }
  function kind(r){
    const v=r.values,p=r.phase;
    if(r.channel==='capture')return String(v.mode);
    if(r.channel==='memory')return p==='done'?'search':p;
    if(r.channel==='stage'&&p==='result')return 'result';
    if(r.channel==='voicefit'||(['stage','predict'].includes(r.channel)&&
      (p==='train'||p==='update'||(v.opid&&!v.scores&&v.network===undefined))))return 'train';
    return v.warm?'warm':'infer'
  }
  function latestId(rows){
    const last=rows.findLast(r=>Object.hasOwn(names,r.channel)&&
      (r.channel==='llm'||['done','update','indexed','running'].includes(r.phase)||r.phase==='pulse'&&r.channel!=='bge'||
        r.channel==='motion'&&['step','train'].includes(r.phase))&&
      !(r.channel==='memory'&&r.phase==='indexed'&&!r.values.base?.length));
    return last?.channel||'bge'
  }
  function trainingRun(rows){
    // opid 由工作台在计算开始时分配。后到的上轮事件不应覆盖新一轮。
    const latest=rows.reduce((last,r)=>(r.values.opid||0)>last?r.values.opid:last,0);
    if(!latest)return [];
    const end=rows.findLast(r=>r.values.opid===latest);
    const batch=rows.filter(r=>r.values.opid===latest&&r.group===end.group);
    const worker=batch.findLast(r=>r.values.worker)?.values.worker;
    return worker?batch.filter(r=>r.values.worker===worker||r.phase!=='update'):batch
  }
  function select(rows,id,filter){
    let series=rows.filter(r=>r.channel===id);
    // 子进程采样本身不带预热标志。只继承同一调用的起止包，不能按耗时推断。
    if(audio[id]){
      const key=r=>r.group+'/'+r.values.opid;
      const warm=new Set(series.filter(r=>r.values.opid&&r.values.warm===1).map(key));
      if(warm.size)series=series.map(r=>r.phase==='pulse'&&warm.has(key(r))?
        {...r,values:{...r.values,warm:1}}:r)
    }
    if(id==='memory'){
      series=series.filter(r=>['done','update','indexed'].includes(r.phase));
      const query=rows.findLast(r=>r.channel==='search'&&r.phase==='start');
      const end=rows.findLast(r=>r.channel==='search'&&r.seq>(query?.seq||0)&&r.values.opid===query?.values.opid);
      series=series.filter(r=>r.phase==='indexed'||!query||(
        r.seq>query.seq&&r.values.opid===query.values.opid&&r.group===query.group&&
        end?.phase!=='failed'&&!end?.values.fallback&&end?.values.hits!==0));
      if(filter!=='indexed')series=series.filter(r=>!query||r.seq>query.seq);
    }
    if(id==='voicefit'&&['gpt','sovits'].includes(filter)){
      const run=trainingRun(series.filter(r=>r.phase!=='update'||r.values.chunk===(filter==='gpt'?2:1)));
      const latest=series.reduce((n,r)=>Math.max(n,r.values.opid||0),0);
      series=run.filter(r=>r.values.opid===latest&&r.phase==='update')
    }else if(filter==='pulse'){
      // 本次失败或尚无采样时不能回到上次成功的脉冲。
      const r=series.at(-1);
      if(r?.values.opid)series=series.filter(x=>x.values.opid===r.values.opid&&x.group===r.group);
      else series=series.slice(Math.max(0,series.findLastIndex(x=>x.phase==='start')));
      if(!['failed','skip','fallback'].includes(r?.phase))series=series.filter(x=>x.phase==='pulse')
    }
    else if(filter!=='all')series=series.filter(r=>kind(r)===filter);
    const last=series.at(-1);
    if(!last)return {series,type:filter};
    const type=kind(last);
    if(id==='memory'){
      const {opid}=last.values;
      series=opid?series.filter(r=>r.values.opid===opid&&r.group===last.group):[last]
    }else if(type==='train')series=trainingRun(series.filter(r=>kind(r)==='train'));
    else{
      series=series.filter(r=>kind(r)===type);
      if(id==='capture'){
        const start=series.findLastIndex(r=>r.phase==='start');
        if(start>=0)series=series.slice(start);
      }else if(audio[id]){
        const {opid,worker}=last.values;
        series=series.filter(r=>r.group===last.group&&r.values.opid===opid&&(!worker||r.values.worker===worker));
        if(!opid){
          const start=series.findLastIndex(r=>r.phase==='start');
          if(start>=0)series=series.slice(start);
          else if(last.phase==='done'&&id==='cam'){
            // 无调用 ID 时只分别列出最近采样和最终相似度，绝不将相似度并入层序列。
            const stop=series.slice(0,-1).findLastIndex(r=>r.phase!=='pulse');
            series=series.slice(stop+1)
          }else if(last.phase!=='pulse')series=[last];
          else series=series.slice(series.findLastIndex(r=>r.phase!=='pulse')+1)
        }
        const reset=series.findLastIndex((r,i)=>i&&r.phase==='pulse'&&r.values.steps<=series[i-1].values.steps);
        if(reset>0)series=series.slice(reset);
      }
    }
    return {series,type}
  }
  const bars=(title,values=[],labels=[],hint='',unit='')=>({title,hint,unit,style:'bars',
    data:(Array.isArray(values)?values:[]).map((v,i)=>[labels[i]||String(i+1),v]).filter(([,v])=>finite(v))});
  function line(title,rows,k,unit='',byStep=false){
    const points=[];
    let missing=false;
    for(const r of rows){
      const x=byStep?r.values.steps:r.seq,v=r.values[k];
      if(!finite(x))continue;
      if(!finite(v)){missing=true;continue}
      // The renderer starts a fresh path after an unmeasured sample.
      points.push(missing&&points.length?[x,v,true]:[x,v]);
      missing=false
    }
    return {title,unit,style:'line',missing,
      hint:byStep?'横轴为上报步号':'横轴为事件序号',data:points.slice(-100)}
  }
  const facts=(title,entries,hint='')=>({title,hint,style:'facts',data:entries.filter(([,v])=>finite(v)||typeof v==='string'&&v)});
  function affect(rows,filter){
    const samples=rows.filter(r=>r.channel==='affect'),row=samples.at(-1),v=row?.values||{};
    const start=samples.findLastIndex(r=>r.phase==='stopped')+1;
    const series=samples.slice(start),bits=[1,2,4].filter(bit=>bit&v.mask);
    const labels=bits.map(bit=>({1:'文本',2:'语音',4:'面部'})[bit]);
    const inputs=bits.flatMap(bit=>({1:['文本倾向','文本活跃','文本质量'],
      2:['语音活跃','语音质量'],4:['面部倾向','面部活跃','面部质量']})[bit]);
    const weights=bars('各来源权重',v.probabilities,labels,'活跃度混合权重 · 非类别概率','%');
    function curve(title,key){
      const data=[];
      let gap=true;
      for(const item of series){
        const n=item.values[key];
        if(!finite(n)||key==='valence'&&!(item.values.mask&5)){gap=true;continue}
        data.push([item.time-series[0].time,n,gap]);gap=false;
      }
      return {title,unit:'',style:'line',data,extent:[key==='valence'?-1:0,1],
        missing:gap,hint:'横轴为本段经过的毫秒 · 断点表示未测'}
    }
    const cards=filter==='fusion'?[bars('融合输入',v.inputs,inputs,'按各通道实际输入'),
      bars('融合中间量',v.hidden,['权重总量','方向权重','信号支持','分歧'],'实际量，不是神经层'),
      weights,bars('估计输出',[v.mask&5?v.valence:null,v.arousal,v.confidence],['正负倾向','活跃度','信号支持'])]:
      [curve('情绪曲线 · 正负倾向','valence'),curve('活跃度','arousal'),curve('信号支持度','confidence'),weights];
    const stopped=row?.phase==='stopped';
    const detail=stopped?'输入已失效，等待新信号':labels.join('＋')+(!(v.mask&5)?' · 正负倾向未测':'')+
      ' · 表达信号估计，支持度未经校准';
    return {row,cards,detail,type:'estimate',phase:stopped?'已停止':'估计更新',bad:stopped}
  }
  function motion(rows,filter){
    const samples=rows.filter(r=>r.channel==='motion');
    const kind=filter==='infer'?'step':filter==='layers'?'train':filter==='all'?'':filter;
    // A late render receipt is an acknowledgement, never a new inference.
    const head=samples.findLast(r=>kind?r.phase===kind:r.phase!=='result')||
      (!kind?samples.at(-1):undefined);
    const series=head?samples.filter(r=>r.values.opid===head.values.opid&&r.group===head.group):[];
    const receipt=series.findLast(r=>r.phase==='result'),v=head?.values||{};
    const seen=receipt?.values;
    const measured=seen?.rendered===1&&seen.frames>0&&finite(seen.xmin)&&finite(seen.xmax);
    const fmtDeg=n=>Number(n.toFixed(3))+'°';
    const confirmed=!receipt?'等待渲染回执':seen.rendered!==1?'未确认绘制':measured?
      '已绘制 · 首段 '+seen.frames+' 帧头 X '+fmtDeg(seen.xmin)+' 至 '+fmtDeg(seen.xmax):'已绘制';
    if((head?.phase||kind)==='train'){
      const updates=series.filter(r=>r.phase==='train');
      if(filter==='layers'){
        const measured=updates.map(r=>({values:{...r.values,
          inputGrad:r.values.layers?.[0],outputGrad:r.values.layers?.[1]}}));
        return {row:head,phase:'优化',type:'train',detail:'均方误差取更新后留出集 · 梯度为含偏置的 L2 范数',
          cards:[line('留出均方误差',measured,'val','',true),line('参数改变量 ‖Δθ‖',measured,'delta','',true),
            line('输入 → 隐藏层梯度',measured,'inputGrad','',true),line('隐藏 → 输出层梯度',measured,'outputGrad','',true)]}
      }
      return {row:head,phase:'优化',type:'train',detail:'连续参数回归 · 只显示已上报的优化步',
        cards:[line('回归均方误差',updates,'loss','',true),line('梯度 L2 范数',updates,'grad','',true),
          line('训练进度',updates,'progress','%',true),
          facts('优化采样',[['当前优化步',v.steps],['收到采样数',updates.length||null],['训练编号',v.opid]])]}
    }
    if((head?.phase||kind)==='result'){
      const results=samples.filter(r=>r.phase==='result');
      return {row:receipt,phase:'渲染回执',type:'result',detail:confirmed+' · 按生成编号核对',
        cards:[facts('本次回执',[['生成编号',v.opid],['渲染状态',receipt?confirmed:null]]),
          line('绘制确认',results,'rendered'),facts('收到的回执',[['总数',results.length||null]]),
          facts('生成与绘制',[['对应生成采样',receipt?series.filter(r=>r.phase==='step').length:null],
            ...(measured?[['首段帧数',seen.frames],['头 X 最小',fmtDeg(seen.xmin)],['头 X 最大',fmtDeg(seen.xmax)]]:[])])]}
    }
    const controls=['头 X','头 Y','头 Z','躯干 X','眼 X','眼 Y','嘴形','眼笑','眉内抬','闭眼量'];
    const inputs=['倾向','活跃','支持','专注','左右','倾斜','强调','余量','相位','sin πt','sin 2πt','cos 2πt'];
    const trace=series.findLast(r=>r.phase==='step'&&r.values.trace?.length===17)?.values.trace;
    const data=trace?trace.map((x,i)=>[100*i/(trace.length-1),x]):
      series.filter(r=>r.phase==='step'&&finite(r.values.controls?.[0])&&finite(r.values.progress))
      .map(r=>[+(100*r.values.progress).toFixed(3),r.values.controls[0]]);
    return {row:head,receipt,phase:'生成',type:'infer',
      detail:(v.parent?'情绪 #'+v.parent+' → ':'')+'连续参数回归 · '+confirmed+' · 非训练',
      cards:[bars('生成网络输入',v.inputs,inputs,'当前时刻的输入'),bars('隐藏层激活',v.hidden,[],'本次前向计算'),
        bars('生成控制量',v.controls,controls,'映射到角色范围前的输出'),
        {title:trace?'头 X 生成轨迹':'头 X 原始采样',style:'line',data,extent:[-1,1],
          hint:trace?'动作相位 % · 归一化控制点，含包络':'相位 % · 网络原始输出，未加包络'}]}
  }
  const percentiles=['最小','P10','P25','P50','P75','P90','P99','最大'];
  function distributions(rows,id){
    const {series,type}=select(rows,id,'pulse');
    const row=series.at(-1),bad=['failed','skip','fallback'].includes(row?.phase);
    const title={asr:'SANM 层输出',tts:'合成模块输出',vad:'循环隐藏状态',cam:'音色嵌入'}[id];
    const axis=audio[id][1];
    // Never carry a histogram across a new call, missing pulse, or model failure.
    const lastGap=series.findLastIndex(r=>r.phase!=='pulse'||!finite(r.values.steps)||
      !Array.isArray(r.values.dist)||r.values.dist.length!==8||
      !r.values.dist.every((v,i,a)=>finite(v)&&v>=0&&(!i||a[i-1]<=v)));
    const data=series.slice(lastGap+1).slice(-100).map(r=>[r.values.steps,...r.values.dist]);
    const latest=data.at(-1),bin=(i,t)=>({title:t,style:'line',unit:'',
      data:data.map(v=>[v[0],v[i+1]]),hint:'横轴为'+axis+' · 绝对值'});
    const detail=latest?title+' · 实际采样的绝对值分位数，不含原向量':'本次未上报有效的激活分布';
    return {row,type,bad,phase:phaseNames[row?.phase],detail,cards:[
      bars(title+' · 分位数',latest?.slice(1),percentiles,latest?axis+' '+latest[0]:''),
      {title:'分位数热图',style:'heat',data,labels:percentiles,axis,hint:'列为'+axis+' · 色深按相对值开方'},
      bin(3,'中位数 P50'),bin(6,'高分位 P99')]};
  }
  function describe(rows,id,filter='all'){
    if(id==='llm'){
      const row=rows.findLast(r=>r.channel==='llm');
      const turn=rows.filter(r=>r.channel==='llm'&&r.group===row.group);
      const replies=turn.filter(r=>r.phase==='reply'||r.phase==='partial');
      const latest=replies.at(-1)?.values||{};
      const steps=turn.filter(r=>r.phase==='step').length;
      const init=turn.findLast(r=>r.phase==='ready'),input=turn.findLast(r=>r.phase==='submit');
      const cards=[
        facts('执行器 · 本轮',[['就绪耗时 ms',init?Math.round(init.values.ms*10)/10:null],['提交字数',input?.values.input],
          ['已开始步骤',steps||null],['有消息的步骤',replies.length||null]]),
        bars('步骤耗时 · 最近 12 次',replies.slice(-12).map(r=>r.values.ms),
          replies.slice(-12).map(r=>'#'+r.seq),'执行器报告的步骤开始至响应','ms'),
        bars('最近一次用量',[latest.inTokens,latest.outTokens,latest.cached],['输入','输出','缓存命中'],'服务上报 · 词元数'),
        bars('输出字数 · 最近 12 次',replies.slice(-12).map(r=>r.values.output),replies.slice(-12).map(r=>'#'+r.seq),'仅可见回复，不含工具参数')
      ];
      return {row,cards,phase:modelStep[row?.phase],type:'infer',detail:'来源为执行器步骤和返回用量。未上报的用量留空。'}
    }
    if(filter==='dist'&&audio[id]&&id!=='whisper')return distributions(rows,id);
    if(id==='affect')return affect(rows,filter);
    if(id==='motion')return motion(rows,filter);
    let {series,type}=select(rows,id,filter);
    const row=series.at(-1),v=row?.values||{},p=row?.phase;
    const bad=['failed','skip','fallback'].includes(p);
    let cards,detail='推理观测 · 无训练梯度';
    const trend=(title,k,unit)=>line(title,series,k,unit);
    const time=()=>trend('计算耗时','ms','ms');
    if(type==='train'||id==='voicefit'||id==='memory'&&type==='update'){
      const personal=id==='memory',voice=id==='voicefit';
      const part=voice?series.findLast(r=>r.phase==='update')?.values.chunk:null;
      const updates=series.filter(r=>r.phase==='update'&&(!part||r.values.chunk===part));
      const latest=updates.at(-1)?.values||{};
      const metric=(title,k)=>line(title,updates,k,'',true);
      cards=[metric(personal?'更新前损失':'训练损失','loss'),metric(personal?'裁剪后梯度范数':voice?'裁剪前 L2 梯度范数':'梯度范数','grad'),
        voice?(part===1?metric('判别器损失','disc_loss'):part===2?
          line('语义符号 Top-3 准确率',updates,'top3','%',true):facts('阶段指标',[])):
          metric('参数改变量 ‖Δθ‖','delta'),personal?metric('更新后损失','val'):voice?
        line('采样时总进度',updates,'progress','%',false):bars('各层梯度',latest.layers,['第 1 层','第 2 层'],'最近一次更新')];
      detail=(personal?'同一步更新前后对照':voice?({1:'SoVITS 生成器',2:'GPT'}[part]||'音色训练子进程'):'训练采样')+
        (finite(latest.steps)?' · 第 '+latest.steps+(id==='stage'?' 轮':' 步'):'')+
        (finite(latest.worker)?' · 子进程 '+latest.worker:'');
    }else if(id==='stage'&&type==='result'){
      cards=[facts('动作回执',[['动作',actions[v.action]],['完成渲染',v.rendered===1?'是':v.rendered===0?'否':null]]),
        trend('渲染确认','rendered'),bars('动作计数',actions.map((_,i)=>series.filter(r=>r.values.action===i).length),actions),
        facts('回执统计',[['完成渲染',series.filter(r=>r.values.rendered===1).length],['未确认',series.filter(r=>r.values.rendered===0).length]])];
      detail='独立渲染回执 · 不与推理按时间猜配，无训练梯度';
    }else if(id==='stage'||id==='predict'){
      const stage=id==='stage';
      cards=[bars(stage?'输入层':'输入层 · 分组均方根',v.inputs,[],stage?'实际输入值':'384 维按 24 组汇总'),
        bars('隐藏层',v.hidden,[],'实际激活值'),
        bars(stage?'动作概率':'全体输出概率',v.probabilities??(stage?v.scores:[]),stage?actions:[],'网络输出','%'),
        stage?bars('动作控制量',v.controls,['强度','预备时间','次级动作混合']):bars('放行候选得分',v.scores,[],'按实际放行顺序')];
      if(!stage&&v.network===0)detail='本次排序未调用预测网络 · 无训练梯度';
    }else if(id==='memory'){
      if(type==='indexed'){
        const labels=(v.base||[]).map((_,i)=>'片段 '+(i+1));
        cards=[bars('片段与整轮的相似度',v.base,labels,
          labels.length===2?'两个等长向量与平均方向的相似度相同':'越接近 1，语义方向越接近整轮'),
          ...['x','y','z'].map(k=>bars('相对中心的偏移 · '+k.toUpperCase(),v[k+'b'],labels,
            '以整轮为中心，正负表示方向'))];
        detail='记忆写入 · 同一编号对应同一片段。坐标为语义投影，非训练指标。'
      }else{
        const shift=v.scores?.map((_,i)=>Math.hypot(...['x','y','z'].map(k=>v[k+'1']?.[i]-v[k+'0']?.[i])));
        cards=[bars('基础相似度',v.base),bars('个人相似度',v.scores),bars('三维投影位移',shift),
          line('本轮梯度范数',series.filter(r=>r.phase==='update'),'grad','',true)];
        detail='按本轮个人候选顺序'+(finite(v.updates)?' · 梯度更新 '+v.updates+' 步':'')+' · 仅有效反馈触发更新'
      }
    }else if(id==='capture'&&v.mode===3&&p==='running'&&!v.reason){
      // 以缺失值、故障和帧号重置为界。无脸时不沿用上一帧的表情系数。
      const frameMetric=(title,key,unit='')=>{
        const start=series.findLastIndex((r,i)=>i>0&&r.values.count<=series[i-1].values.count);
        const frames=series.slice(Math.max(0,start));
        const gap=frames.findLastIndex(r=>r.phase!=='running'||r.values.reason||!finite(r.values[key]));
        return line(title,frames.slice(gap+1),key,unit)
      };
      cards=[frameMetric('面捕推理耗时','ms','ms'),frameMetric('检出人脸数','hits'),
        frameMetric('表情系数数量','dimension'),frameMetric('表情输出均方根 (RMS)','score')];
      detail='面捕采集中'+(finite(v.count)?' · 累计 '+v.count+' 帧':'')+' · 无训练梯度'
    }else if(id==='capture'){
      cards=[facts('设备状态',[['输入',modes[v.mode]],['状态',phaseNames[p]]]),trend(v.mode===3?'累计有效帧':'累计采集块','count'),
        facts('最近上报',[['累计计数',v.count],['事件序号',row?.seq]]),
        facts('设备诊断',[['原因码',v.reason],['说明',reasons[v.reason]]])];
      detail='设备事件 · 收到首帧才算运行，无模型梯度';
    }else{
      const [title,axis,dist,labels,dim,chunk]=audio[id];
      const pulses=series.filter(r=>r.phase==='pulse');
      const pulse=pulses.at(-1)?.values||{};
      const part=id==='tts'?['GPT 语义投影','SoVITS 编码器','声码器'][pulse.chunk]:pulse.chunk;
      const sample=(heading,k,unit)=>{
        const c=line(heading,pulses,k,unit,true);
        c.hint='横轴为'+axis;
        return c
      };
      cards=[sample(title,'score',id==='vad'||id==='whisper'?'%':''),
        sample('分步耗时','ms','ms'),bars(dist,pulse.scores,labels,'最近一次内部采样'),
        facts('本次计算',[[axis,pulse.steps],[dim,pulse.dimension],[chunk,part],
          ['子进程',v.worker],['声纹相似度',id==='cam'&&p==='done'?v.score:null],
          ['输入字数',id==='tts'?v.input:null],['输出字数',['asr','whisper'].includes(id)?v.output:null]])];
      if(!pulses.length){
        if(id==='vad'||id==='cam')cards[0]=trend(id==='vad'?'语音活动概率':'声纹相似度','score');
        else cards[0]=trend(id==='tts'?'输入字数':'输出字数',id==='tts'?'input':'output');
        cards[1]=time();
      }
      if(type==='warm')detail='模型预热 · 无训练梯度';
      if(id==='cam'&&pulse.steps)detail+=' · '+({1:'待检嵌入',2:'参考嵌入'}[pulse.steps]||'输入序号 '+pulse.steps)
      if(id==='cam'&&p==='done'&&!v.opid&&pulses.length)detail+=' · 最近采样 #'+pulses.at(-1).seq+' 与相似度独立展示，未上报调用编号'
    }
    if(!row||bad&&id!=='capture')for(const card of cards)card.data=[];
    return {row,cards,detail,type,phase:phaseNames[p],bad}
  }
  return {names,actions,filters,describe,latestId,trainingRun,kind}
})();
if(typeof module!=='undefined')module.exports=FieldModels;

// 只由 initField 创建。没有训练桥或设备控制入口。
function initFieldModels(){
  const {names,filters,describe,latestId}=FieldModels;
  const html=document.documentElement;
  function el(tag,cls='',text=''){
    const node=document.createElement(tag);
    node.className=cls;node.textContent=text;return node
  }
  const model=el('select'),events=el('select'),head=el('div'),time=el('span');
  model.id='fieldModel';events.id='fieldEvent';head.id='fieldHead';time.id='fieldTime';
  model.setAttribute('aria-label','现场模型');events.setAttribute('aria-label','模型事件类型');
  model.add(new Option('自动跟随','auto'));
  for(const [id,name] of Object.entries(names))model.add(new Option(name,id));
  $('modelName').before(model);head.append(events,time);$('trainActions').after(head);
  const grid=el('div'),note=el('div');
  grid.id='fieldGrid';note.id='fieldDetail';note.setAttribute('role','status');
  $('scrub').before(grid);
  const colors=['#156eb1','#087970','#a35412','#7542ac'];
  const fmt=(v,unit='')=>unit==='%'?(100*v).toFixed(1)+'%':
    Math.abs(v)>=1e5||v&&Math.abs(v)<.0001?v.toExponential(2):Number(v.toFixed(4)).toString()+(unit?' '+unit:'');
  function shrink(){grid.querySelectorAll('.big').forEach(x=>x.classList.remove('big'))}
  const tiles=colors.map((color,i)=>{
    const tile=el('section','fieldCard'),top=el('div','row'),h=el('h3'),value=el('strong');
    const plot=el('div','fieldChart'),foot=el('small'),zoom=el('button','','⤢');
    zoom.title='放大或还原';zoom.onclick=()=>{
      const big=tile.classList.contains('big');shrink();tile.classList.toggle('big',!big)
    };
    top.append(el('b','','0'+(i+1)),h,value,zoom);tile.append(top,plot,foot);grid.append(tile);
    return {tile,h,value,plot,foot,color}
  });
  $('scrub').after(note);
  document.addEventListener('keydown',e=>{if(e.key==='Escape')shrink()});
  for(const id of ['toTrain','toVector','layout','curves'])$(id).addEventListener('click',shrink);
  function drawLine(tile){
    const {plot,card,color}=tile,canvas=plot.querySelector('canvas');
    if(!canvas||!canvas.clientWidth||!canvas.clientHeight)return;
    const w=canvas.clientWidth,h=canvas.clientHeight,d=Math.min(2,devicePixelRatio||1);
    if(canvas.width!==Math.round(w*d))canvas.width=Math.round(w*d);
    if(canvas.height!==Math.round(h*d))canvas.height=Math.round(h*d);
    const ctx=canvas.getContext('2d');ctx.setTransform(d,0,0,d,0,0);ctx.clearRect(0,0,w,h);
    ctx.font='11px Consolas, monospace';
    if(card.style==='heat'){
      const data=card.data,left=32,top=3,width=Math.max(1,w-left-5),height=Math.max(1,h-top-18);
      const max=Math.max(...data.map(a=>a.at(-1))),cw=width/data.length,ch=height/8;
      ctx.textAlign='right';ctx.textBaseline='middle';
      for(let i=0;i<8;i++){
        const y=top+i*ch;
        ctx.fillStyle='#475d73';ctx.fillText(card.labels[i],left-4,y+ch/2);
        data.forEach((a,j)=>{
          const z=max>0?Math.sqrt(a[i+1]/max):0;
          ctx.fillStyle='rgba(12,98,174,'+(.045+.955*z)+')';
          ctx.fillRect(left+cw*j,y,Math.max(.7,cw-1/d),Math.max(.7,ch-1/d));
        });
      }
      ctx.fillStyle='#475d73';ctx.textAlign='left';ctx.fillText(String(data[0][0]),left,h-8);
      if(data.length>1){ctx.textAlign='right';ctx.fillText(String(data.at(-1)[0]),left+width,h-8)}
      canvas.onpointermove=e=>{
        const j=Math.floor((e.offsetX-left)/cw),i=Math.floor((e.offsetY-top)/ch);
        tile.foot.textContent=data[j]&&i>=0&&i<8?
          card.axis+' '+data[j][0]+' · '+card.labels[i]+' = '+Number(data[j][i+1].toPrecision(6)):card.hint;
      };
      canvas.onpointerleave=()=>{tile.foot.textContent=card.hint};
      return
    }
    const pts=card.data,ys=pts.map(p=>p[1]),xs=pts.map(p=>p[0]);
    const [low,high]=card.extent||[Math.min(0,...ys),Math.max(0,...ys)],start=Math.min(...xs),end=Math.max(...xs);
    const x=a=>start===end?w/2:73+(a-start)*(w-96)/(end-start);
    const y=v=>high===low?h/2:12+(high-v)*(h-37)/(high-low);
    ctx.fillStyle='#526273';ctx.lineWidth=1;ctx.strokeStyle='#e0e8ef';
    for(let j=0;j<=(high===low?0:4);j++){
      const v=low+(high-low)*j/4;
      ctx.beginPath();ctx.moveTo(69,y(v));ctx.lineTo(w-8,y(v));ctx.stroke();
      ctx.textAlign='right';ctx.fillText(fmt(v,card.unit==='%'?'%':''),64,y(v)+4,61)
    }
    ctx.textAlign='center';ctx.fillText(String(start),x(start),h-6,46);
    if(start!==end)ctx.fillText(String(end),x(end),h-6,46);
    ctx.strokeStyle=ctx.fillStyle=color;ctx.lineWidth=1.7;ctx.beginPath();
    pts.forEach(([a,v,gap],i)=>i&&!gap?ctx.lineTo(x(a),y(v)):ctx.moveTo(x(a),y(v)));ctx.stroke();
    for(const [a,v] of pts){ctx.beginPath();ctx.arc(x(a),y(v),pts.length>40?1.7:3,0,2*Math.PI);ctx.fill()}
    canvas.onpointermove=e=>{
      const [a,v]=pts.reduce((best,p)=>Math.abs(x(p[0])-e.offsetX)<Math.abs(x(best[0])-e.offsetX)?p:best);
      tile.foot.textContent=card.hint+' · '+a+' → '+fmt(v,card.unit)
    };
    canvas.onpointerleave=()=>{tile.foot.textContent=card.hint};
  }
  const resize=new ResizeObserver(entries=>{
    for(const {target} of entries)drawLine(tiles.find(t=>t.plot===target))
  });
  tiles.forEach(t=>resize.observe(t.plot));
  function renderCard(tile,card,empty){
    const {h,value,plot,foot}=tile,{data,style,unit}=card;
    tile.card=card;h.textContent=card.title;plot.replaceChildren();plot.dataset.empty=empty;
    const matrix=style==='bars'&&data.length>8;
    plot.classList.toggle('fieldMatrix',matrix);
    plot.classList.toggle('fieldNamed',matrix&&data.length<=16&&data.some(([k])=>/\D/.test(k)));
    value.textContent='';foot.textContent=data.length?card.hint:'';
    if(!data.length)return;
    if(style==='line'||style==='heat'){
      value.textContent=style==='heat'?data.length+' × 8':card.missing?'未测':fmt(data.at(-1)[1],unit);
      const canvas=el('canvas');canvas.setAttribute('aria-label',card.title+' · '+data.length+' 个采样');
      plot.append(canvas);drawLine(tile);return
    }
    const values=data.map(p=>p[1]),lo=style==='bars'?Math.min(0,...values):0;
    const range=style==='bars'?Math.max(0,...values)-lo:0;
    for(const [k,v] of data){
      const bar=style==='bars',line=el('div',bar?'fieldLine':'fieldFact');
      line.append(el('span','',k));
      if(matrix){
        const scale=Math.abs(v)/Math.max(-lo,range+lo,1e-12);
        const hue=v<0?'176,76,32':'17,105,177';
        line.style.background='rgba('+hue+','+(.04+.9*scale)+')';
        line.style.color=scale>.61?'#fff':'#152c41';
        line.title=k+' · '+v
      }else if(bar){
        const track=el('i'),fill=el('b',v<0?'neg':'');
        fill.style.left=(Math.min(0,v)-lo)/(range||1)*100+'%';
        fill.style.width=Math.abs(v)/(range||1)*100+'%';
        track.append(fill);line.append(track);line.title=k+' · '+v
      }
      const amount=bar?fmt(matrix?Number(v.toPrecision(3)):v,unit):String(v);
      line.append(el('strong','',matrix&&amount.length>8&&unit!=='%'?v.toExponential(1):amount));plot.append(line)
    }
    if(matrix)foot.textContent=data.length+' 项 · 蓝正橙负 · 悬停查看原值'
  }
  let list=[],connection='',active='',rendered='';
  function draw(){
    const auto=model.value==='auto',latest=latestId(list),id=auto?latest:model.value;
    model.options[0].textContent='自动 · '+names[latest];
    // 舞台回执没有推理编号，可能晚于面捕等采样到达。独立显示，不抢占四图。
    const stage=auto&&list.findLast(r=>r.channel==='stage');
    const receipt=stage?.phase==='result'?stage:null;
    const status=receipt?(id==='stage'?'':'Live2D · '+VivianField.stamp(receipt.time)+' · ')+
      '独立回执 #'+receipt.seq+' · '+(FieldModels.actions[receipt.values.action]||'动作未上报')+
      ' · '+(receipt.values.rendered===1?'已绘制':'未确认绘制'):'';
    if(active!==id){
      active=id;shrink();rendered='';
      html.classList.toggle('fieldDetail',id!=='bge');
      events.replaceChildren(...filters(id).map(([k,v])=>new Option(v,k)));
      events.disabled=events.length<2;
      if(id==='bge'){
        for(const tile of tiles){tile.plot.replaceChildren();tile.card=null;tile.value.textContent='';tile.foot.textContent=''}
        time.textContent='';
      }
    }
    if(id==='bge'){
      if(note.textContent!==status)note.textContent=status;
      return
    }
    const followStage=auto&&id==='stage';
    const state=describe(followStage?list.filter(r=>r.channel!=='stage'||r.phase!=='result'):list,id,events.value);
    const {row,cards,phase,detail}=state;
    const watchReceipt=followStage&&state.type==='infer'&&row?.phase==='done';
    const signature=[connection,id,events.value,row?.seq,receipt?.seq,state.receipt?.seq,list[0]?.seq].join('|');
    if(rendered===signature)return;
    rendered=signature;
    time.textContent=row?VivianField.stamp(row.time):connection?'等待采样':'等待连接';
    const reason=!connection?'等待工作台连接':!row?'等待'+names[id]+'事件':state.bad?'本次'+phase:'本次未上报此项';
    const indicator=row?[phase,'事件 #'+row.seq,row.values.opid?'计算 #'+row.values.opid:'',
      Number.isFinite(row.values.ms)?fmt(row.values.ms,'ms'):''].filter(Boolean).join(' · '):reason;
    note.textContent=names[id]+'　'+indicator+(row?'　'+detail:'');
    if(status||watchReceipt)note.textContent+='　'+(status||'等待动作回执');
    tiles.forEach((t,i)=>renderCard(t,cards[i],reason))
  }
  model.onchange=()=>{active='';draw()};
  events.onchange=()=>{model.value=active;shrink();draw()};
  // 主动选择编码类型、层或头后，保持正在检查的 BGE，不受新进来的其他模型事件影响。
  for(const id of ['encodingFilter','layer','head'])$(id).addEventListener('change',()=>{
    model.value='bge';draw()
  });
  return {update(rows,chosen,reset=false){
    list=rows;connection=chosen;
    if(reset){shrink();rendered=''}
    draw()
  }}
}
