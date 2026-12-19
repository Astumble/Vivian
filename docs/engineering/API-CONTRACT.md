# API-CONTRACT · M13.23

2026-12-13 · 已选用的工程标准，实施进度见 [实施记录](../planning/M13.23/P3-实施记录/实施进度总表.md)。

## 当前实现边界

[OpenAPI](../../contracts/api/v1/openapi.json) 当前声明 54 项操作，包含下表 44 项工作台操作。下文保留设计目标，实际支持范围以契约文件为准。

开发源码 R4 增加 `GET /api/v1/turns?note_id=…`。使用 `latestTurn({note_id})` 查找本篇最新独立任务，附带 `idempotency_key` 时只查同一篇指定请求。成功时 `data.turn` 为快照或 null。任务内 seq 用于去重，工作区 cursor 用于续传。创建响应丢失后按请求号查询，不重新发送消息。断线后重试从 2 秒递增至 30 秒，发现缺帧重新获取快照。

智能体目录中的 `transport` 为可选字段。`chat-completions` 表示使用配置的模型地址、固定模型和单轮文本发送提示。扩展名称前缀不代表网络协议。

[生成器](../../scripts/generate-client.py) 同时生成 [具名客户端](../../src/vivian_agent/ui/app/api-v1.js) 和 [工作台路由表](../../src/vivian_agent/ui/app/resource-paths.js)。修改契约后执行 `.venv/Scripts/python.exe scripts/generate-client.py`，再执行 `./scripts/test.ps1 -Suite Contract`。CI 使用 --check 检测漂移。

具名调用如 `await readNote(id, {view: "editor"})` 保留 ok、request_id 和 data 或 error。旧工作台通过 api.js 自动选择路径，将 error.details 中的 conflict、denied、needs_cycle_confirm 等转回旧形状。请求失败不会向旧路径重发。旧健康、版本、技能和演化面板沿用原接口。原生客户端可继续使用旧路由。

新资源按方法和路径匹配。查询字段不允许重复或未声明，路径标识编码一次。请求体默认不超过 1 MiB，带 base_text 的笔记更新接口上限为 32 MiB。POST /api/v1/flows/run 除 stub 外要求 confirm 为 true。笔记运行的 request_id 用于业务去重，响应 request_id 用于定位单次 HTTP 请求。

| 已实施接口 | 客户端函数 |
|---|---|
| `GET /api/v1/workspace` | `workspace` |
| `GET /api/v1/notes` | `listNotes` |
| `POST /api/v1/notes` | `createNote` |
| `GET /api/v1/notes/{id}` | `readNote` |
| `PATCH /api/v1/notes/{id}` | `patchNote` |
| `DELETE /api/v1/notes/{id}` | `deleteNote` |
| `POST /api/v1/notes/{id}/duplicate` | `duplicateNote` |
| `POST /api/v1/notes/{id}/assign` | `assignNote` |
| `GET /api/v1/notes/{id}/outgoing` | `outgoing` |
| `POST /api/v1/notes/{id}/model` | `setNoteModel` |
| `POST /api/v1/notes/{id}/run` | `runNote` |
| `GET /api/v1/edges` | `listEdges` |
| `POST /api/v1/edges` | `createEdge` |
| `PATCH /api/v1/edges/{id}` | `updateEdge` |
| `DELETE /api/v1/edges/{id}` | `deleteEdge` |
| `GET /api/v1/zones` | `listZones` |
| `POST /api/v1/zones` | `createZone` |
| `PATCH /api/v1/zones/{id}` | `updateZone` |
| `POST /api/v1/zones/{id}/members` | `setMembers` |
| `POST /api/v1/zones/{id}/workspace` | `workspaceNode` |
| `POST /api/v1/capability/check` | `checkCapability` |
| `POST /api/v1/capability/approve` | `approveCapability` |
| `GET /api/v1/files` | `files` |
| `GET /api/v1/files/content` | `readFile` |
| `POST /api/v1/files/folders` | `createFolder` |
| `POST /api/v1/areas/preview` | `previewArea` |
| `POST /api/v1/areas/apply` | `applyArea` |
| `GET /api/v1/graph` | `graph` |
| `POST /api/v1/graph/rebuild` | `rebuildGraph` |
| `GET /api/v1/flows` | `listFlows` |
| `GET /api/v1/flows/deliveries` | `deliveries` |
| `GET /api/v1/flows/{id}` | `readFlow` |
| `POST /api/v1/flows/plan` | `planFlow` |
| `POST /api/v1/flows/run` | `runFlow` |
| `POST /api/v1/flows/stop` | `stopFlow` |
| `GET /api/v1/activity` | `activity` |
| `GET /api/v1/ui/edge-visibility` | `edgeVisibility` |
| `POST /api/v1/ui/edge-visibility` | `setEdgeVisibility` |
| `GET /api/v1/ui/flow-layout` | `flowLayout` |
| `POST /api/v1/ui/flow-layout` | `saveLayout` |
| `GET /api/v1/ui/sidebars` | `sidebars` |
| `POST /api/v1/ui/sidebars` | `saveSidebars` |
| `GET /api/v1/providers` | `providers` |
| `GET /api/v1/usage` | `usage` |

