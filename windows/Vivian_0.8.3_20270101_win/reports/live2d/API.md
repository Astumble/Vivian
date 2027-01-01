# Live2D v1 本地接口

[参数清单](methods.json) 由 [contract.py](../../app/native_app/live2d/contract.py) 导出，含 40 个可供工具使用的操作。`?` 表示可选项。另有两项仅供本机界面使用。各入口调用同一个工作区中的 [Room](../../app/native_app/live2d/room.py)。

## 三种入口

**工作台与工作流** 在桌面启动的默认 Vivian 和使用 Vivian 的工作流步骤中，工具名为 `live2d`，输入必须包含 `op` 字符串和 `args` 对象。保留原有工作流步骤审批和每次工具审批。示例每行是一轮独立工具请求。

```jsonl
{"op":"api.help","args":{}}
{"op":"runtime.start","args":{}}
{"op":"pet.set","args":{"enabled":true}}
{"op":"motion.perform","args":{"scene":"greet","intensity":0.7}}
{"op":"state.get","args":{}}
{"op":"speech.sync","args":{"duration":2.4,"envelope":[0,0.8,0.2,0.7,0.3,0]}}
{"op":"motion.stop","args":{}}
```

工具使用实际回合编号，忽略调用者自填的动作回合。工具只传意图，参数插值在本机完成。每次执行只能使用宿主已批准且尚未消费的调用号。取消回合会停止本回合控制的时间轴并请求取消其提交的作业。已完成的项目变更保留。未经批准不会执行。禁用鲸语插件时服务拒绝请求。工具不回传舞台端口、窗口明细、关键帧或图片。注意允许工具会让模型看到相应的结构化结果，如角色名、图层名称和数值状态。请避免在名称和参数中填写敏感信息。

**本机控制台** 在交互页的动作标签展开“本机接口调试”，选择 `motion.perform`，文本框只填 `{"scene":"think"}`。本机操作直接作用于当前项目。用 `api.help` 可查看可用操作。`runtime.stop` 后，如需恢复可点击“重新连接”。

**桌面宿主** Qt 页面带当前桌面会话凭证向 `POST /desktop/jingyu` 发送 JSON。只接受本机会话，不提供公网服务。不要将凭证放入提示词或传给外部程序。

```json
{"action":"v1","op":"motion.perform","args":{"scene":"success","text":"做完了，但有些难过","turn":"t1"}}
```

Python 内部使用 `room.call("motion.perform", scene="think")`。先从已启动的桌面实例获取 room，单独构造的 Room 仅能驱动所属的新会话，必须由 Qt 宿主挂载才能显示桌宠。测试和批量制作可参考 [build.py](../../qa/live2d/build.py)，退出时调用 `room.close()`。`room.call` 会抛出参数错误，桌面 `room.request` 将错误转为 `{"ok":false,"error":"…"}`。Harness 只向模型返回简短错误以减少信息暴露。

## 回执、任务与版本

成功时有 `ok=true` 和 `version=1`，后者为接口版本。动作可返回 `seq`、`decision` 或 `suppressed=true`。异步作业返回 `task`、`status`、`progress`、`attempt`、`checkpoint`、`error`，结束时读 `result`。`ok=true` 只确认请求被处理，作业状态仍可能为 pending 或 failed。

- 操作参数内可加 `request_id`，最长 44 位。标识以英文字母或数字开头，后续可含短横线和下划线。其他常用标识最长 48 位。对于同步操作，进程内保留最近 256 个带编号的结果。异步作业将 `req-<request_id>` 存在项目内，同参数重试可跨启动找回同一作业。不同动作请用不同编号。轮询状态不要反复使用相同的同步请求编号。
- `task.list` 返回最近 15 个作业。`task.status`、`task.cancel`、`task.resume` 均传 `task`。一个串行工作线程执行制模和训练，不占用实时动作队列。队列最多接收 12 个在途新作业。
- 遇到 queued 或 running 等待后轮询。done 表示成功。pending 要先补素材、完成用户审核或纠正配置。cancelled、interrupted、failed 和 pending 可恢复。取消为异步请求，需再查最终状态。恢复训练会检查数据、种子、父版本及反馈是否一致。制模沿用已完成的图层和绑定版本，重新执行中断步骤。不会从半个编译文件继续。
- 图层编辑和新导入创建新版本。物理或角色规格变化使当前绑定和编译失效。已入库的 library 指针单独保留。编译前的审核只适用于当前图层版本。编译后视觉审查一直标为 required。

