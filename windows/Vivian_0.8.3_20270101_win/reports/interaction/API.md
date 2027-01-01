# 本机交互接口 v1

[主模型和舞台接入说明](../../contracts/interaction_v1/README.md) · [主模型工具 JSON Schema](../../contracts/interaction_v1/agent.schema.json) · [语音与动作 JSON Schema](../../contracts/interaction_v1/stage.schema.json)

## 入口与信任边界

工作版桌面宿主 `app/native_app/commercial.py` 在已有回环服务挂载 `POST /desktop/interaction`，复用 `X-Fusion-Session` 会话校验。只从当前受信任的本地桌面调用。前端使用原有 `post` 方法。不要将会话令牌、Stage 密钥或语音服务令牌写入项目或模型消息。

```json
{"version":1,"op":"state.get","args":{}}
```

请求严格包含这三个字段，`version` 为整数 1，`args` 为对象。成功含 `ok=true`、`version=1` 及操作结果。业务错误返回 `ok=false` 与 `error`。通过 `state.get` 查看 `running` 和 `logs`。运行时另有 `flags`、`prefs`、`limits`、`input`、`output`、`task`、`stage`、`studio`、`library`、`decision`、`caption`、`desktop`、`resources`。后台操作的成功应答表示已提交，完成情况以状态和记录为准。

### 运行与交互

| 操作 | 参数与效果 |
|---|---|
| `runtime.start` / `runtime.stop` | 空参数。启动依赖鲸语插件。停用撤销授权，关闭本会话的设备和子进程。禁用插件时也停止。 |
| `doctor` | 空参数。检查本机 CPU 训练适配器、模型和运行库。 |
| `all.stop` | 立即撤销窗口授权，停止收音、播放、预制、预测和转录，向正在运行的主任务与训练发取消请求。 |
| `task.pause` / `task.resume` | 当前播放与桌面步骤。训练使用单独操作。 |
| `settings.set` | 传要修改的字段。开关包括 `dnd,interrupt,gestures,read_aloud,prediction,busy`。`initiative,emotion,motion,memory,predict` 范围 0–1。`cooldown` 为 0–3600 秒，`length` 为 20–2000 字，`pause_ms` 为 200–2000 毫秒。质检参数见下表。 |
| `dialog.decide` | `text`，可带 `addressed,finished,busy,playing,task,recent,hits,repeated`。返回判断、理由、动作、强度和预测积极性，不执行动作。 |
| `dialog.correct` | `text`。执行本机控制或更正。仅明确开启的唤醒及按住模式具备自动发送能力，本机手动纠正不会自动送给模型。 |
| `dialog.send` | `text,note,confirm=true`。向当前项目的指定笔记提交 Vivian 正式回合，返回 `turn`。 |
| `memory.query` | `query`，转原本机记忆权限查询。 |
| `memory.feedback` | 原本机记忆面板的 `sources,compare,retract` 操作和参数。包括其原有的来源校验、确认要求及项目隔离。 |

`state.get` 的 `decision.source` 在主动提醒时为 `training`、`batch` 或 `desktop`，`outcome` 为 `done` 或 `failed`。用户发起的预制若全部未通过，按失败处理。独立桌面操作仅报告完成，绑定主对话的操作由原回合汇报。任务繁忙和冷却期内暂缓，免打扰、要求安静、停止和对应的撤权会抑制提示。提醒使用固定通用句，默认无朗读。

### 窗口与动作

| 操作 | 参数与效果 |
|---|---|
| `desktop.samples` / `desktop.close` | 新建或关闭两个独立练习窗口。 |
| `desktop.exclude` | `kind=app/title,value,enabled,confirm=true`。按应用名或标题关键词维护项目内的额外禁止规则，最多 64 条。变更会先停止当前桌面操作。 |
| `desktop.select` | 5 秒后仅取当时一个前台窗口，筛除敏感目标。绑定进程、线程、进程创建时间、应用、标题和窗口类型。 |
| `desktop.observe` | `window` 为本机返回的临时编号。可选 `preview,ocr`。返回客户区尺寸、控件编号、类和区域。只有本地控制台可取得控件标题、打码 PNG 或 OCR 内容。 |
| `desktop.zone` | `window,rect=[左,上,右,下]`，单位为目标客户区像素。重叠控件排除，已有审批失效。 |
| `desktop.authorize` | `windows,level,batch,agent,confirm=true`。最多 6 个选定窗口。L0 观察、L1 指导、L2 执行。`batch` 允许本组低风险步骤连续执行，`agent` 单独授予主 Agent 使用权。600 秒到期，完成、拒绝或异常后撤权。 |
| `desktop.plan` | `steps` 为 1–16 项数组。L0/L1 只返回指引，执行级别需要授权。每步重查目标和焦点，再观察结果。每个待确认步骤有一次性令牌。L3 始终需逐项确认。 |
| `desktop.confirm` | `token,allow`。拒绝即撤权。暂停、纠正、重授权或超时后旧令牌失效。 |
| `desktop.correct` | `steps`。撤销授权并保留界面修订草稿。另可用 `dialog.correct` 更正下一条输入。 |
| `desktop.stop` | 停止并清除窗口列表和审批。 |

