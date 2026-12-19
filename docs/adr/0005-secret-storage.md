# ADR 0005-secret-storage

Accepted · 2026-12-13 · 用户统一授权

## 适用范围与硬规则

## 4.4 ADR-0005 密钥存储选型

| 方案 | 特点 | 决策 |
|---|---|---|
| Windows Credential Manager | 使用 Windows 用户凭据管理能力 | 首选 |
| Windows DPAPI | 应用管理加密数据及保存位置 | 备选 |
| 工作区明文配置 | 密钥易进入备份与发布材料 | 禁止新增 |

采用 Windows Credential Manager 作为 VivianAgent 新增凭据的首选存储方式，通过独立 `SecretStore` 接口读取。

Windows 凭据接口与当前用户登录上下文相关，DPAPI 通常也绑定用户和计算机环境。参考 [Microsoft Credential Manager](https://learn.microsoft.com/en-us/windows/win32/api/wincred/nf-wincred-credwritew) 和 [Microsoft DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata)。

实现要求：

- 优先使用 Python 标准库 `ctypes` 调用 Windows 原生接口。
- 不将密钥写入项目数据库。
- 不写入日志、截图、交接文档和源码快照。
- 不读取或迁移外部 Agent 已有的真实密钥进行测试。
- 未提供凭据时保留离线功能。
- 外部 Minimal、Raven 配置通过兼容适配器保留已有行为。
- 使用独立测试凭据执行存储、读取和清理验证。

---

## 检查方式

```powershell
Set-Location D:\WarehouseProject\VivianAgent
.\scripts\test.ps1 -Suite Security
```

## 违反后果与回滚

未通过 Security 验证禁止切换。恢复批次前清单，保留 M13.22 的既有入口和数据格式。数据变更仅在副本演练，原件保持不动。

## 重新评估

上游兼容性、离线能力或性能基线出现变化时补充新 ADR，保留本决定及验证记录。
