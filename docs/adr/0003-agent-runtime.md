# ADR 0003-agent-runtime

Accepted · 2026-12-13 · 用户统一授权

## 适用范围与硬规则

## 3.1 架构选型

| 方案 | 优点 | 主要代价 |
|---|---|---|
| 继续扩展同步 Adapter | 修改较少 | 取消、审批和实时输出实现困难 |
| 完全异步重写 | 异步能力完整 | 大量现有代码需要改造 |
| 统一事件运行时＋旧接口适配 | 兼容性好，便于扩展 | 需要管理任务状态和事件顺序 |

采用第三种方案。

保留当前 `AgentAdapter.run_turn()`，通过兼容适配器逐个对接新的运行时协议。

## 3.2 智能体整体架构

```text
                  用户工作台
                      │
                      ▼
                   API v1
                      │
                      ▼
              TurnService
               任务应用服务
                      │
        ┌─────────────┼─────────────┐
        ▼             ▼             ▼
 AgentRegistry    TurnManager    EventBus
  智能体注册表     任务管理器      事件总线
        │             │             │
        ▼             ▼             ▼
  AgentRuntime    任务状态库       SSE事件
        │
  ┌─────┼──────────────┐
  ▼     ▼              ▼
Minimal Raven       FakeAgent
  │     │              │
  └─────┼──────────────┘
        ▼
    ToolRegistry
      工具注册表
        │
        ▼
    PermissionPolicy
      权限检查
        │
        ▼
    ApprovalService
      审批服务
        │
        ▼
    WorkspaceRepository
      工作区数据访问
```

## 3.3 AgentRuntime 统一协议

严格采用用户指定的五个方法。

| 接口 | 职责 |
|---|---|
| `health()` | 检查智能体可用性 |
| `start_turn(request)` | 创建并开始执行任务 |
| `stream(turn_id)` | 按顺序产生任务事件 |
| `approve(turn_id, tool_call_id, decision)` | 提交独立审批结果 |
| `cancel(turn_id)` | 请求取消当前任务 |

保留 `name` 作为智能体唯一标识。

`stream()` 使用阻塞生成器，消费者在独立工作线程中迭代。Qt 界面线程不得直接等待模型输出。

## 检查方式

```powershell
Set-Location D:\WarehouseProject\VivianAgent
.\scripts\test.ps1 -Suite Agent
```

## 违反后果与回滚

未通过 Agent 验证禁止切换。恢复批次前清单，保留 M13.22 的既有入口和数据格式。数据变更仅在副本演练，原件保持不动。

## 重新评估

上游兼容性、离线能力或性能基线出现变化时补充新 ADR，保留本决定及验证记录。
