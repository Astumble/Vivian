# ADR 0006-environment-and-build

Accepted · 2026-12-13 · 用户统一授权

## 适用范围与硬规则

## 5.1 环境管理

采用独立 Python 项目环境。

| 技术 | 选择 |
|---|---|
| Python | 以现有 3.14.7 为初始兼容基线 |
| 环境管理 | uv |
| 项目配置 | pyproject.toml |
| 依赖锁定 | uv.lock |
| 单元测试 | pytest |
| 静态检查 | Ruff |
| 类型检查 | mypy |
| 覆盖率 | coverage |
| 本地门禁 | pre-commit 与 PowerShell CI |
| 桌面交付 | 保留 PyInstaller |
| 前端 | 原生 ES Module |
| 项目库 | 原有 Vite 工程 |

### 工程环境 ADR 补充

新增 ADR-0006，对比：

- uv 与标准 `venv + pip`。
- 现有 PyInstaller 与其他打包方案。

优先沿用现有工具链。安装或锁定依赖前，逐项验证 Windows、Python 3.14、许可证及可用安装包，不提前编造版本号。

新环境不得修改 `raven\.venv`。

标准 venv + pip 依赖少，需额外维护锁文件和同步逻辑。采用现有 uv 生成冻结锁。PyInstaller 可沿用已有 Qt、Rhine 交付脚本，切换到 Nuitka 需要重新验证编译器、原生资源与插件收集。本版保留 PyInstaller。

## 检查方式

```powershell
Set-Location D:\WarehouseProject\VivianAgent
.\scripts\test.ps1 -Suite All
```

## 违反后果与回滚

未通过 All 验证禁止切换。恢复批次前清单，保留 M13.22 的既有入口和数据格式。数据变更仅在副本演练，原件保持不动。

## 重新评估

上游兼容性、离线能力或性能基线出现变化时补充新 ADR，保留本决定及验证记录。
