# 工程术语

| 词 | 用途 | 位置 |
|---|---|---|
| Workspace | 用户打开的项目，笔记和工具目录属于这里 | .fusion-workbench |
| Repository | 只经一组方法读写同一种数据，便于替换存储 | ports/storage.py |
| Adapter | 把外部执行方式翻译成工程接口 | workbench/adapters.py |
| Turn | 从一次用户请求到一个最终结果 | application/runtime.py |
| 幂等键 | 重试同一输入时复用的编号，避免重复执行 | bootstrap/turns.py |
| SSE | 浏览器通过一条 HTTP 连接持续接收事件 | presentation/v1.py |
| 游标 | 标记已收到哪一个工作区事件，与任务内序号分开 | application/events.py |
| 审批 | 一次任务内允许或拒绝某个具体工具请求 | application/tools.py |
| ADR | 记录选型、替代方案及代价 | [决策模板](../adr/0000-template.md) |
| P95 | 按耗时排序后位于 95% 位置的数值，可观察较慢的帧 | scripts/verify-desktop-interactions.mjs |
