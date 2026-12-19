# 30 分钟上手

下载源码后先解压。可双击根目录的 start-vivian-agent.cmd，运行前先核对开发工作区。需要验证便携附件时参阅 [发布与恢复](GIT-AND-RELEASE.md)。

计划时间是学习预算。Windows x64 首次使用源码版需要 Python 3.14.7 或更新的 3.14 补丁版和 uv。双击入口无需 PowerShell 7，下方开发脚本使用 PowerShell 7。静态检查和桌面验收需要 Node 22 或以上，构建还需 npm、.NET Framework C# 编译器和 WebView2。外部模型可缺省。

| 分钟 | 操作 | 完成标志 |
|---|---|---|
| 0–5 | 看 [README](../../README.md) 与 [术语](GLOSSARY.md) | 能区分工程与工作区 |
| 5–10 | 运行下面第一组命令 | uv 从锁安装并输出 SQLite 版本 |
| 10–15 | 打开开发版，新建笔记并选离线审批演练 | 看到拒绝或统计结果 |
| 15–20 | 从 presentation/v1.py 跟到 bootstrap/turns.py | 理解前端不能直接执行工具 |
| 20–25 | 阅读 [智能体示例](recipes/01-如何添加智能体.md) | 收到结束事件 |
| 25–30 | 做 [工具实验](recipes/02-如何添加工具.md) | 可重复验证批准与拒绝 |

```powershell
# 先在解压后的源码根目录打开 PowerShell 7
.\scripts\bootstrap.ps1
.\scripts\test.ps1 -Suite Smoke
.\scripts\dev.ps1
```

本机已配置 .fusion-dev/workspace.txt，默认会打开已有数据。全新源码未配置时使用 .fusion-dev/Workspace。看见已有项目时请核对路径。显示异常用 dev.ps1 -Compatibility。退出后阅读 [运行手册](RUNBOOK.md)。
