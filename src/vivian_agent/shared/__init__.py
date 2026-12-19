"""
shared：跨域通用工具（**没有业务语义**，谁都能用）。

所属层：shared（最底层）。
上游调用者：`vivian_agent.versioning` 各模块。
下游依赖：无（**不允许** import 任何域包 —— CODE-STANDARD §1.2 的层间单向依赖）。
"""