例如，先切换到已明确授权的窗口，再向编号为 11 的可编辑控件输入一行文字。下列窗口号仅为占位符。

```json
{"version":1,"op":"desktop.plan","args":{"steps":[
  {"action":"switch","window":"example"},
  {"action":"type","window":"example","target":"11","text":"第一段"}
]}}
```

`click` 使用窗口和控件编号。`type` 限 1–160 个可见字符。`key` 限 `left,right,up,down,home,end,backspace,enter`。`scroll` 的 `amount` 为正负 1–5 格。对未知按钮、回车、退格和高风险内容要求 L3 确认。仅对支持的原生控件定向发送 Windows 消息，不提供任意命令、全局坐标点击或操作审批窗口的接口。练习窗口在自有输入队列激活，普通窗口必须通过真实前台校验。

### 语音输入与合成

实际录音链路使用本地 Silero VAD 判断人声，配合播放参考信号消除相关回声。模型不可用时保留自适应能量端点。唤醒和回声比对均在本机完成，默认名额外接受 Paraformer 常见的「微微安」转写，自定义唤醒词不扩展为其他称呼。语音草稿与最终对话分离。安静场景的判断可返回 `keep_draft=true`，仅保留草稿，不自动提交。

| 操作 | 参数与效果 |
|---|---|
| `listen.start` | `mode=ptt/wake/duplex,wake,confirm=true`。`auto_send=true` 必须额外提供 `note,confirm_send=true`，且仅限前两种模式。 |
| `listen.hold` / `listen.mute` | 前者传 `held`，后者立即停止本机采集并清空草稿。默认不启动设备。 |
| `output.set` | `enabled`，开启需 `confirm=true`，只控制本会话。 |
| `speech.say` | `text` 最多 2000 字。可选 `style`、试听版本 `version`、单条云端同意 `consent`。版本试听不走云服务。 |
| `speech.stop` | 停止当前语音和相关预生成。 |
| `cloud.set` | `enabled,confirm,style,local_budget`。开启时锁定当前档案、角色、版本、参考音和表达方式。时限 1–60 秒，默认 8 秒，预生成等待与本地重试共用每段预算。 |
| `batch.start` / `batch.stop` | 启动时可选 `texts` 和 `style`。默认九句，最多 24 句，本机去重并预制候选。停止时可传 `task` 校验任务号，暂停中也可立即停止。 |
| `batch.pause` / `batch.resume` | 传 `task=output.batch.id`。暂停先进入 `pausing`，当前句完成后变为 `paused`。恢复后按新顺序继续。 |
| `batch.next` | 传 `task` 和 `text`。只移动 `output.batch.pending` 中已有的句子到队首。已开始、已完成和过期任务均拒绝。 |
| `cloud.reserve` | `texts,confirm=true`。当前会话最多 24 句，每条 1–72 字，明确授权后供主对话完全相同的最终回复单次使用。要求已开朗读、无免打扰、已绑定当前档案自然表达方式的同音色服务。空列表用于撤销。 |

合成优先级为同档案已批缓存、同回合准确匹配的合格预测、本机 GPT-SoVITS、已授权云服务、保留文字和表情。实时合成满 2 秒可触发一次过渡动作。有同版本已批的「请稍等一下。」时可播放一次，当前内容与其相同则略过。合成子进程独立，单次推理另有 240 秒保护。已授权的限时语段到时切换，取消或更换角色后迟到结果不得播出。开启主对话自动朗读后后台预热。

云端由宿主进程环境变量 `VIVIAN_VOICE_URL`、`VIVIAN_VOICE_ID`、可选 `VIVIAN_VOICE_KEY` 提供。仅接受无账号、查询串和片段的 HTTPS 地址。先在控制台绑定，再对当前文本单独确认。主对话、训练、预制和预测不会隐式同意。每段最多一次 HTTPS POST，仅提交 `{"text":"…","voice":"…","format":"wav"}`，令牌使用 Bearer，响应须为 200 和 `audio/wav`，上限 8 MiB，经过同样的本机内容和音色质检。连接超时 12 秒。外部供应商需自行满足此协议。验收仅使用显式测试构造器的 `127.0.0.1` 回环服务。

### 工作台与学习