## 适用范围

新接口与旧版兼容层。

## 硬规则

# 第五部分：API-CONTRACT.md

`D:\WarehouseProject\VivianAgent\docs\engineering\API-CONTRACT.md`

## 1. 适用范围

本契约首先覆盖 VivianAgent 工作台的本地 HTTP 服务。

`[D4]` Raven 宿主的 `/turn`、`/health` 等内部契约继续由适配器管理，避免破坏已有宿主调用。

---

## 2. API 版本管理

### 当前接口

```text
/api/notes
/api/edges
/api/zones
/api/flows
/api/providers
/api/health
```

### 目标接口

```text
/api/v1/notes
/api/v1/edges
/api/v1/zones
/api/v1/flows
/api/v1/providers
/api/v1/health
```

采用新旧接口并存方式。

```text
旧版前端 ──► /api/* ────────┐
                            ├──► 应用服务
新版前端 ──► /api/v1/* ─────┘
```

旧接口保留原字段、原返回格式及原调用行为。

新版接口通过新的契约逐步接入同一套业务实现。

---

## 3. 目标 API 地图

以下为未来接口职责划分，不表示这些接口已经实现。

| 模块 | 接口前缀 | 职责 |
|---|---|---|
| 系统 | `/api/v1/health` | 健康检查 |
| 工作区 | `/api/v1/workspace` | 当前工作区信息 |
| 笔记 | `/api/v1/notes` | 笔记 CRUD |
| 关系 | `/api/v1/edges` | 连线管理 |
| 权限 | `/api/v1/zones` | 权限区管理 |
| 流程 | `/api/v1/flows` | 流程规划和执行 |
| 智能体 | `/api/v1/agents` | 查询可用智能体 |
| 任务 | `/api/v1/turns` | 创建、查询、取消 |
| 工具 | `/api/v1/tools` | 查询工具能力 |
| 审批 | `/api/v1/approvals` | 批准与拒绝 |
| 模型 | `/api/v1/providers` | 模型目录 |
| 文件 | `/api/v1/files` | 受控文件访问 |
| 事件 | `/api/v1/events` | 实时事件 |
| 界面 | `/api/v1/ui` | 布局和界面偏好 |

CRUD 是新增、读取、修改和删除四种基础数据操作。

---

## 4. 通用请求与响应结构

### 成功响应示例

以下 JSON 为目标契约示例。

```json
{
  "ok": true,
  "data": {
    "status": "ready"
  },
  "request_id": "req-example-001"
}
```

### 失败响应示例

```json
{
  "ok": false,
  "error": {
    "code": "NOTE_NOT_FOUND",
    "message": "指定的笔记不存在。",
    "retryable": false
  },
  "request_id": "req-example-002"
}
```

