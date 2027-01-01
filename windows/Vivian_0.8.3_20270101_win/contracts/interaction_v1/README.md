# Vivian 本机交互 v1 连接说明

[工作版入口](../../README.md) · [完整控制台接口](../../reports/interaction/API.md) · [鲸语接口](../../reports/live2d/API.md) · [既有记忆协议](../v1/README.md) · [结构与实测回归](../../tests/gsv_training/test_interaction_contract.py)

## 给主模型调用

[agent.schema.json](agent.schema.json)描述主对话与工作流中的 `interaction` 工具入参。示例使用虚构的窗口编号。实际窗口编号只能取自已授权的状态结果，每次工具调用仍须通过宿主审批。工具请求只有 `op` 和 `args` 两个字段。

```json
{"op":"speech.predict","args":{"query":"再检查一次"}}
```

`speech.predict` 请求对输入做本地预测。已开启预测、当前音色可用并有足够资源时才可能入队。返回的 `count` 为当时队列长度，不能据此断定合成已完成或通过质检。候选只有在同一回合的最终回复逐字匹配并完成全部检查后才能播放。文字有变，按最终内容重新选择。停止使用 `speech.stop`。角色编号、动作、语音状态和桌面授权范围由 `state.get` 返回。

工具另支持 `desktop.observe`、`desktop.plan` 和 `desktop.stop`。计划最多 16 步，每步重查控件和授权。工具看不到本地预览、OCR 内容、窗口标题、参考音和会话令牌。用户在控制台单独开放窗口后，仍需勾选允许 Agent 使用。审批、训练、麦克风、扬声器和云端授权只在本机控制台管理。

## 给语音、动作和记忆模块接入

[stage.schema.json](stage.schema.json)描述两个方向。语音播放器发送 `speech.sync` 给鲸语，使用真实播放位置生成音量曲线。反向读取状态时，控制台取 `state.get` 的 `stage` 子对象，主模型从获批的状态工具结果取同名字段。场景 `expression`、情绪 `affect`、动作剩余时间 `motion_remaining_ms` 和口型剩余时间 `mouth_remaining_ms` 可以同时读取，两个剩余时间分别按毫秒计算。

```json
{"op":"speech.sync","args":{"duration":2.4,"envelope":[0,0.7,0,0.3,0.2,0],"turn":"offline-sample"}}
```

上例省略 `played_at_ms`，舞台以接收时刻为起点。真实播放器传入首个音量样本播放时刻的本机 Unix 毫秒整数。宿主只接受相对当前时间过去 60 秒以内、未来 100 毫秒以内的值。若语音已经结束，舞台会返回 `suppressed=true`。同回合叠加动作时，口型起点为 `started + voiceStart`，两者单位均为秒。中止动作会使当前动作编号失效。恢复时应沿用播放器分配的新编号。

项目记忆仍通过原有权限检索。草稿由用户确认后才会作为对话提交。若按住或唤醒模式已明确开启本次自动发送，则按该设置提交。预生成不写入对话历史，预测网络仅从单独确认的反馈学习。禁止将预测结果写成用户陈述。

## 调用和验证边界

桌面控制台的 `POST /desktop/interaction` 另有整数 `version=1` 和本机会话校验。鲸语的 `speech.sync` 属于舞台接口。上面的两个样例不能交换入口。两个 JSON Schema 使用 Draft 2020-12，供调用前检查参数及接入测试。它们不分配权限，也不校验当前时间、已批准回合、保留文件名、敏感文本、窗口身份和焦点。运行时由宿主复查这些条件。

在工作版根目录运行以下命令。会检查六个主模型工具操作、五类桌面步骤、拒绝样例、舞台消息和实际返回的动作状态。测试只启动本机临时舞台服务。

```powershell
& .venv/Scripts/python.exe -I -B -X utf8 -m pytest -q tests/gsv_training/test_interaction_contract.py
```

[11 项校验结果](../../reports/gsv_training/interaction-contracts.xml) · [主模型工具与本地预测实测](../../reports/gsv_training/agent-voice-zfo_0ayl/events.jsonl) · [连续对话与渲染实测](../../reports/gsv_training/conversation-7cp2j74_/events.jsonl)
