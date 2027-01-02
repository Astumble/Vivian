# VivianAgent 0.8.3

VivianAgent 是 Windows 桌面工作台，可以把笔记、对话和任务串成工作流，并在本机检索已保存的问答。

**[下载 Windows x64 免安装包（466.7 MiB）](https://github.com/Astumble/Vivian/releases/download/v0.8.3-agent/VivianAgent_0.8.3_20270101_win-x64-portable.zip)**　[运行包校验文件](https://github.com/Astumble/Vivian/releases/download/v0.8.3-agent/VivianAgent_0.8.3_20270101_win-x64-portable.zip.sha256)　[发行页](https://github.com/Astumble/Vivian/releases/tag/v0.8.3-agent)

1. 将整个 ZIP 解压到可写的新目录。升级前请先备份工作区，0.8 系列可能共用本机数据目录。
2. 打开 `Vivian_0.8.3_20270101_win`，双击 **Vivian.exe**。请保留包内所有子目录。启动器未做代码签名。
3. 本地检索模型已随包提供。打开“查记忆”可检索当前项目保存的问答，回复下的“记忆来源”可查看关联内容。在线对话需自行配置 DeepSeek 密钥，使用外部服务可能产生费用。请勿转发配置过密钥的目录。

适用于支持 .NET Framework 与 Qt WebEngine 的 Windows x64。工作台已带 Python、Qt、Node.js。语音、角色、面捕、训练和离线基准评估所需的额外资源须自行准备。

## 使用许可和来源

**源码公开，仅限非商业使用，二次开发须标注来源。** 未获另行书面授权，不得用于商业产品、收费服务或营利性业务。修改时保留作者、项目名称、原仓库地址及许可，说明主要改动。向他人提供时，请在 README 和适用的产品说明、帮助或关于页等显著位置标注。

> 本项目基于 [Astumble 的 VivianAgent](https://github.com/Astumble/Vivian) 二次开发。原仓库为 https://github.com/Astumble/Vivian 。主要改动为……（请填写实际内容）。

[许可全文](https://github.com/Astumble/Vivian/blob/v0.8.3-agent/LICENSE)只覆盖权利人有权授权的部分。直接采用或适配了 [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness) 和 [AI News Radar](https://github.com/LearnPrompt/ai-news-radar)，本机检索使用 [BAAI BGE](https://huggingface.co/BAAI/bge-small-zh-v1.5) 的 [Xenova ONNX 转换版](https://huggingface.co/Xenova/bge-small-zh-v1.5)。第三方组件保留各自许可。详见[项目与素材来源](https://github.com/Astumble/Vivian/blob/v0.8.3-agent/THIRD_PARTY_NOTICES.md)和[逐包依赖清单](https://github.com/Astumble/Vivian/blob/v0.8.3-agent/docs/DEPENDENCIES-0.8.3.md)。

## 开发者源码

[下载源码 ZIP](https://github.com/Astumble/Vivian/releases/download/v0.8.3-agent/VivianAgent_0.8.3_20270101_win-source.zip) · [源码校验文件](https://github.com/Astumble/Vivian/releases/download/v0.8.3-agent/VivianAgent_0.8.3_20270101_win-source.zip.sha256) · [构建说明](https://github.com/Astumble/Vivian/blob/v0.8.3-agent/windows/Vivian_0.8.3_20270101_win/README.md)

源码 ZIP 和 GitHub 自动生成的 `Source code` 均需自行构建。若要直接运行，请选上方的免安装包。`.zip.sha256` 是校验用的文本文件。可在 PowerShell 执行 `Get-FileHash -Algorithm SHA256 .\VivianAgent_0.8.3_20270101_win-x64-portable.zip` 并与同名校验文件对照。校验源码时换成源码包的文件名。

## 验证和已知限制

在新解压目录、隔离数据和精简 PATH 下，已核对离屏窗口启动、正常退出、本地 BGE 推理、模拟服务对话和记忆检索。另通过 36 项离线检查和 7 项画布测试，其中一项基准检查在独立测试副本中另备数据。没有使用真实在线模型、外接设备或全新安装的 Windows 验证。

远距离缩放时工作流卡片可能暂时缺失。改写问题或追问历史时，旧决定可能排在新决定之前。请结合来源核对。

[版本记录](CHANGELOG.md) · [当前源码](windows/Vivian_0.8.3_20270101_win/) · [贡献说明](CONTRIBUTING.md) · [发布规范](GitHub版本管理和上传规范.md) · [历史发行](https://github.com/Astumble/Vivian/releases)
