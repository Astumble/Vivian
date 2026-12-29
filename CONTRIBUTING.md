# 贡献约定

Windows 0.8.1 请先读[主程序构建说明](windows/Vivian_0.8.1_20261229_win/README.md)、[测试台说明](windows/VivianInspector_0.1.0_20261229_win/README.md) 和 [GitHub 版本管理和上传规范](GitHub版本管理和上传规范.md)。使用独立分支提交，保留两个组件的相对位置。请说明改动范围、已运行的测试和依赖条件，避免附带个人数据或模型文件。

## 早期开发树的贡献约定

先读 本机仓库约定（如有 AGENTS.md）、[编码规范](docs/CODE-STANDARD.md) 和 [分层约定](docs/engineering/CONVENTIONS.md)。一个批次最多 8 个文件，纯移动另列映射。Python 文件至多 400 行，函数至多 60 行。一次只解决一个边界问题。

| 变更 | 先看 | 先跑 |
|---|---|---|
| 智能体 | [回合](docs/engineering/recipes/01-如何添加智能体.md) | Runtime |
| 工具 | [授权](docs/engineering/recipes/02-如何添加工具.md) | Security |
| HTTP | [契约](docs/engineering/recipes/03-如何添加API.md) | Contract |
| 工作台 | [面板](docs/engineering/recipes/04-如何添加界面面板.md) | Desktop |

```powershell
Set-Location D:\WarehouseProject\VivianAgent
.\scripts\test.ps1 -Suite Smoke
.\scripts\ci.ps1 -ChecksOnly
```

在私有仓库独立检出目录开发。先运行 `.\.venv\Scripts\python.exe -B scripts/privacy.py` 检查全历史，提交前加 `--staged` 检查索引字节。只有需要启用本地钩子时才执行 `.\.venv\Scripts\pre-commit.exe install`。忽略规则不能清除已入库的数据。禁用真实模型，不把 .handoff-tmp、用户工作区或本机完整历史发往 GitHub。

每轮全量最多两次，ci.ps1 默认含一次全量，package.ps1 也含一次。只在隔离目录操作。不要把真实密钥、正文或目录清单写入测试报告。未经授权不提交、打标签、推送或改 Raven。打包前按 [发布规范](docs/engineering/GIT-AND-RELEASE.md) 复核手册与恢复入口。
