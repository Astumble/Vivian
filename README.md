# Vivian 0.8.1 · Windows

[主程序源码与构建步骤](windows/Vivian_0.8.1_20261229_win/README.md) · [VivianInspector 0.1.0 测试台](windows/VivianInspector_0.1.0_20261229_win/README.md)

当前 Windows 源码位于 `windows/` 下。请保留两个子目录的相对位置，按主程序目录里的说明准备依赖和外部模型。仓库原有开发树和说明保留在下方，适用于早期版本。

---

# VivianAgent · M13.23

这是开发源码。每版程序、启动器与手册独立存放。个人工作区、模型凭据和本机回滚材料不随源码发布。

Windows 本地笔记、流程图与智能体工作台。第一次体验可在空白工作区里新建一篇笔记，切到「对话」，选择「离线助手 · 审批演练」。批准后会显示输入长度，拒绝后也能收到回复。无需配置模型。

- [30 分钟开发入门](docs/engineering/QUICKSTART.md) · [工程边界](docs/engineering/ARCHITECTURE.md) · [开发约定](CONTRIBUTING.md)
- [界面与快捷键](docs/handoff/UI操作与快捷键.md) · [智能体手册](docs/handoff/Agent使用说明.md)

## 运行 VivianAgent 开发源码

Windows x64 上解压完整源码目录，准备 Python 3.14.7 或更高的 3.14 补丁版和 uv。双击根目录的 `start-vivian-agent.cmd`，无需 PowerShell 7。入口优先使用现有 .venv，首次安装或环境检查失败时通过 uv 按锁文件初始化，缺少本地缓存时需要联网。运行时请保留命令窗口。更新源码后如锁文件变化，请用下方 PowerShell 7 命令同步依赖。开发与测试还需 Node.js，建议 24 或 26。更名版尚未重新发布。已发布的 R11 预览包使用原入口和随包说明。

## 从源码运行

```powershell
# 在解压后的项目根目录执行
.\scripts\bootstrap.ps1
.\scripts\dev.ps1
```

本机的 `.fusion-dev/workspace.txt` 指向 UserData/development/Workspace 内已校验的开发工作区，启动后会读写真实项目。如有实例正在使用该目录，请先保存并正常退出。独立下载的源码未配置该文件时使用 `.fusion-dev/Workspace`。工程包不带用户项目、Raven 或 Minimal 的真实配置。
旧项目保留 JSON 与 Markdown。开发源码支持在隔离副本上迁移到 SQLite，并打开已迁移的项目。使用旧目录入口前先退出旧程序，任何编辑都会写入所选项目。

## 本地验证与版本恢复

在 PowerShell 7 中执行 `.\scripts\test.ps1 -Suite Smoke` 验证离线回合，再用 `.\scripts\ci.ps1` 执行完整检查。打开 [发布与恢复流程](docs/engineering/GIT-AND-RELEASE.md) 核对源码筛选、Windows 自动测试、SHA256 和上一版恢复步骤。仓库根目录不会自动连接模型。

## 开发导航

桌面入口在 native_app/commercial.py。核心源码在 src/vivian_agent，根目录同名包负责导入兼容。
工作台入口是 ui/app/main.js。版本化接口以 [OpenAPI](contracts/api/v1/openapi.json) 为准，旧接口仍由 ui/routes.py 处理。
插件从 bootstrap/agents.py 显式注册，不扫描用户的工作区代码。详见 [变更记录](CHANGELOG.md)。

计划档案、验收证据和本机版本索引在开发机单独保存。参阅 [故障与恢复](docs/engineering/RUNBOOK.md)。