错误信息分成三个部分。

- `code` 供程序判断错误类型。
- `message` 供用户阅读。
- `retryable` 判断是否适合再次尝试。

程序内部异常堆栈仅进入脱敏后的诊断日志。

---

## 5. 错误码体系

拟定第一批错误码。

| HTTP | 错误码 | 用户含义 |
|---:|---|---|
| 400 | `INVALID_ARGUMENT` | 参数错误 |
| 400 | `INVALID_JSON` | 请求格式错误 |
| 401 | `SESSION_INVALID` | 会话失效 |
| 403 | `PERMISSION_DENIED` | 权限不足 |
| 403 | `APPROVAL_REQUIRED` | 需要审批 |
| 404 | `NOTE_NOT_FOUND` | 笔记不存在 |
| 404 | `AGENT_NOT_FOUND` | 智能体不存在 |
| 409 | `NOTE_CONFLICT` | 笔记发生编辑冲突 |
| 409 | `EDGE_DUPLICATE` | 关系重复 |
| 409 | `FLOW_CYCLE` | 自动关系形成循环 |
| 409 | `REQUEST_CONFLICT` | 重复请求内容不一致 |
| 409 | `TURN_ALREADY_FINISHED` | 任务已经结束 |
| 410 | `EVENT_CURSOR_EXPIRED` | 事件续传窗口已过期 |
| 422 | `SCHEMA_VALIDATION_FAILED` | 数据结构不符合契约 |
| 503 | `AGENT_UNAVAILABLE` | 智能体暂时不可用 |
| 504 | `AGENT_TIMEOUT` | 智能体执行超时 |
| 500 | `STORAGE_ERROR` | 数据保存异常 |
| 500 | `INTERNAL_ERROR` | 未预期错误 |

错误码的最终权威定义保存在契约中，由后端及前端引用。

禁止在多个模块各自维护一套相同错误码。

---

## 6. 请求标识与幂等

幂等是指一次操作因为网络或界面问题被重复提交，也不会造成不必要的重复执行。

例如，用户发送了一条会产生模型费用的任务。

```text
第一次提交
    ↓
智能体已经开始运行
    ↓
界面连接中断
    ↓
界面重新提交
```

系统必须能够识别这是同一次任务。

### 标识符职责

| 字段 | 用途 |
|---|---|
| `request_id` | 追踪一次 HTTP 请求 |
| `idempotency_key` | 识别同一业务操作的重复提交 |
| `turn_id` | 识别智能体任务 |
| `tool_call_id` | 识别一次工具调用 |
| `event_id` | 识别工作区事件流的位置 |

`[D2]` 现有 `RequestLog` 已具备请求摘要和结果重放机制。

迁移规则：

- 旧接口的 `request_id` 继续保留去重语义。
- 新接口将请求追踪和业务去重分开。
- 任务启动前保存幂等记录。
- 相同标识、相同内容返回已有任务信息。
- 相同标识、不同内容返回冲突错误。
- 执行状态不明确时禁止自动重复执行。

---

## 7. 分页与查询

对于任务历史、工具调用和流程执行记录，统一采用游标分页。

游标可以理解为“上一次读取到的位置”。

拟议默认值：

| 参数 | 默认值 |
|---|---|
| `limit` | 50 |
| 最大 `limit` | 200 |
| 默认排序 | 时间与唯一标识组合 |
| `cursor` | 下一页读取位置 |

旧版笔记与流程图接口继续保留当前完整列表行为，避免迁移期间破坏前端显示。

---

# 六、实时智能体通信设计

## 1. 为什么选择 SSE

SSE 是 Server-Sent Events，即服务器发送事件。

普通 HTTP 请求通常一次请求返回一次完整响应。SSE 可以让服务器持续向界面发送任务事件。

### 三种通信方式比较