## 角色与图层

下表的 `character` 是角色编号。`fish` 只读，加载时代表鲸语配置中的大肥鱼。项目素材使用相对路径，不接受绝对路径、父目录、链接、隐藏路径或指向 VivianLive2D 内部输出的素材路径。输入文件最大 200 MiB，画布每边最大 4096，最多 160 层。PSD 还限制宽 × 高 × 层数不超过 1.8 亿。

| 方法 | 参数与行为 |
| --- | --- |
| `character.create`、`character.get` | `character`，创建或查看本项目角色及各版本指针 |
| `character.list` | 无参数，列出大肥鱼和项目内各角色 |
| `character.configure` | `character, tier`，选择 `head` 或默认 `fullbody` |
| `layer.generate` | `character, backend?, source?`。`fixture` 读取本机测试 PSD 及映射，默认 `external` 从项目收件目录获得素材或按宿主插件返回值处理 |
| `layer.import` | `character, source`，接收 PNG、JPG、JPEG 或平铺像素层 PSD，产生新的整组图层 |
| `layer.create` | `character, source, role, group?, visible?, clip?`，新增同尺寸 PNG 或 JPG，首层确定画布 |
| `layer.split` | `character, index, box, role`，`box=[左,上,右,下]`，右、下边界不含，单位为像素 |
| `layer.edit` | `character, index`，可选 `role, group, opacity, dx, dy, position, visible, clip`。透明度为 0 到 1 的倍数，偏移为整数像素，图层和顺序从 0 开始，clip 指向遮罩层或用 -1 移除 |
| `layer.redo` | `character, index, source?`，提供同尺寸替换图片，缺省恢复该层最初像素 |
| `layer.list`、`layer.check` | `character`，返回图层角色、范围、空层、基础角色缺失项和 revision。绑定阶段还有完整质检 |
| `physics.set` | `character, enabled`，布尔值决定加载含物理或无物理的预览入口 |
| `model.bind`、`model.build` | `character, mode?`。默认 `analytic`，`tha4` 必须先人工确认当前图层。build 在没有匹配绑定时先执行绑定 |
| `model.preview`、`model.register`、`model.load` | 均传 `character`。依次用于显示本次编译版本、把预览版记入角色库、加载已入库版本或大肥鱼 |
| `model.inspect`、`model.parameters` | 查看当前角色能力。后者支持 `offset` 分页，每页最多 64 项，含名称、范围、默认值和可控性 |
| `model.calibrate` | `gain?`，不传时读取，传入 0.15 到 1 保存当前角色动作幅度 |

示例中可对带 `request_id` 的作业查 `req-…`，其余异步作业使用响应中的实际编号。每次等待上一步完成再提交依赖项。这里使用新的测试角色，不会替换大肥鱼文件。

```jsonl
{"op":"character.create","args":{"character":"lab1"}}
{"op":"layer.generate","args":{"character":"lab1","backend":"fixture","request_id":"lab1_parts"}}
{"op":"task.status","args":{"task":"req-lab1_parts"}}
{"op":"layer.check","args":{"character":"lab1"}}
{"op":"physics.set","args":{"character":"lab1","enabled":true}}
{"op":"model.bind","args":{"character":"lab1","mode":"analytic","request_id":"lab1_bind"}}
{"op":"task.status","args":{"task":"req-lab1_bind"}}
{"op":"model.build","args":{"character":"lab1","request_id":"lab1_compile"}}
{"op":"task.status","args":{"task":"req-lab1_compile"}}
{"op":"model.preview","args":{"character":"lab1"}}
{"op":"model.register","args":{"character":"lab1"}}
{"op":"model.load","args":{"character":"lab1"}}
{"op":"model.load","args":{"character":"fish"}}
```

本机界面专用的 `layer.image(character,index?)` 返回合成图或单层缩略图。`layer.approve(character,revision)` 只能由用户确认自己核对过的当前图层。两项都不向 Agent 和工作流开放。

### 本地生成后端

默认 `external` 不会联网。缺少输入时作业进入 pending。把素材放入工作区 `Live2DInbox/<character>.psd` 或提交时指定的 source，然后恢复。已有生成服务可由可信宿主在构造 `Room(workspace, layer_provider=provider)` 时注入本地回调。LLM 不得指定回调代码、模块路径、程序命令或服务地址。

