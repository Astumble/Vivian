# VivianAgent 版本记录

## 0.8.3 · 2027-01-02 · Windows x64 单产品修订

- [当前发行](https://github.com/Astumble/Vivian/releases/tag/v0.8.3-agent) 使用 `v0.8.3-agent`，沿用 2027-01-01 的 0.8.3 产品版本。主程序可以独立启动，当前源码树和下载包均只交付 VivianAgent。去除独立调试工具、联动接口及实验数据。
- 自有代码、编译产物和原创文档采用[非商业使用与来源标注许可](LICENSE)。增加[项目来源](THIRD_PARTY_NOTICES.md)与[免安装包依赖清单](docs/DEPENDENCIES-0.8.3.md)。
- 运行包附带 CPython 3.14.7、Qt for Python 6.12.0、Node.js 26.13.1 和本地 BGE 模型。源码需要自行构建。升级前请备份工作区及 0.8 数据，完整解压到新目录。

## 验证和已知限制

在新解压目录、隔离数据和精简 PATH 下，已核对离屏窗口启动、正常退出、本地 BGE 推理、模拟服务对话和记忆检索。另通过 36 项离线检查和 7 项画布测试，其中一项基准检查在独立测试副本中另备数据。没有使用真实在线模型、外接设备或全新安装的 Windows 验证。

远距离缩放时工作流卡片可能暂时缺失。改写问题或追问历史时，旧决定可能排在新决定之前。请结合来源核对。

## 历史版本

- 2027-01-01 · [0.8.3 原始标签](https://github.com/Astumble/Vivian/tree/v0.8.3) 改进会话内原文选择和决定有效性识别。当前下载以单产品修订为准。
- 2026-12-29 · [0.8.1](https://github.com/Astumble/Vivian/releases/tag/v0.8.1) Windows 源码。
- 2026-12-19 · [0.1.0](https://github.com/Astumble/Vivian/tree/v0.1.0) 首次导入。
- [早期完整变更记录](https://github.com/Astumble/Vivian/blob/43ec23636b6fc3a61efcaa6d245bb6027f9f8745/CHANGELOG.md)保留在原始提交中。回退前先在独立副本核对数据兼容性。旧版使用其当时随附的条款。
