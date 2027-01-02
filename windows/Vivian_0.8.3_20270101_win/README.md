# VivianAgent 0.8.3 · 从源码运行

[项目主页](https://github.com/Astumble/Vivian) · [许可](https://github.com/Astumble/Vivian/blob/v0.8.3-agent/LICENSE) · [第三方来源](https://github.com/Astumble/Vivian/blob/v0.8.3-agent/THIRD_PARTY_NOTICES.md)

只想使用程序时，下载[免安装包](https://github.com/Astumble/Vivian/releases/download/v0.8.3-agent/VivianAgent_0.8.3_20270101_win-x64-portable.zip)，完整解压后双击本目录内的 `Vivian.exe`。以下构建步骤用于开发者。

## 构建工作台

使用 Windows x64、PowerShell 7、Python 3.14.7、uv、npm 和 .NET Framework 编译器。在本目录执行以下命令。安装依赖需要网络。请在全新目录操作。

```powershell
uv venv --python 3.14.7 .venv
uv pip install --python .venv/Scripts/python.exe -r requirements/requirements.lock -r requirements/desktop.lock
npm.cmd ci --ignore-scripts --no-audit --no-fund
.\scripts\build-gui.ps1
```

1. 按 [BGE 模型说明](models/bge-small-zh-v1.5/README.md) 放置并校验 `model.onnx` 和 `tokenizer.json`。也可从同版免安装包的同一目录取得这两个文件。
2. 用 `Vivian.cmd` 查看启动日志，或双击生成的 `Vivian.exe`。保留同目录下的依赖和子目录。打开“查记忆”可搜索当前项目已保存的问答。
3. 需要在线对话时用 `Configure-Keys.cmd` 配置自己的服务凭据。先确认会提交哪些数据及服务费用。配置后的目录请勿分享。

## 可选功能

- 语音训练、识别、合成及音色质检另需 GPT-SoVITS 等环境和获得许可的素材。语音模块的默认工具目录为 `D:\Tools\GPT-SoVITS`。参见 [CAM++ 说明](models/cam-plus/README.md)。
- 面捕另需 `requirements/face.lock` 中的依赖和匹配的模型。独立环境位于 `.scratch/interaction/face-runtime`，模型摘要见 `app/native_app/interaction/face_worker.py`。桌面文字识别的构建脚本为 `scripts/build-interaction-ocr.ps1`，依赖 Windows SDK 10.0.26100.0。仅按需授权设备和桌面访问。
- 角色控制需自备角色、Cubism 及相应工具。字符续写可通过 `VIVIAN_TINY_PYTHON` 指定独立、装有 CPU 版 PyTorch 的解释器。离线基准评估需要另备评估数据，常规检索不需要这批数据。
- [交互协议](contracts/interaction_v1/README.md) · [记忆协议](contracts/v1/README.md) · [Harness 许可](harness/LICENSE) · [Harness 第三方声明](harness/THIRD_PARTY_NOTICES.md)

VivianAgent 自有部分仅供非商业使用。二次开发须保留原作者 Astumble、项目名、原仓库地址和许可，并说明主要改动。
