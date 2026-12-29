# GIT-AND-RELEASE · M13.23

> 本文保留早期开发树的发布记录。当前 Windows 版本请使用 [GitHub 版本管理和上传规范](../../GitHub版本管理和上传规范.md)。下方操作针对当时的工程布局。

2026-12-13 · 已选用的工程标准，实施进度见 [实施记录](../planning/M13.23/P3-实施记录/实施进度总表.md)。

## 开发源码第五批 · 2026-12-14

开发目录保留本机历史。向远端同步时应从远端 main 的独立检出目录开始，比较变更，保留远端独有的修改。不要直接将旧开发仓库关联远端、镜像推送或强制覆盖。受审查的源码 ZIP 是候选输入，不包含 Git 历史。合并和发布需另行授权。默认分支 main，工作分支 codex/主题，候选标签如 M13.23-preview.2，正式标签如 M13.23。已用过的标签和附件不得覆盖。

### 提交前检查

```powershell
.\.venv\Scripts\python.exe -B scripts/privacy.py --staged
.\.venv\Scripts\python.exe -B scripts/privacy.py
.\scripts\ci.ps1 -ChecksOnly
$review = Join-Path $PWD ".handoff-tmp/review-$(New-Guid)"
New-Item -ItemType Directory -Path $review | Out-Null
.\.venv\Scripts\python.exe -B scripts/github_source.py --output "$review/source.zip"
```

全历史扫描可能因本机历史引用报警，不能忽略报警后直接同步。先用对象编号在本机确定影响范围，检查待发布的独立目录。暂存检查只读 Git 索引。脚本返回非零时停止该发布步骤。源码包只允许指定模块、构建依赖、操作手册及规范，核对新增扩展名、二进制授权与文档内容。内部计划、原始对话、本机截图和版本目录不发布，工程文档中引用的本机规划档案只供本机查阅。

### 自动测试与打包

[Windows 工作流](../../.github/workflows/windows.yml) 用只读权限在 main 推送、目标为 main 的 PR 或手动触发时检查历史和源码，在 Windows 上安装锁定依赖，再运行 CI。不上传工作区或测试产物，不执行发布。使用私有仓库的 Actions 配额前先确认计费设置。

`.\scripts\package.ps1` 面向尚未存在的新版本。先更新版本定义与两份标注日期的手册。检查通过后，生成独立目录。只从该版 `dist/releases` 选择 windows-x64.zip、source.zip 和对应 .sha256。不要上传整个版本目录、dist/handoff 或 Rollback。便携包根据封存清单逐项核对，剔除开发缓存、旧工作区入口和本机归档，单独创建空 Workspace。发布前还须在新目录实测启动、退出、离线对话和手册，复核导出内容。校验文件不能替代发布者签名。

### 同版本隔离验收

运行 `.\scripts\package.ps1 -StageOnly` 仍执行一次完整 CI。生成目录在 .handoff-tmp/build-唯一编号 下，不移动到根目录，不覆盖已存在的同版程序。仅当输出出现 Verified staging 时才表示一键检查结束。单独记录验收资料的位置，清理临时目录前保护已验证的构建和工作区。

暂存目录中的旧项目入口通过相对路径指向根目录内已有工作区。不要移动它们后再尝试写入旧项目。分发优先使用该版本 dist/releases 下的 ZIP，解压后获得独立空工作区。验收结果和是否取代旧版分别记录。

### 回滚

- 本机运行 `.\scripts\rollback.ps1 -WhatIf` 核验上一版源码。显式恢复须同时指定 `-Snapshot`、`-Target` 和 `-Restore`，只能写入全新目录，不能写入旧版或工作区。没有旧快照的纯源码下载目录应直接获取已知良好的已发布版本。
- 便携包运行 `.\scripts\rollback.ps1 -Portable $zip -SHA256 $expected`。从可信发布记录获取 64 位 SHA256。脚本先检查整个包，再核对内部清单和空工作区。校验成功后才解压到新位置。源码包可用 Get-FileHash -Algorithm SHA256 单独核验。
- 切换程序前关闭对应窗口，备份工作区并在副本上验证数据版本。只保留当前和上一个正式验收通过的版本。不要把新数据库直接交给旧程序。

以下保留原设计。

## 适用范围

源码指纹、独立交付和回滚。

## 硬规则

# 第五章 P1-R6 工程环境与发布规范

## 5.1 环境管理

采用独立 Python 项目环境。

