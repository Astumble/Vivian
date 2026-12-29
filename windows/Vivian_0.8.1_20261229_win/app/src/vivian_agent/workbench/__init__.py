"""
workbench：M7 空间化多 Agent 工作台领域包。

所属层：领域层（workbench）。
上游调用者：vivian_agent/service.py（LocalService.workbench）、vivian_agent/ui/routes.py。
下游依赖：shared（atomic_io / errors）、evolution.budget（复用 M4 预算）。

模块地图：
    contract.py  字段/上限/能力档位（三种对象的唯一契约）
    notes.py     笔记存储（nodes/<id>/ 五个文件，md 是唯一真相）
    edges.py     箭头存储（edges.json）
    zones.py     方框存储 + 服务端 zone->capability 校验 + 变更台账
    graph.py     可重建的汇总索引 graph.json（纯函数）
    flows.py     串行数据流（宿主 /turn、跳数、预算、环检、急停、成本）
    api.py       HTTP 门面（把上面几层编排成 ok:false/ok:true 的 JSON 方法）
"""

def __getattr__(name: str):
    """按需兼容旧的包级入口，导入单个数据模块时不初始化应用服务。"""
    if name == "WorkbenchService":
        from vivian_agent.workbench.api import WorkbenchService
        return WorkbenchService
    raise AttributeError(name)

__all__ = ["WorkbenchService"]
