# Vivian 0.8.1 · Windows

Vivian 把笔记、对话、记忆检索和工作流放在同一个桌面工作台里。配套的 VivianInspector 可以对比两个版本的文件，也可以运行本地特化模型并查看本轮计算。

**[下载 0.8.1 源码](https://github.com/Astumble/Vivian/releases/tag/v0.8.1)** · [主程序构建说明](windows/Vivian_0.8.1_20261229_win/README.md) · [测试台使用说明](windows/VivianInspector_0.1.0_20261229_win/README.md) · [版本记录](CHANGELOG.md)

> 本版提供 Windows x64 源码，需要本机构建。下载中不含现成的安装程序、用户数据、模型权重或已安装的依赖。

## 从这里开始

1. 在发行页下载 `Vivian_0.8.1_20261229_win-source.zip` 和对应的 `.sha256` 文件，核对校验值并解压。也可以直接克隆本仓库。
2. 打开 [windows](windows/) 目录。保留下表两个子目录的名称和相邻位置，便于测试台找到主程序环境。
3. 按主程序说明准备 Python 3.14.7、uv、npm、PowerShell 7 和本地模型。构建完成后，在主程序目录运行 `Vivian.cmd` 查看启动信息，或打开生成的 `Vivian.exe`。

| 要完成的事 | 从哪里进入 |
| --- | --- |
| 编辑笔记、发起对话、检索本机记忆 | [Vivian 0.8.1](windows/Vivian_0.8.1_20261229_win/) |
| 比较项目文件、打开模型观察台 | [VivianInspector 0.1.0](windows/VivianInspector_0.1.0_20261229_win/) |
| 了解语音、桌面权限与模型交互 | [交互接口](windows/Vivian_0.8.1_20261229_win/reports/interaction/API.md) |
| 对接角色与动作控制 | [Live2D 接口](windows/Vivian_0.8.1_20261229_win/reports/live2d/API.md) |

## 在测试台里核对一次改动

首次导入项目文件夹建立快照。修改文件后再次导入，在“文件对比”中搜索原文件名，可以查看变化和可比较文本的逐行差异。历史库只保存在本机。

要观察模型，选择已准备好依赖的本机版本目录，在“实时模型”页选择模型并点击测试。M01 会展示该次运行的采样。对 ZIP 或静态报告只能做离线比较。首次使用需自行导入版本，下载包不会预置个人快照。

## 使用边界

- 在线对话需自行配置服务。发送前确认允许传出的内容和服务费用。请勿提交密钥、工作区、聊天或测试台数据库。
- 语音合成、音色质检、Live2D 和训练实验分别依赖本地工具与获授权的资源。适用条件见两个项目的说明。
- 0.8.1 的源码入口在 `windows/`。仓库根目录原有的 `src/`、`native_app/` 和启动脚本属于早期开发树。查阅旧版请打开 [v0.1.0 源码](https://github.com/Astumble/Vivian/tree/v0.1.0) 和 [当时的开发说明](https://github.com/Astumble/Vivian/blob/v0.1.0/README.md)。

[GitHub 版本管理和上传规范](GitHub版本管理和上传规范.md) · [贡献说明](CONTRIBUTING.md) · [全部标签](https://github.com/Astumble/Vivian/tags) · [发行记录](https://github.com/Astumble/Vivian/releases)
