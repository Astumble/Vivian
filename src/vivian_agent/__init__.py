"""
vivian_agent：我们自己的 agent 代码包（M3 起建立）。

所属层：项目顶层包。
上游调用者：`python -m vivian_agent`（CLI）、`tests_ours/`（测试）。
下游依赖：`vivian_agent.versioning`（版本档案域）、`vivian_agent.shared`（通用工具）。

学习提示：
本包与上游 `raven/` 副本**物理隔离**：上游有自己的代码规范（英文注释、不随意加注释），
本包按 `docs/CODE-STANDARD.md`（中文教学型注释）。两者互不 import 内部私有模块。
"""

from vivian_agent.build_info import __version__ as __version__
