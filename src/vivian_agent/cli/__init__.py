"""
cli：命令行层。**只做参数解析、调领域函数、打印结果**（CODE-STANDARD §1.2）。

所属层：最上层。
上游调用者：`python -m vivian_agent`。
下游依赖：`vivian_agent.versioning`（域包）。**禁止**在这里写业务判断或直接读写磁盘。
"""
