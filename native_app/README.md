# native_app — M9 PySide6 桌面外壳

分层：应用外壳（Python/PySide6），**不修改** `vivian_agent/` 内核与 `raven/`。

## 启动

```powershell
# 推荐：launcher 先试默认（多进程 + 沙箱开启），失败才回退一次
& raven\.venv\Scripts\python.exe -m native_app.launch

# 调试：直接运行并自行提供 QtWebEngine 环境
& raven\.venv\Scripts\python.exe -m native_app.main
```

## 窗口策略

- 主窗口 = QWebEngineView → 18700（完整工作台）。
- 每个可见笔记 = 独立无边框 QMainWindow（`?embed=note&id=...`），标题区拖动、右下 QSizeGrip 缩放、关闭按钮只关窗不删笔记。
- 置顶笔记使用 `WindowStaysOnTopHint`；隐藏笔记不创建窗口。
- **关主窗口 = 关闭全部浮窗并退出进程**（避免孤儿进程）。后端复用 18700；只有服务不存在时才由外壳启动并在退出时结束。

## 全局热键（M9 阶段 2）

- **Ctrl+Shift+N**：建一篇真实笔记（`POST /api/notes`）→ 立刻开浮窗、停在「对话」页签、光标在输入框里；
  主窗口同步刷新笔记树。**不会自动发消息**（出站仍走隐私确认）。
- 后端优先级：有 `keyboard` 库就用库 → 否则 Win32 `RegisterHotKey`（ctypes）→ 首选键被占用时回退 `Ctrl+Alt+N`
  并在界面 toast + 日志里明说；全部失败也会明说，不假装成功。
- 退出时一定 `UnregisterHotKey`；同一进程内按住不放不会连开多扇窗（1500ms 防抖）。
- 自检（证据用）：`M9_HOTKEY_SELFTEST=1` 会让外壳在页面就绪后向自己投递一条 `WM_HOTKEY`，
  验证「注册 → 消息泵 → 原生事件过滤器 → 建笔记 + 开窗」整条链，结果写 `.m9-tmp/hotkey-selftest.json`，
  并在关窗时删掉自己建的测试笔记。

## 环境变量（验证/隔离用）

| 变量 | 作用 |
|---|---|
| `M9_SERVICE_PORT` | 外壳访问的内服务端口（默认 18700）；隔离验证时指向临时端口，**不碰用户正在用的实例** |
| `M9_QT_READY_PATH` | ready marker 路径（launcher 与子进程之间握手） |
| `M9_QT_FALLBACK` | launcher 检测默认参数失败后置 1，子进程据此注入回退参数 |
| `M9_AUTO_CLOSE_MS` | 自检用：N 毫秒后自动关主窗口（验证完不留窗口） |
| `M9_CAPTURE_DIR` | 自检用：8 秒后把主窗口与全部浮窗 `grab()` 成 PNG |
| `M9_HOTKEY_SELFTEST` | 自检用：投递 WM_HOTKEY 验证热键链路并写证据 JSON |

## QtWebEngine 参数策略（硬性）

默认：多进程 + 沙箱开启，**默认不出现 `--no-sandbox`**。
如果默认启动在 30 秒内没有写出 ready marker，launcher 会：

1. 结束默认子进程树；
2. 在日志 `native_app/.runtime/qt-launch.log` 写 `default qt failed ... retrying once with fallback flags`；
3. 仅回退一次使用 `--single-process --no-sandbox --disable-gpu ...`，日志写 `fallback qt ready (...) documented fallback`。

该回退只用于本机/沙箱兼容，不作为默认分发参数。

## 证据

- `docs/m9-qt-smoke.md`（阶段 0 冒烟）
- `docs/m9-verification.md`（阶段 1–3，后续补）
