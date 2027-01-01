# Vivian 0.8.3 · Windows

Vivian 把笔记、对话、记忆检索和工作流放在一个 Windows 桌面工作台里。配套的 VivianInspector 0.1.1 可以查看本机检索过程和相邻版本的文件差异。

**[下载 Windows x64 免安装包 · 470.5 MiB](https://github.com/Astumble/Vivian/releases/download/v0.8.3/Vivian_0.8.3_20270101_win-x64-portable.zip)**　[校验文件](https://github.com/Astumble/Vivian/releases/download/v0.8.3/Vivian_0.8.3_20270101_win-x64-portable.zip.sha256)　[全部附件](https://github.com/Astumble/Vivian/releases/tag/v0.8.3)

## 解压后直接启动

1. 下载文件名以 `-win-x64-portable.zip` 结尾的压缩包。完整解压到一个可写的新目录，例如 `D:\Vivian`。保留两个同级文件夹的原名和相对位置。
2. **主程序**　打开 `Vivian_0.8.3_20270101_win`，双击 `Vivian.exe`。
3. **监测器**　打开 `VivianInspector_0.1.1_20270101_win`，双击 `Vivian测试台.exe`。实时功能需要同时打开工作台。
4. 本地检索模型已随包提供。在线对话需自行配置 DeepSeek 密钥，使用外部服务可能产生费用。已有用户请先备份工作区，避免覆盖原有目录。请勿转发已配置过密钥的程序目录。

核心入口无需自行编译或另装 Python、Qt、Node.js。适用 Windows x64，需系统支持 .NET Framework 和 Qt WebEngine。启动器未做代码签名。独立训练环境、外部语音、面捕模型、角色资源和相应 SDK 需另行准备。第三方许可详见包内 `notices/NOTICE.md`。本版未附私有对话或测试数据库。

`.zip.sha256` 是校验用文本文件。可以用 PowerShell 执行 `Get-FileHash -Algorithm SHA256 .\Vivian_0.8.3_20270101_win-x64-portable.zip`，与校验文件对照。`-source.zip` 是开发者源码，GitHub 自动添加的 `Source code` 为整仓快照，两者都不含这两个可直接运行的启动器。

## 从源码开始

**[下载 0.8.3 源码（需构建）](https://github.com/Astumble/Vivian/releases/download/v0.8.3/Vivian_0.8.3_20270101_win-source.zip)** · [主程序构建](windows/Vivian_0.8.3_20270101_win/README.md) · [监测器构建](windows/VivianInspector_0.1.1_20270101_win/README.md) · [版本记录](CHANGELOG.md)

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