```python
def provider(character, source, cancel):
    if cancel.is_set():
        return None
    # 宿主只返回已落在工作区内的相对路径，未完成时返回 None。
    return source
```

回调运行在后台线程。慢任务应定期读取消标志。返回路径会再做范围、链接、扩展名和大小检查。测试覆盖无素材、路径越界、恢复到本机 PNG，未接外部图像生成服务。

## 动作与训练

| 方法 | 参数与行为 |
| --- | --- |
| `runtime.start`、`runtime.stop`、`state.get` | 无参数。分别启动舞台、停止舞台和桌宠、查询是否就绪及当前决策。返回 `expression` 场景、`affect` 情绪值、`motion_remaining_ms` 动作剩余毫秒和 `mouth_remaining_ms` 口型剩余毫秒。关舞台后仍可管理后台作业 |
| `pet.set` | `enabled`，需要舞台已启动。真正显示要等宿主创建窗口并收到帧 |
| `emotion.set`、`motion.perform` | 均支持 `scene, intensity, text, turn, busy, valence` 可选字段，短文本最长 512 字，情绪值 -1 到 1，动作强度 0 到 1。busy 是布尔值 |
| `motion.stop` | `turn?`，有编号时只终止对应回合，旧包随后被拦截。省略时本机控制台停止当前动作 |
| `speech.sync` | `duration, envelope, scene?, turn?, played_at_ms?`。时长 0.2 至 60 秒，2 至 1200 个等间隔归一化音量值。省略 scene 且同回合动作仍有效时保留表情和动作并叠加口型。可选的播放起点为本机 Unix 毫秒整数，按该段首个音量采样实际播放的时刻计时，已结束的语音不再补播 |
| `training.start` | `seed?, incremental?`，默认种子 31，非负 31 位整数。增量训练需先记录反馈 |
| `training.feedback` | `action`，对上次有效决策写入期望类别 |
| `training.history`、`training.activate` | 获取活动版和历史摘要，或用 `id` 切换本地权重 |
| `training.mode` | `mode` 可选 `auto`、`rules`、`network` |
| `training.infer` | `features?`，传 16 个归一化数值可脱离舞台推理，省略则使用上一决策输入 |

场景顺序为 `greet, think, work, success, failure, comfort, idle, quiet`。对应的动作输出顺序为 `welcome, ponder, focus, cheer, concern, comfort, observe, still`。16 项特征依次为 8 个场景指示值、情绪正负、激活程度、延续情绪、重复、忙碌、头部能力、视线能力、笑容能力。

同场景在 2.6 秒内重复时抑制。前情约按 14 秒时间常数衰减。静默优先级最高，带回合号的静默阻止后续同回合语音。未映射动作不会直接写入物理、手势或作者表情控制的参数。语音同步接收外部已有的音量包络，未实现声音合成、麦克风采集或音素识别。

## 维护入口

| 负责部分 | 代码 |
| --- | --- |
| 桌面会话、工具审批与逐次执行 | [commercial.py](../../app/native_app/commercial.py) · [工具定义](../../harness/vivian/live2d-tool.mjs) · [ToolBridge](../../app/src/vivian_agent/extensions/agents/tool_bridge.py) · [宿主传输](../../app/src/vivian_agent/extensions/agents/stage_tool.py) |
| 交互页、训练和调试 | [交互页](../../app/src/vivian_agent/ui/app/interaction.js) · [控制面板](../../app/src/vivian_agent/ui/app/live2d.js) |
| 情绪、动作规划与参数控制 | [Director](../../app/native_app/director.py) · [策略](../../app/native_app/live2d/policy.py) · [网络](../../app/native_app/live2d/learning.py) · [播放](../../app/native_app/live2d/player.js) |
| 舞台、角色加载与档案 | [舞台](../../app/native_app/live2d/stage.py) · [档案](../../app/native_app/live2d/profile.py) · [桌宠窗口](../../app/native_app/pet_window.py) |
| 排队、版本和编译 | [作业](../../app/native_app/live2d/jobs.py) · [制模项目](../../app/native_app/live2d/studio.py) · [便携环境执行器](../../app/native_app/live2d/worker.py) |