| 技术 | 选择 |
|---|---|
| Python | 以现有 3.14.7 为初始兼容基线 |
| 环境管理 | uv |
| 项目配置 | pyproject.toml |
| 依赖锁定 | uv.lock |
| 单元测试 | pytest |
| 静态检查 | Ruff |
| 类型检查 | mypy |
| 覆盖率 | coverage |
| 本地门禁 | pre-commit 与 PowerShell CI |
| 桌面交付 | 保留 PyInstaller |
| 前端 | 原生 ES Module |
| 项目库 | 原有 Vite 工程 |

### 工程环境 ADR 补充

新增 ADR-0006，对比：

- uv 与标准 `venv + pip`。
- 现有 PyInstaller 与其他打包方案。

优先沿用现有工具链。安装或锁定依赖前，逐项验证 Windows、Python 3.14、许可证及可用安装包，不提前编造版本号。

新环境不得修改 `raven\.venv`。

## 5.2 标准开发命令

以下均为实施后必须提供的统一命令，当前尚未创建。

### 初始化环境

```powershell
Set-Location D:\WarehouseProject\VivianAgent
.\scripts\bootstrap.ps1
```

### 运行测试

```powershell
Set-Location D:\WarehouseProject\VivianAgent
.\scripts\test.ps1
```

### 启动开发版本

```powershell
Set-Location D:\WarehouseProject\VivianAgent
.\scripts\dev.ps1
```

开发启动会读取 .fusion-dev/workspace.txt。当前机器默认打开真实项目。测试使用 scripts/test.ps1 或通过 dev.ps1 -Workspace 指定已初始化的隔离项目。

### 工程质量检查

```powershell
Set-Location D:\WarehouseProject\VivianAgent
.\scripts\ci.ps1
```

### 构建免安装版本

```powershell
Set-Location D:\WarehouseProject\VivianAgent
.\scripts\package.ps1
```

### 同版本隔离验收

运行 `.\scripts\package.ps1 -StageOnly` 仍执行一次完整 CI。生成目录在 .handoff-tmp/build-唯一编号 下，不移动到根目录，不覆盖已存在的同版程序。仅当输出出现 Verified staging 时才表示一键检查结束。单独记录验收资料的位置，清理临时目录前保护已验证的构建和工作区。

暂存目录中的旧项目入口通过相对路径指向根目录内已有工作区。不要移动它们后再尝试写入旧项目。分发优先使用该版本 dist/releases 下的 ZIP，解压后获得独立空工作区。验收结果和是否取代旧版分别记录。

### 回滚检查

```powershell
Set-Location D:\WarehouseProject\VivianAgent
.\scripts\rollback.ps1 -WhatIf
```

回滚脚本默认预览差异，实际恢复必须限定具体快照与目标目录。

## 5.3 版本管理

保留 M13.xx 产品编号。

通过唯一版本定义管理：

- 产品版本。
- 工程语义版本。
- 构建日期。
- Git HEAD。
- 当前工作树源码指纹。
- API 主版本。
- 数据结构版本。

API 与数据版本独立演进。

Git 目标规范采用主干开发、规范化提交信息和发布标签。当前仓库继续执行禁止提交、推送和创建标签的约束，通过源码指纹与完整快照提供本地追溯。

## 5.4 发布流程

```text
核对版本与输出目录
          ↓
保存源码快照
          ↓
执行静态检查及回归测试
          ↓
核对两份长期使用手册
          ↓
构建 Rhine 项目库
          ↓
PyInstaller 构建
          ↓
生成启动入口
          ↓
隔离工作区运行验证
          ↓
生成 SHA256 与源码交接包
          ↓
发布独立免安装目录
```

拟交付目录按实际发布日创建：

```text
VivianAgent-M13.23_YYYY-MM-DD\
├─ VivianAgent\
├─ Workspace\
├─ start-vivian-agent.cmd
├─ Start Minimal Agent.cmd
├─ Start Compatibility.cmd
├─ Open M13.20 Workspace.cmd
├─ Open M13.22 Workspace.cmd
├─ UI操作与快捷键.md
├─ Agent使用说明.md
├─ README.md
└─ SHA256.txt
```

旧工作区入口保持原项目保护。在新存储尚未正式迁移前，这些入口通过旧数据兼容层工作，禁止自动转换真实数据。

优先交付免安装版，保留现有安装包制作能力。

---

## 检查方式

核对两个版本的清单并在空目录恢复。

## 违反后果

出现产物覆盖、缺失校验或恢复失败时阻止发布，记录差异并回到上一个通过验收的批次。
