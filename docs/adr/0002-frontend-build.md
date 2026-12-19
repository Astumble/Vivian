# ADR 0002-frontend-build

Accepted · 2026-12-13 · 用户统一授权

## 适用范围与硬规则

## 4.1 ADR-0002 前端构建选型

| 方案 | 代价 | 采用情况 |
|---|---|---|
| 原生 ES Module | 需要额外静态检查和契约验证 | 工作台继续采用 |
| Vite 构建 | 增加构建与依赖管理 | Rhine 保持现状 |
| 全面迁入 TypeScript 框架 | 大量现有交互需要重写 | 不采用 |

工作台保留原生 JavaScript，逐步增加模块化、契约生成及自动检查。

Rhine 保留现有 Vite、TypeScript、Three.js 工程与授权资料。

### 工作台目录目标

```text
web\
├─ api\
├─ state\
├─ events\
├─ components\
├─ panels\
├─ features\
│  ├─ notes\
│  ├─ flow\
│  ├─ agents\
│  ├─ files\
│  └─ explore\
└─ styles\
```

优先拆分现有 705 行的 `notes.js`。

保留现有交互、主题、快捷键、窗口行为及高频拖动性能优化。

## 检查方式

```powershell
Set-Location D:\WarehouseProject\VivianAgent
.\scripts\test.ps1 -Suite Desktop
```

## 违反后果与回滚

未通过 Desktop 验证禁止切换。恢复批次前清单，保留 M13.22 的既有入口和数据格式。数据变更仅在副本演练，原件保持不动。

## 重新评估

上游兼容性、离线能力或性能基线出现变化时补充新 ADR，保留本决定及验证记录。
