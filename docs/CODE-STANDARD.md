# CODE-STANDARD.md — 我们自己的代码规范（教学型）

> **适用对象**：`D:\WarehouseProject\VivianAgent\vivian_agent\` 与 `tests_ours\` 下的**我们自己的代码**。
> **不适用**：`D:\WarehouseProject\VivianAgent\raven\`（Raven 上游副本）——那里沿用 Raven 自己的 `raven/AGENTS.md`（**英文注释、不随意加注释**），我们只在必要时改它的 hook，不改它的风格。
>
> **为什么要单独一份**：项目所有者是 **Python 初学者**，这个项目同时是他的**学习载体**。所以我们的代码要**可读 > 简洁**，注释要能当教材看。
> **权威关系**：本文是 `PROMPT-SPEC.md` 第 3 章的下位契约；冲突时以 `PROMPT-SPEC.md` 为准。

---

## 1. 代码放哪：目录结构契约（**禁止上帝文件**）

```
D:\WarehouseProject\VivianAgent\
├─ vivian_agent\                    ← 我们自己的 Python 包（新代码的唯一落点）
│  ├─ __init__.py                   ← 包说明 + 版本号
│  ├─ cli\                          ← 命令行层（只做参数解析与转发，不含业务逻辑）
│  │  ├─ __init__.py
│  │  └─ versioning_cli.py
│  ├─ versioning\                   ← 版本档案域（M3 主体）——一个"名词"，一个包
│  │  ├─ __init__.py
│  │  ├─ contract.py                ← 数据类型与契约：Version / Manifest / LedgerEntry
│  │  ├─ store.py                   ← 存储层：versions / blobs / snapshots 的读写
│  │  ├─ ledger.py                  ← 变更账本：追加 / 按 entry_id 查 / 逆序重放
│  │  ├─ rollback.py                ← 回滚编排：单次 / 整体 / 前滚
│  │  ├─ activate.py                ← 启用：对接 SwapCoordinator
│  │  └─ verify.py                  ← 自验证：逐文件哈希比对
│  └─ shared\                       ← 跨域工具（无业务语义，谁都能用）
│     ├─ __init__.py
│     ├─ hashing.py                 ← sha256 / 内容寻址路径
│     └─ atomic_io.py               ← 原子写（临时文件 + rename）
├─ tests_ours\                      ← 我们自己的测试（**不混入 raven\tests**）
│  ├─ test_versioning_contract.py
│  ├─ test_versioning_rollback.py
│  └─ ...
├─ docs\                            ← 文档
├─ raven\                           ← 上游副本（尽量只改 hook）
├─ SETUP.md / run.ps1 / run.cmd / PROMPT-SPEC.md / AGENT-START.md
```

### 1.1 硬性结构规则（逐条可检查）

| # | 规则 | 判定方式 |
|---|---|---|
| R1 | **单文件 ≤ 400 行**。超过就按职责拆文件 | `(Get-Content f).Count` |
| R2 | **单函数 ≤ 60 行**。超过就抽子函数 | 人工/`ruff` 辅助 |
| R3 | **一个文件只负责一个"名词"**。文件名 = 它负责的东西 | 人工评审 |
| R4 | **层间依赖单向**：`cli → 领域包 → shared`。**禁止反向**，禁止跨域互相 import 内部模块 | 人工评审 + 一条 import 检查脚本 |
| R5 | **每个包必须有 `__init__.py`**，且写模块级 docstring（中文）说明"这个包负责什么" | 人工 |
| R6 | **禁止 800 行以上的单文件**；出现即视为返工 | 自动检查 |
| R7 | **测试文件命名**：`test_<模块>_<方面>.py`（如 `test_versioning_rollback.py`） | 命名检查 |
| R8 | **`raven/` 副本内新增/修改的文件必须逐条列进报告**，说明"为什么不能放在 vivian_agent 里" | 报告要求 |

> **R1/R6 的目的是防止"上帝文件"**：让每个文件小到"一眼能看完"，这对初学者理解全局至关重要。

### 1.2 分层职责（不要越界）

| 层 | 只做 | 绝不做 |
|---|---|---|
| `cli\` | 解析参数、调领域函数、打印结果 | 业务判断、直接读写磁盘 |
| `versioning\` 等域包 | 该领域的业务逻辑 | 直接 `print`、解析命令行 |
| `shared\` | 无业务语义的通用工具 | 依赖任何域包 |

---

## 2. 注释规范（**教学型：要解释"是什么"和"为什么"**）

> ⚠️ **本项目的例外**：Raven 上游规定"不要随意加注释、只写英文"。**我们的 `vivian_agent\` 不受那条约束** —— 这里**鼓励**写注释，且**用中文**。

### 2.1 每个文件必须有「模块 docstring」（中文）

```python
"""
版本档案的存储层：负责 versions / blobs / snapshots 三种落盘结构。

所属层：领域层（versioning）
上游调用者：rollback.py、activate.py
下游依赖：shared.hashing、shared.atomic_io

学习提示：
本文件示范了「内容寻址存储（content-addressed storage）」的做法 ——
用文件内容的 sha256 当文件名，同样的内容只存一份。
"""
```

必须回答四件事：**这个文件干什么 / 属于哪层 / 谁调它 / 它调谁**（可选加"学习提示"）。

### 2.2 每个类 / 函数必须有 docstring

```python
def rollback_entry(entry_id: str, *, dry_run: bool = False) -> RollbackResult:
    """
    按账本条目 ID 回滚「一次改动」。

    参数：
        entry_id: 账本里的条目 ID（形如 "e-0007"）
        dry_run:  只计算会改哪些文件，不真正写盘（默认 False）

    返回：
        RollbackResult：含改动文件清单、成功/失败数、失败原因

    异常：
        EntryNotFound: 账本里没有这个 ID
        HashMismatch:  还原后的哈希与账本记录不一致（说明存档被篡改）

    为什么这样设计：
        单次回滚必须能"只动它碰过的文件"，否则 B 改动回滚会误伤 A 改动。
        所以先查账本拿到文件清单，再逐文件从 blobs 还原 —— 不整树覆盖。
    """
