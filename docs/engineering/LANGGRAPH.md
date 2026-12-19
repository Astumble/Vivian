# LangGraph 与笔记流程图

M13.23 源码开发版 · 2026-12-17

## 设计

同一张画布保留两种执行方式。旧自动连线仍调用 FlowRunner。点击「编排」才进入 LangGraph 模式。节点引用笔记 ID，普通连线继续表示原来的关系。编排依据现有方向选择下游，单独保存选择、入口、条件和审批设置。编排保存或运行都不改笔记关系、权限区和布局。

```mermaid
flowchart LR
  S([入口]) --> A[起草]
  A --> B[复核]
  B -->|包含 需修改| A
  B -->|否则| C{人工确认}
  C -->|批准| D[定稿]
  C -->|拒绝| F([停止])
  D --> E([结束])
```

纯文本路径为「入口 → 起草 → 复核 → 等待确认 → 定稿 → 结束」。复核输出包含「需修改」时返回起草。示例中起草与复核间需要双向连线，也可以经第三张修改笔记返回。出现回路需额外确认，达到步数上限即停止。

## 工具表

以下列出 Python 编排接口和接入范围。图上的执行能力来自工作台已注册的智能体与工具。

| 工具或接口 | 在流程图中的作用 | 本次范围 |
|---|---|---|
| StateGraph、TypedDict | 定义流程图和在节点间传递的状态 | 使用 |
| START、END | 入口和结束 | 使用 |
| add_node | 每张笔记对应执行节点，必要时增加独立审批节点 | 使用 |
| add_edge | 固定流转 | 使用 |
| add_conditional_edges | 根据本步输出选择路径和回路 | 使用 |
| compile | 将检查后的配置编译为可执行图 | 使用 |
| invoke | 在后台线程执行和续跑 | 使用 |
| interrupt、Command(resume=...) | 暂停在审批节点并继续同一运行 | 使用 |
| InMemorySaver、thread_id | 按运行编号隔离会话内的检查点 | 使用 |
| get_state、get_state_history | 查看检查点和历史 | 后续 |
| stream、astream | 流式获取更新、消息或自定义事件 | 后续，首版按需取状态快照 |
| ToolNode、tools_condition | 模型提出工具调用后的路由和执行 | 保留现有 ToolRegistry 与逐次审批 |
| Send、reducer | 并发分派和结果合并 | 后续，需定义并发写入规则 |
| RetryPolicy | 受控重试 | 后续，仅考虑可重复执行的操作 |
| SqliteSaver | 跨进程保存检查点 | 后续，需单独验证持久化与重复执行保护 |
| 子图 | 复用已验证的流程 | 后续 |

参考 [Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)、[中断](https://docs.langchain.com/oss/python/langgraph/interrupts)、[持久化](https://docs.langchain.com/oss/python/langgraph/persistence)、[流式事件](https://docs.langchain.com/oss/python/langgraph/streaming)、[工具](https://docs.langchain.com/oss/python/langchain/tools)、[重试策略](https://docs.langchain.com/oss/python/langgraph/use-graph-api)。

## 节点实际可调用的工具

| 工具 | 可用节点 | 调用规则 |
|---|---|---|
| count_chars | 离线助手 · 审批演练 | 按次确认后统计输入字符数 |
| list_files | Minimal 离线与模型任务 | 确认节点后，在获准的工具目录中列出文件，不单独发起工具审批 |
| read_file | Minimal 模型任务 | 查看路径，单独批准本次读取 |
| write_file | Minimal 模型任务 | 查看路径和写入预览，单独批准本次写入 |

「离线演练」仅返回本地摘要，流式模型任务仅接收文本。上表的工具来自 [TurnService](../../src/vivian_agent/bootstrap/turns.py)、[桥接层](../../src/vivian_agent/extensions/agents/bridge.py) 与 [Minimal worker](../../native_app/minimal_worker.py)。Minimal 取决于本机安装和模型配置。桌宠动作、安装插件和执行任意命令没有作为图工具开放。

## 安全与运行边界

- 每个工作区同时运行一张图。按需导入 LangGraph，后台线程编排，禁用该图的 LangSmith 追踪。运行期状态保存在内存，刷新可以取回，重启不自动续跑。配置只在显式保存时写入工作区的 orchestration.json。
- 离线演练调用 stub，不发送模型请求、不追加对话。智能体运行通过 TurnService 调用，遵循原有笔记权限、工具审批、对话落盘与取消机制。输出只传给选中的下游，不自动写入下游 context.md。真实执行会在笔记对话日志中保留本轮输入和输出。
- 恢复时中断节点从头执行，因此审批节点只处理决定，模型及写入放在后面的执行节点。流程审批也不能代替工具审批。拒绝、取消或急停后不启动新步骤，已经发生的操作保留。仅接入支持取消的运行时。
- 无任意脚本、表达式执行、后台自动计费或启动时自动迁移。条件是字面子串匹配，执行前检查边方向。每次模型调用都要核对接收方和传递内容。

## 开发环境核对

本轮在 Windows AMD64、CPython 3.14.7 通过 uv 仅选择二进制发行包，锁文件保留原包版本。新增依赖按所下载发行包的元数据核对，使用前保留各自许可及声明。未将它们重新打包发布。正式分发前需要复核制品中的第三方声明，特别是 MPL 涉及的文件与源代码获取说明。

| 包 | 锁定版本 | 发行包声明 |
|---|---|---|
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| certifi | 2026.11.20 | MPL-2.0 |
| charset-normalizer | 3.5.3 | MIT |
| distro | 1.9.0 | Apache License, Version 2.0 |
| h11 | 0.16.0 | MIT |
| httpcore | 1.0.9 | BSD-3-Clause |
| httpcore2 | 2.18.1 | BSD-3-Clause |
| httpx | 0.29.0 | BSD-3-Clause |
| httpx2 | 2.18.1 | BSD-3-Clause |
| idna | 3.22 | BSD-3-Clause |
| jsonpatch | 1.49 | BSD-3-Clause |
| jsonpointer | 3.12 | BSD-3-Clause |
| langchain-core | 1.9.5 | MIT |
| langchain-protocol | 0.0.22 | MIT |
| langgraph | 1.3.4 | MIT |
| langgraph-checkpoint | 4.4.1 | MIT |
| langgraph-prebuilt | 1.1.3 | MIT |
| langgraph-sdk | 0.4.17 | MIT |
| langsmith | 0.17.0 | MIT |
| meteorjson | 3.13.0 | MPL-2.0 AND (Apache-2.0 OR MIT) |
| ormsgpack | 1.13.1 | Apache-2.0 OR MIT |
| pydantic | 2.14.4 | MIT |
| pydantic_core | 2.50.5 | MIT |
| requests | 2.34.2 | Apache-2.0 |
| requests-toolbelt | 1.0.0 | Apache 2.0 |
| sniffio | 1.3.1 | MIT OR Apache-2.0 |
| tenacity | 9.2.1 | Apache-2.0 |
| truststore | 0.10.5 | MIT |
| typing-inspection | 0.4.5 | MIT |
| urllib3 | 2.8.1 | MIT |
| uuid_utils | 0.20.0 | BSD-3-Clause |
| websockets | 17.4 | BSD-3-Clause |
| xxhash | 4.1.0 | BSD-2-Clause |
| zstandard | 0.26.0 | BSD-3-Clause |