| 操作 | 参数与效果 |
|---|---|
| `voice.select` / `voice.load` | 前者传 `name` 和可选 `binding`。创建或切换档案。后者加载绑定的已入库 Live2D 角色。 |
| `voice.inbox` / `voice.import` | 前者列出实际项目收件箱，后者传 `filename,rights=true`，可选 `denoise,normalize`。只接收目录中的 WAV 文件名。 |
| `voice.transcribe` / `voice.listen` / `voice.reference` | 传 `clip`。转录可选 `lang`。设为参考须经审核且时长合规。 |
| `voice.label` | `clip,text,lang,emotion,approved`。语言 `zh,en,ja`。 |
| `train.start` | `gpt_epochs,sovits_epochs,batch_size`，默认 2、2、1。返回 `task`。 |
| `train.control` | `task,action=pause/resume/cancel`。已结束的任务恢复时返回新任务号。 |
| `train.activate` | 传 `version,confirm=true` 启用新版本。省略版本则回到上一版。 |
| `library.page` | `page` 从 0 开始，`query` 为原文片段，`status=all/approved/pending/review` 分别选全部、正式、未批或存疑。先按当前档案和筛选条件过滤，返回命中总数 `total` 和每页至多 24 条 `rows`，不返回内部路径或文件摘要。 |
| `library.regenerate` | 传 `item`，校验当前档案、角色、版本和参考音。强制用原文、原表达方式和新随机种子本地合成，至多两次。输出写新候选，原文件和状态不变。无播放、云调用或自动批准。进度和取消复用 `output.batch` 和 `batch.stop`。 |
| `library.check` / `library.listen` / `library.approve` | `item` 指候选编号。复核会重新识别并产生新候选。人工批准需 `confirm=true` 且所有检测通过。 |
| `settings.set` 质检 | `snr` 6–45、`clip` 0–0.02、`min_db` −60 至 −20、`max_db` −16 至 −1、`similarity` 0.3–1、`speaker` 0.1–1、`pause` 0.25–4 秒。改变阈值使原批准结果不能直接播放。 |
| `predict.train` / `predict.rank` | 前者后台训练并加载，后者以 `query` 返回候选排序。无相关候选可返回空列表。反馈与留出集重叠时缩小评估集，`heldout=0` 时 `accuracy`、`baseline` 为 `null`。 |
| `predict.feedback` | `query,answer,positive,confirm=true`，仅使用明确提交的本地例子。 |
| `predict.prepare` | `query,style`。需启用预测。当前回合手动确认时使用完全匹配的候选。 |

已通过审核的完整句子可以出现在更长回复中。优先匹配独立句界，保留未命中部分和原文顺序。逗号、否定短语或小数点不能作为任意截取后半句的依据。取消合成后，播放与授权立即失效。私有推理进程可用约 5 秒清理当前生成以尝试保留热模型，超时会终止该进程，后续按需重载。

## 对话、工作流和时间线

控制台 `state.get` 的 `stage` 对象和获准的 Agent 状态结果都包含 `expression`、`affect`、`motion_remaining_ms` 和 `mouth_remaining_ms`。前两项为动作场景和衰减的情绪值，后两项按舞台时钟分别计算。动作可以先于语音结束。舞台的就绪标志由客户端心跳决定，收到事件不保证此时已有渲染窗口。详见[鲸语接口](../live2d/API.md)。

控制台 `output.headroom` 可读取预生成的最近调度决定。尚未触发时为空对象。已有记录时，`limit` 为本轮最大候选数量，`reason` 为本机解释，`available_mib` 和 `cpu_percent` 为可用时的系统总量采样。它不会终止已经确认的合成。控制台 `output.reserved` 列出主对话仍可单次匹配的公开短句。Agent 无权获取该清单或配置语音服务。

`interaction.audio.Player` 在输出时钟前进后向鲸语发送 `speech.sync`。可选 `played_at_ms` 为本机 Unix 毫秒整数，代表这段音量包络首样本实际播放的时刻。递交较晚时，舞台按经过的时间对齐。已结束的包络会被抑制。若与已有动作叠加，口型时间起点取舞台数据中的 `started + voiceStart`，无偏移时取 `started`。单独读取 `player.active` 只能说明播放器开始处理当前段。确认同步时还需当前序号的新包络，以及成功且未被抑制的舞台回复。暂停恢复会分配新的动作编号，并沿用到本回合后续句。

`vivian.py` 在获准的记忆检索后绑定当前工作台任务。`tool_bridge.py` 复用审批和取消边界。`stage_tool.py` 只在启用时注入 `harness/vivian/interaction-tool.mjs`。模型只能请求 `state.get`、`desktop.observe`、`desktop.plan`、`desktop.stop`、`speech.stop`、`speech.predict`。本机权限不可由模型扩展。模型的窗口观察只返回编号、控件类型和位置，不提供截屏、OCR、窗口标题或输入框内容。工作流仍需步骤审批与工具审批。

每个前台任务包含任务号、回合、角色、独立代次和取消事件。播放段有单独编号。默认代理仅在 `TurnFinished` 的结束原因是 `completed` 且用户开启朗读时提交最终文字。预测、监听草稿和未确认的预制内容不记入聊天历史。

播放使用实际输出时钟。Windows 有声模式优先 WASAPI，失败回退 waveOut。静音模式使用独立单调时钟。把每段音量包络发送给鲸语 `speech.sync`。动作和情绪复用 `motion.perform`、`emotion.set`，暂停或中止使用 `motion.stop`。同回合重启口型时使用新的动作编号。舞台角色不符会阻止继续播放。参考 [鲸语 v1](../live2d/API.md) 和 [原合同](../../contracts/v1/README.md)。