```

### 2.3 关键代码块前要有行内注释（中文）

```python
# 先把临时文件写到同一目录下，再 rename —— rename 是原子操作，
# 这样即使中途断电，current 文件也不会处于"写了一半"的坏状态。
tmp = target.with_suffix(".tmp")
tmp.write_text(payload, encoding="utf-8")
os.replace(tmp, target)
```

**允许**解释"这一步在做什么"（初学者需要），**不要求**你只写"为什么" —— 这是对上游"只写 why"规则的**显式豁免**。

### 2.4 注释的硬性要求

| # | 要求 |
|---|---|
| C1 | 模块 / 类 / 函数**都必须有 docstring**，缺失视为未完成 |
| C2 | docstring 用**中文**；标识符（变量/函数/类名）仍用**英文** |
| C3 | 涉及"绕过某个坑"的代码，必须写清**坑是什么**（例：`# 不能直接用 os.geteuid()，Windows 没这个函数`） |
| C4 | **禁止**留 `# TODO` 而无主（谁做、何时做）；要么写清，要么不开 |
| C5 | **禁止**注释掉死代码；要留就说明"保留原因 + 何时删" |
| C6 | 每个模块末尾**可选**加「学习提示」段：本文件用到哪些 Python 知识点（如 `@dataclass`、`pathlib`、`os.replace` 原子性） |

---

## 3. 命名与风格

| 项 | 规则 |
|---|---|
| 变量/函数 | `snake_case`；函数名用**动词**（`rollback_entry`、`write_blob`） |
| 类 | `PascalCase`；数据类用 `@dataclass(frozen=True)` 优先 |
| 常量 | `UPPER_SNAKE_CASE` |
| 类型注解 | **所有公开函数必须写**（参数与返回值）。这是本项目对初学者的额外要求：类型注解是最好的文档 |
| 异常 | 自定义异常继承自项目基类（`vivian_agent.shared.errors.FusionError`），**不要裸 `raise Exception`** |
| 日志 | 用 `logging`，**不要 `print`**（`cli\` 层除外） |
| 路径 | 一律 `pathlib.Path`，禁止字符串拼路径 |

---

## 4. 测试要求

| # | 规则 |
|---|---|
| T1 | 我们自己的代码放 `tests_ours\`，**不混入 `raven\tests`** |
| T2 | 每个公开函数至少 1 个正例 + 1 个反例（异常路径） |
| T3 | 涉及磁盘的操作，必须用临时目录，**测试后清理** |
| T4 | 跑法：`.venv\Scripts\python.exe -m pytest tests_ours -q` |
| T5 | **先写契约测试**（数据结构、序列化往返），再写行为测试 |

---

## 5. 交付前自检清单（每次改完都跑一遍）

```powershell
# 1) 上帝文件检查：列出超过 400 行的 .py
Get-ChildItem 'D:\WarehouseProject\VivianAgent\vivian_agent' -Recurse -Filter *.py |
  Where-Object { (Get-Content $_.FullName).Count -gt 400 } |
  Select-Object FullName, @{n='Lines';e={(Get-Content $_.FullName).Count}}

# 2) 缺 docstring 的文件（粗查：文件里没有三引号）
Get-ChildItem 'D:\WarehouseProject\VivianAgent\vivian_agent' -Recurse -Filter *.py |
  Where-Object { -not ((Get-Content $_.FullName -Raw) -match '"""') } |
  Select-Object -ExpandProperty FullName

# 3) 我们的测试
& 'D:\WarehouseProject\VivianAgent\raven\.venv\Scripts\python.exe' -m pytest 'D:\WarehouseProject\VivianAgent\tests_ours' -q
```

**任一项不过 → 视为本轮未完成。**

---

## 6. 变更记录

| 版本 | 变更 |
|---|---|
| v1.0 | 建立规范：目录结构契约（防上帝文件 R1–R8）、教学型注释规范（C1–C6）、命名与风格、测试要求、自检清单 |
