"""
versioning：版本档案域（M3 主体）。

所属层：领域层。
上游调用者：`vivian_agent.cli.versioning_cli`、`tests_ours/`。
下游依赖：`vivian_agent.shared`（hashing / atomic_io / errors）。

一个「名词」一个文件（CODE-STANDARD R3）：
  contract.py 数据类型与契约     scope.py 版本化范围（哪些文件进版本）
  store.py    落盘读写（versions / blobs / snapshots）+ 版本生命周期
  ledger.py   变更账本（append-only）
  verify.py   自校验（逐文件哈希 / 回滚路径）
  rollback.py 回滚编排（单次 / 整体 / 前滚）
  approval.py 人工确认门禁（M3 只留接口，M4 接策略）
  activate.py 启用（必须走 SwapCoordinator 适配器）
  selfcheck.py 端到端自检剧本（给验收出证据）
"""
