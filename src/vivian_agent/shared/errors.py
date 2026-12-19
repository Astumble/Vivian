"""
本项目统一的异常基类与具体异常。

所属层：shared（无业务语义）。
上游调用者：`vivian_agent.versioning` 全部模块。
下游依赖：无。

为什么要有项目基类：
CODE-STANDARD §3 禁止裸 `raise Exception`。统一基类让调用方用 `except FusionError`
一次兜住「我们自己抛的、可预期的错误」，同时把真正的编程错误（TypeError 等）留给崩溃暴露。
"""


class FusionError(Exception):
    """本项目所有可预期错误的基类。"""


class VersionNotFound(FusionError):
    """要操作的版本在版本库里不存在。"""


class VersionExists(FusionError):
    """要创建的版本 id 已被占用（禁止原地覆盖，PROMPT-SPEC §3.3）。"""


class VersionInvalid(FusionError):
    """存档自校验失败（文件缺失 / 哈希不符 / 树哈希对不上）。"""


class HashMismatch(FusionError):
    """还原或校验时哈希与记录不一致（说明存档被篡改或写坏）。"""


class RollbackPathUnavailable(FusionError):
    """回滚路径不可用（缺 blob 等）⇒ 禁止启用新版本（PROMPT-SPEC §3.3）。"""


class ApprovalDenied(FusionError):
    """人工确认门禁未通过（含「无交互终端」这种 fail-closed 情形）。"""


class SwapFailed(FusionError):
    """替换机制（SwapCoordinator）报告失败 ⇒ 不写 current。"""


class CurrentVersionInUse(FusionError):
    """拒绝删除当前生效版本（删除不得影响正在服务的版本）。"""


class PinnedVersion(FusionError):
    """拒绝删除 pin 保护的版本（只能归档）。"""


class SnapshotNotFound(FusionError):
    """要恢复的快照不存在。"""


class TimeoutExceeded(FusionError):
    """操作超时被中止（PROMPT-SPEC §3.3 要求每次进化都必须有超时与中止）。"""


# ---------- M7 工作台（workbench）域的错误 ----------
# 为什么放在这里而不是工作台包里：CODE-STANDARD §3 要求自定义异常继承项目基类，
# 集中在 errors.py 能让 HTTP 层用一次 except FusionError 兜住所有可预期错误。


class WorkbenchError(FusionError):
    """工作台可预期错误的基类（笔记/箭头/方框/数据流）。"""


class NoteNotFound(WorkbenchError):
    """笔记 id 在 nodes/ 下不存在。"""


class ZoneNotFound(WorkbenchError):
    """方框（zone）id 在 zones/ 下不存在。"""


class PermissionDenied(WorkbenchError):
    """服务端 zone→capability 校验拒绝（R1：UI 是意图，服务端是事实）。"""


class GraphCycle(WorkbenchError):
    """自动边上存在环（R2.3：默认禁止 auto，需显式二次确认）。"""


class FlowRefused(WorkbenchError):
    """数据流被拒绝执行（急停 / 跳数 / 权限 / 分叉等）。"""

