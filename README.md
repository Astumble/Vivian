# Vivian 0.8.3 · Windows

Vivian 把笔记、对话、记忆检索和工作流放在一个 Windows 桌面工作台里。配套的 VivianInspector 0.1.1 可以查看本机检索过程和相邻版本的文件差异。

**[下载 0.8.3 源码](https://github.com/Astumble/Vivian/releases/tag/v0.8.3)** · [主程序构建](windows/Vivian_0.8.3_20270101_win/README.md) · [监测器构建](windows/VivianInspector_0.1.1_20270101_win/README.md) · [版本记录](CHANGELOG.md)

本版提供 Windows x64 源码，需本机构建。未附安装包、模型权重、私人配置或会话数据库。

## 从源码开始

1. 从发行页下载 `Vivian_0.8.3_20270101_win-source.zip` 和同名校验文件。用 PowerShell 执行 `Get-FileHash -Algorithm SHA256 .\Vivian_0.8.3_20270101_win-source.zip`，核对无误后解压。
2. 保留 [windows](windows/) 下两个同级目录的名称。按构建说明准备 Python 3.14.7、uv、npm、PowerShell 7 和 BGE 中文模型。主程序和监测器各建一个虚拟环境。
3. 在工作台使用“查记忆”可进行本机检索。在线对话需单独配置服务并确认数据范围与费用。语音、角色和设备能力依赖相应授权与资源。

## 如何读图

![年度合成数据导入后，监测器显示 1,001 个会话和 1,024 个可见节点](docs/releases/v0.8.3/annual.jpg)

图一是查询前的现场。1,000 个合成历史会话共 50,000 轮，另有一个空白提问会话。右上角的 1,024 是本次可见轮数。每个蓝点代表一轮对话的向量投影，细线连接同一会话中的相邻轮次。

![一次查询的投影与关联节点](docs/releases/v0.8.3/random-27.jpg)

图二是一次本机检索。橙色标记问题，绿色标记返回的证据。这次检索用时 152.5 毫秒，右上角的 3 FPS 是图形刷新读数。两者反映不同环节，单张图不能说明持续交互性能。测试使用合成材料和本机模拟回复，未评测外部模型回答质量。

## 已知问题

大图刷新可能掉帧，工作流在远距离缩放时可能出现卡片缺失。改写提问时仍可能把旧决定排在最新决定之前。升级前请备份自己的工作区。旧版与新版可能共用 0.8 数据目录，建议先用隔离副本验证。

[上一公开版 0.8.1](https://github.com/Astumble/Vivian/releases/tag/v0.8.1) · [所有发行版](https://github.com/Astumble/Vivian/releases) · [全部标签](https://github.com/Astumble/Vivian/tags) · [发布规范](GitHub版本管理和上传规范.md) · [贡献说明](CONTRIBUTING.md)

仓库根目录早期开发树仅供追溯。当前桌面程序的入口在 [windows/Vivian_0.8.3_20270101_win](windows/Vivian_0.8.3_20270101_win/)。