| 项目 | 定时轮询 | SSE | WebSocket |
|---|---|---|---|
| 实现难度 | 低 | 中 | 较高 |
| 实时输出 | 一般 | 支持 | 支持 |
| 客户端持续发送 | 普通请求 | 配合 HTTP | 支持 |
| 事件续传 | 需自行设计 | 可使用事件 ID | 需自行设计 |
| 适配现有 HTTP 服务 | 好 | 好 | 需要额外处理 |
| 本项目建议 | 兼容保留 | 首选 | 后续按需评估 |

SSE 标准定义了事件 ID 和断线重连时的 `Last-Event-ID` 行为。[HTML SSE 官方标准](https://html.spec.whatwg.org/multipage/server-sent-events.html)

结合现有工作台结构，采用：

**HTTP 负责发送命令，SSE 负责持续返回结果。**

```text
            VivianAgent UI
                   │
       ┌───────────┴───────────┐
       │                       │
       ▼                       ▼
 HTTP 命令通道            SSE 事件通道
       │                       ▲
       │ 启动任务               │ 文本增量
       │ 取消任务               │ 工具请求
       │ 批准操作               │ 审批请求
       │ 拒绝操作               │ 执行结果
       ▼                       │
         AgentRuntime / EventBus
```

即使一个任务正在等待审批，审批请求也能从独立的 HTTP 通道进入。

## 2. 智能体任务接口

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/api/v1/agents` | 查询智能体 |
| GET | `/api/v1/tools` | 查询工具 |
| POST | `/api/v1/turns` | 启动任务 |
| GET | `/api/v1/turns/{id}` | 查询任务状态 |
| POST | `/api/v1/turns/{id}/cancel` | 取消任务 |
| POST | `/api/v1/approvals/{id}` | 审批工具 |
| GET | `/api/v1/events?since=` | 订阅事件 |

启动任务成功后返回 HTTP 202 和任务 ID。

不要求 HTTP 请求一直等待模型执行完成。

## 3. 七类标准事件

按你的原始要求保留。

| 事件 | 含义 |
|---|---|
| `TurnStarted` | 任务已启动 |
| `TextDelta` | 输出增量文字 |
| `ToolCallRequested` | 请求使用工具 |
| `ApprovalRequested` | 等待用户审批 |
| `ToolResult` | 工具返回结果 |
| `AgentError` | 执行出现异常 |
| `TurnFinished` | 任务结束 |

### 文本事件示例

```json
{
  "event_id": "epoch1:108",
  "type": "TextDelta",
  "turn_id": "turn-example-001",
  "seq": 3,
  "ts": "2026-12-13T08:00:00.125Z",
  "data": {
    "text": "正在整理资料"
  }
}
```

### 取消完成事件示例

```json
{
  "event_id": "epoch1:109",
  "type": "TurnFinished",
  "turn_id": "turn-example-001",
  "seq": 4,
  "ts": "2026-12-13T08:00:01.125Z",
  "data": {
    "reason": "cancelled"
  }
}
```

每个任务内部通过 `seq` 保证顺序。整个工作区事件连接通过独立的 `event_id` 进行续传。

---

## 4. SSE 事件缓冲与断线续传

这是提示词明确要求在实施前确认的技术参数。

### 推荐默认值

`[假设]`

| 参数 | 推荐值 |
|---|---|
| 订阅范围 | 当前工作区 |
| 事件最大数量 | 10,000 条 |
| 最大保留时间 | 30 分钟 |
| 最大缓冲体积 | 32 MiB |
| 缓冲位置 | 内存 |
| 原始流式事件落盘 | 否 |
| 任务最终结果落盘 | 是 |
| 已完成审批记录落盘 | 是 |
| 心跳间隔 | 15 秒 |
| 首次重连间隔 | 2 秒 |
| 最大重连间隔 | 30 秒 |

数量、时间、体积任一达到限制时，按最旧事件优先淘汰。

这里的 10,000 条是容量上限，不能保证高频输出时一定能够保留完整的 30 分钟。

### 为什么采用内存缓冲

- 避免每一个文字增量都写入数据库。
- 降低频繁磁盘写入对交互性能的影响。
- 避免将全部实时输出重复长期保存。
- 最终任务状态、结果和必要的审批记录仍然能够恢复。

### 正常续传过程

```text
事件 101  已接收
事件 102  已接收
事件 103  已接收
       │
    连接断开
       │
事件 104  保留在缓冲区
事件 105  保留在缓冲区
事件 106  保留在缓冲区
       │
    重新连接
       │
 GET /api/v1/events?since=epoch1:103
       │
       ▼
补发 104、105、106
       │
继续实时接收
```

### 特殊情况的处理

| 情况 | 处理方法 |
|---|---|
| 接收到重复事件 | 根据事件 ID 和任务序号去重 |
| 客户端断线 | 在缓冲范围内补发 |
| `Last-Event-ID` 与 `since` 同时存在 | 自动重连时优先使用有效的 `Last-Event-ID` |
| 事件已经被淘汰 | 返回续传过期状态并重新获取任务快照 |
| 服务重新启动 | 识别新的事件周期，重新同步状态 |
| 订阅者处理过慢 | 限制单连接待发送数据，必要时断开后恢复 |
| 用户取消任务 | 停止对应任务，最终发送取消终态 |
| 等待审批时断线 | 保留待审批状态，不自动批准 |

对于浏览器原生 `EventSource` 难以直接读取 HTTP 410 响应正文的问题，客户端将使用普通 HTTP 快照检查完成游标恢复判断，避免无限重连。

订阅事件沿用现有桌面会话保护，不通过 URL 携带会话令牌。

---

## 5. 第一条新版接口选择

建议在 P3.2 首次实施：

```text
GET /api/v1/health
```

原因：

- 只读操作。
- 不修改用户数据。
- 不需要模型调用。
- 适合验证前后端契约。
- 可以检查应用启动后的运行状态。

`[D2]` 当前 `LocalService.health()` 已经提供服务、宿主和构建相关信息。

新版接口需要明确区分：

| 状态 | 含义 |
|---|---|
| `ready` | 工作台核心功能可用 |
| `degraded` | 工作台可用，部分可选能力不可用 |
| `unavailable` | 工作台核心服务不可用 |

例如 Minimal Agent 没有安装时，用户仍能使用笔记、流程图和文件浏览功能。

健康检查不得向普通界面返回密钥和敏感的内部诊断信息。

---

## 6. 契约测试与质量门禁

未来接口变动需要经过以下流程。

```text
修改唯一契约
      ↓
生成客户端与类型
      ↓
验证接口请求
      ↓
验证后端响应
      ↓
执行兼容测试
      ↓
允许交付
```

| 修改行为 | 检查结果 |
|---|---|
| 后端删除必需字段 | 失败 |
| 后端返回错误类型 | 失败 |
| 前端使用不存在的接口 | 失败 |
| 重复维护错误码 | 失败 |
| 生成文件与契约不一致 | 失败 |
| 旧接口行为被破坏 | 失败 |
| 新增可选字段 | 完成兼容验证后允许 |
| 旧数据迁移失败 | 阻止发布 |

---

## 检查方式

执行 Contract 套件，核对 OpenAPI 与客户端。

## 违反后果

出现响应或生成文件偏离契约时阻止发布，记录差异并回到上一个通过验收的批次。

## 2026-12-17 编排接口

`POST /api/v1/orchestration` 在原有同源和会话边界内处理 GraphCommand。load 加载保存配置和本进程最近一次运行，save 覆盖当前工作区的一份配置，start 按 request 去重，status 只取快照，decide 绑定运行编号及当前决定令牌，cancel 仅停止指定活动运行。返回对象遵循 orchestrateResponse。首次启动可能需要加载依赖，前端按需查询，禁止因暂时未收到响应自动重发启动命令。去重和 LangGraph 检查点仅在进程内有效。
