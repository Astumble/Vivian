# 运行与恢复

## 先核对

先确认项目路径和运行锁。不要删除 .desktop.lock，不要终止已有进程。开发与诊断使用新目录。当前版本号来源为 pyproject.toml。若前端提示版本陈旧，先保存笔记、正常关闭自己的实例，再从相同目录启动。

## 回滚演练

本机 R11 原工程及历史快照已独立留存。详见 [旧项目说明与回溯](../planning/M13.23/P3-实施记录/旧项目说明与回溯.md)。在开发根目录执行下列命令仅检查恢复条件，不会更改数据。

```powershell
.\.handoff-tmp\retire-r11\restore.ps1
```

回溯资料仅在本机保留，源码分发包不含个人项目。需要恢复时先停止相关实例并独立保存当前数据。

## 迁移演练

```powershell
Set-Location D:\WarehouseProject\VivianAgent
.\scripts\test.ps1 -Suite Migration
.\scripts\test.ps1 -Suite Storage
```

## SQLite 工作台 · 2026-12-13 开发源码

从项目根目录使用 PowerShell 7 和项目独立环境。每个目标目录必须是新路径。只对已关闭且没有运行锁的独立样例操作，禁止删除 .desktop.lock 或在原项目上就地转换。本机默认开发入口连接既有工作区，测试必须显式指定隔离路径。

### 从空白 SQLite 项目开始

~~~powershell
$testRoot = Join-Path $PWD ('.fusion-dev/sqlite-' + [guid]::NewGuid().ToString('N'))
$db = Join-Path $testRoot 'db'
./scripts/workspace.ps1 -Action New -Target $db
./scripts/dev.ps1 -Workspace $db -Compatibility
~~~

新建笔记并选择离线演练。保存并正常退出后，在相同 PowerShell 窗口继续。省略 -Compatibility 可使用默认渲染。

### 兼容导出与重新导入

~~~powershell
$json = Join-Path $testRoot 'json-copy'
./scripts/workspace.ps1 -Action Export -Source $db -Target $json
./scripts/workspace.ps1 -Action Import -Source $json -Target (Join-Path $testRoot 'imported')
~~~

这两个命令复制项目文件，校验结构及文件摘要，通过后才发布独立目录。Export 还原旧版结构化文件，不携带 SQLite 恢复历史。Import 对旧版 JSON 和 Markdown 做副本迁移。遇到目录链接、硬链接、已识别的凭据字段、缺失正文、无效引用、数据库版本异常或混合格式会停止。失败时保留原件，检查 .partial 临时目录，在新路径重试。凭据检查不能发现任意正文中的秘密，禁止将工作区、导出副本或恢复快照公开上传。

### 从本机快照恢复到新目录

~~~powershell
$backup = Get-ChildItem -LiteralPath (Join-Path $db '.fusion-workbench/.recovery') -Filter 'startup-*.zip' |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (!$backup) { throw '没有找到可用快照' }
$copy = Join-Path $testRoot 'recovered'
./scripts/workspace.ps1 -Action Restore -Source $backup.FullName -Target $copy
./scripts/dev.ps1 -Workspace $copy -Compatibility
~~~

只使用来源可信的本机快照。启动写入之前、正常退出且无未完成任务时校验并备份。内容相同则复用，保留最近三份不同快照。启动检查失败时停止打开，退出时锁忙或备份失败会记录警告或错误。恢复前核对时间和项目来源。脚本检查文件白名单、SHA256、数据库及引用关系。损坏时在另一个新目标尝试更早的完整快照。

快照包含 workspace.sqlite3、笔记 task.md、context.md、log.md，以及存在时的 zones/ledger.jsonl 和 turns.sqlite3。它不包含整个项目文件树、工具目录、外部模型配置、area-backups 或未提交写入。需要完整回退时另行保护整个项目。快照与项目同盘，无法防止磁盘丢失。

如果存在 .recovery/pending，保留整个故障目录和原始快照。写入期间进程中断可能晚于最近一次快照。先恢复至独立目录，再人工比对故障现场中尚未进入快照的正文和暂存原件。禁止手工清掉标记后继续写入。旧版免安装程序只打开 Export 生成的 JSON 兼容副本。

## 任务与发布

断线后使用同一任务编号获取快照，过期游标不要直接再次发送消息。已执行的写入和模型费用无法通过取消撤回。新任务记录中断时核对实际文件后再决定下一步。发布运行 scripts/package.ps1，输出及源码包若已存在则停止。先检查隔离工作台及 5 个启动脚本，再核对 SHA256。日志只记录错误码和请求号，排错材料另做脱敏。
