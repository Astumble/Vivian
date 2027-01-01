# Vivian 0.8.3 · Windows 源码

Windows 桌面工作台，支持本机记忆检索、工作流、语音交互和 Live2D 控制。与 [VivianInspector 0.1.1](../VivianInspector_0.1.1_20270101_win/README.md) 按相对路径配套，测试台另建 Python 环境。保留两个源码目录的名称和相邻位置。M01 独立入口会按相对路径加载测试台模块。

## 从源码运行

使用 Windows x64、PowerShell 7、Python 3.14.7、uv 和 npm。请在本目录执行。依赖安装需要对应软件源可用。

```powershell
uv venv --python 3.14.7 .venv
uv pip install --python .venv/Scripts/python.exe -r requirements/requirements.lock -r requirements/desktop.lock
npm.cmd ci --ignore-scripts --no-audit --no-fund
.\scripts\build-gui.ps1
```

按 [BGE 模型说明](models/bge-small-zh-v1.5/README.md) 准备模型及分词器，校对文件指纹。运行 `Vivian.cmd` 查看启动日志，或双击构建得到的 `Vivian.exe`。启动器构建依赖 Windows 的 .NET Framework 编译器。第一次配置连接时使用 `Configure-Keys.cmd`。不要把个人配置、密钥、对话或本机项目加入 Git。

## 可选功能

- 交互演示入口为 `Interaction.vbs`。需要合成测试音时，在具有简体中文离线 SAPI 语音的 Windows 上运行 `.\qa\gsv_training\synthetic.ps1`。该脚本在本机生成测试清单及音频。
- 音色质检按 [CAM++ 模型说明](models/cam-plus/README.md) 准备文件。训练和合成还需要单独安装 GPT-SoVITS 及相应模型。预设路径为 `D:\Tools\GPT-SoVITS`。
- Live2D 演示入口为 `Live2D.vbs`。角色素材、Cubism 和外部工具需自行准备并确认使用权限。可通过 `VIVIAN_LIVE2D_PORTABLE` 指定相应工具目录。
- 桌面文字识别的构建脚本为 `.\scripts\build-interaction-ocr.ps1`，依赖 Windows SDK 10.0.26100.0。设备和桌面权限按功能单独开启。
- [交互协议](contracts/interaction_v1/README.md) · [交互控制台接口](reports/interaction/API.md) · [Live2D 接口](reports/live2d/API.md) · [记忆协议](contracts/v1/README.md)

## 验证范围

本版改进会话内原文选择和决定有效性识别。改写提问、历史时点与无答案场景仍可能误召回。桌面大图交互及生成式回答未完成验收。

```powershell
.\.venv\Scripts\python.exe -I -B -X utf8 -m pytest -c pytest.ini tests/test_host_health.py tests/v7/test_v04_cases.py tests/v7/test_v04_memory.py -q
.\node_modules\node-win-x64\bin\node.exe --test qa/flow-alignment.test.mjs
```

源码保留可公开的测试代码。涉及旧版本基线、隐藏验收集、外部模型、历史报告或专用硬件的用例需要额外资源。凭据及用户路径的公开测试样例使用虚构占位值。新闻数据快照、个人工作区、运行记录和安装好的依赖均未随源码分发。

运行框架包含 [DeepSeek Harness 上游快照](https://github.com/deepseek-ai/deepseek-harness/tree/a27af8b2726eccfcbdbffc1c79b5100248bb81bc) 中的适配 SDK 和测试辅助文件。参见 [许可](harness/LICENSE) 和 [第三方声明](harness/THIRD_PARTY_NOTICES.md)。上游文档中未随附的示例与包可在该快照查阅。

验证记录包含 36 项主程序离线检查、7 项画布几何测试和 11 项监测器检查。单独的 CPU 训练集成检查需另备训练环境，语音样例变动检查需先生成本机测试音频。源码包未包含这些资源。
