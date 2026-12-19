# m9_qt_smoke — 平台能力验证脚本（非生产代码）

用途：M9 阶段 0 冒烟测试，验证 **PySide6 6.12.0 + QtWebEngine** 能否在 Python 3.14.7 上创建窗口并渲染 `http://127.0.0.1:18700/` 的工作台 UI。

这不是应用代码，也不是启动入口；M9 生产外壳从阶段 1 开始放在 `native_app/`。

## 运行

```powershell
# 1) 先确保 18700 在跑（可复用现有实例）
# 2) agent/沙箱环境需要回退参数（真实桌面优先默认参数）
$env:QTWEBENGINE_CHROMIUM_FLAGS='--no-sandbox --disable-gpu --single-process --disable-gpu-sandbox --no-zygote --disable-dev-shm-usage'
$env:QTWEBENGINE_DISABLE_SANDBOX='1'
& raven\.venv\Scripts\python.exe tools\m9_qt_smoke\smoke_qt.py
```

结果写入 `.m9-tmp/qt-smoke.png`（该目录被 gitignore）。

## 结论

- 默认多进程参数在 DSH agent 沙箱内会因命名管道/GPU 上下文被拒而 FATAL；
- 加单进程/禁沙箱参数后成功加载，标题为 "VivianAgent 工作台 · M8"，无缺 DLL/VC++ 错误；
- 生产启动器策略：**默认多进程+沙箱开启，失败才回退一次上述参数并打日志**。
