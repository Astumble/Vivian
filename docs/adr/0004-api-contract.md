# ADR 0004-api-contract

Accepted · 2026-12-13 · 用户统一授权

## 适用范围与硬规则

# 第四部分：ADR-0004 API 契约技术选型

拟保存位置：

`D:\WarehouseProject\VivianAgent\docs\adr\0004-api-contract.md`

**状态：Accepted（已确认）**

## 1. 背景

`[D2][D3]` 当前工作台已经具备 HTTP 客户端，但接口的路径、字段和返回结构分散在前后端代码中。

可能出现以下维护问题：

```text
后端修改字段
      ↓
前端仍读取旧字段
      ↓
数据展示异常
      ↓
用户实际操作时才发现
```

目标是在开发期间自动发现这种不一致。

## 2. 三种方案比较

| 项目 | 手写 Python/JS 类型 | JSON Schema | OpenAPI 3.1 |
|---|---|---|---|
| 字段统一 | 较弱 | 强 | 强 |
| HTTP 路由描述 | 手工维护 | 需要额外维护 | 统一描述 |
| 请求及响应校验 | 手工 | 支持 | 支持 |
| 文档生成 | 手工 | 需补充 | 支持 |
| 客户端生成 | 需自行实现 | 需要额外适配 | 工具体系成熟 |
| 初期学习成本 | 低 | 中 | 中 |
| 长期扩展能力 | 一般 | 好 | 好 |

## 3. 推荐方案

采用 **OpenAPI 3.1.1** 作为 HTTP 接口契约格式。

OpenAPI 3.1.1 的 Schema Object 支持基于 JSON Schema 2020-12 的数据结构描述，可以同时描述路由和字段规则。[OpenAPI 3.1.1 官方规范](https://spec.openapis.org/oas/v3.1.1.html)

数据流如下。

```text
          OpenAPI 契约
               │
      ┌────────┼────────┐
      ▼        ▼        ▼
 Python校验  JS客户端   接口文档
      │        │
      └────┬───┘
           ▼
        契约测试
```

首版契约采用 JSON 格式，便于 Python 标准库读取，暂不引入 YAML 解析依赖。

### 目标契约目录

```text
contracts\
└─ api\
   └─ v1\
      ├─ openapi.json
      ├─ schemas\
      │  ├─ common.json
      │  ├─ errors.json
      │  ├─ notes.json
      │  ├─ edges.json
      │  ├─ agents.json
      │  └─ events.json
      └─ examples\
```

这些文件属于同一套契约，通过引用复用定义。

生成的客户端是派生产物，不允许通过直接修改生成文件改变契约。

`[待诊断]` 正式生成工具和校验器的选型，需要在 P3.2 前完成版本、许可证及 Python 3.14 兼容测试。

---

## 检查方式

```powershell
Set-Location D:\WarehouseProject\VivianAgent
.\scripts\test.ps1 -Suite Contract
```

## 违反后果与回滚

未通过 Contract 验证禁止切换。恢复批次前清单，保留 M13.22 的既有入口和数据格式。数据变更仅在副本演练，原件保持不动。

## 重新评估

上游兼容性、离线能力或性能基线出现变化时补充新 ADR，保留本决定及验证记录。
