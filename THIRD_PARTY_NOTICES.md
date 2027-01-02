# VivianAgent 0.8.3 的代码、模型和素材来源

[项目主页](https://github.com/Astumble/Vivian) · [项目许可](LICENSE) · [逐包依赖清单](docs/DEPENDENCIES-0.8.3.md)

本页区分直接改编的代码、随 Windows 免安装包提供的依赖、可选外部组件和早期版本参考。VivianAgent 的非商业条款只约束作者有权授权的部分。第三方项目保留各自的许可、版权、商标和署名要求。

## 直接采用和改编

| 上游项目 | VivianAgent 的用途和位置 | 许可与署名 |
| --- | --- | --- |
| [deepseek-ai/deepseek-harness](https://github.com/deepseek-ai/deepseek-harness/tree/a27af8b2726eccfcbdbffc1c79b5100248bb81bc) | 接入对话和工具调用。保留 Python SDK，应用的适配代码和配置在 `harness/vivian`。Node 运行端采用 `@deepseek-ai/dsh` 0.4.0-rc.1。 | MIT · Copyright (c) 2026 DeepSeek · [许可](https://github.com/Astumble/Vivian/blob/v0.8.3-agent/windows/Vivian_0.8.3_20270101_win/harness/LICENSE) · [上游第三方声明](https://github.com/Astumble/Vivian/blob/v0.8.3-agent/windows/Vivian_0.8.3_20270101_win/harness/THIRD_PARTY_NOTICES.md) |
| [LearnPrompt/ai-news-radar](https://github.com/LearnPrompt/ai-news-radar) | 资讯页面及其界面资源，位于 `app/src/vivian_agent/ui/radar`。新闻、外部文章和站点标识另归各自权利人。 | MIT · Copyright (c) 2026 LearnPrompt · [许可](https://github.com/Astumble/Vivian/blob/v0.8.3-agent/windows/Vivian_0.8.3_20270101_win/app/src/vivian_agent/ui/radar/LICENSE) |

以上路径相对于主程序目录。分发时请保留这些文件及依赖自带的版权声明。

## 免安装包附带的模型和运行环境

- 本机中文检索使用 [BAAI/bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5) 的 [Xenova ONNX 转换版](https://huggingface.co/Xenova/bge-small-zh-v1.5/tree/75c43b069aac4d136ba6bc1122f995fedcfd2781)，相关项目为 [FlagOpen/FlagEmbedding](https://github.com/FlagOpen/FlagEmbedding)。模型按 MIT 条款使用，随包保留 `notices/BGE-MIT.txt`（Copyright (c) 2022 staoxiao）。文件和摘要见 `models/bge-small-zh-v1.5/README.md`。推理使用 [microsoft/onnxruntime](https://github.com/microsoft/onnxruntime)、[huggingface/tokenizers](https://github.com/huggingface/tokenizers) 和 [numpy/numpy](https://github.com/numpy/numpy)。
- 桌面环境使用 [python/cpython](https://github.com/python/cpython)、[Qt for Python / PySide6、Shiboken](https://code.qt.io/cgit/pyside/pyside-setup.git/)、[Qt WebEngine](https://code.qt.io/cgit/qt/qtwebengine.git/)、[mhammond/pywin32](https://github.com/mhammond/pywin32) 和 [nodejs/node](https://github.com/nodejs/node)。Qt 相关库按适用的 LGPL 条款动态加载，可替换兼容版本。允许为调试对这些库的修改而进行必要的逆向工程。对应源码、构建资料和替换方式见运行包 `notices/NOTICE.md`。
- 工作流、数据存储和模型接口相关依赖包括 [langchain-ai/langgraph](https://github.com/langchain-ai/langgraph)、[asg017/sqlite-vec](https://github.com/asg017/sqlite-vec)、[modelcontextprotocol/python-sdk](https://github.com/modelcontextprotocol/python-sdk) 和 [openai/openai-python](https://github.com/openai/openai-python)。附带 SDK 不代表已开通任何在线服务。
- Harness 的依赖包括 [deepseek-ai/dsh-libreoffice-kit](https://github.com/deepseek-ai/dsh-libreoffice-kit)、[lovell/sharp-libvips](https://github.com/lovell/sharp-libvips) 和 [libvips/libvips](https://github.com/libvips/libvips)。上游的开发工具和扩展沿用上游包名。
- [依赖清单](docs/DEPENDENCIES-0.8.3.md) 按名称和版本列出 Python 与 npm 包及其声明的仓库。运行包另附 `notices/`、`.venv/Scripts/LICENSE.txt`、Python 包元数据和 `node_modules` 内的许可证。许可范围、再分发条件以各自的许可全文为准。

## 可选对接和外部资源

这些能力需要另备环境、模型或素材。相关项目的完整运行环境、用户音色、角色和商业 SDK 未随本版提供。

| 功能 | 项目和资源 |
| --- | --- |
| 语音合成、识别与语音活动检测 | [RVC-Boss/GPT-SoVITS](https://github.com/RVC-Boss/GPT-SoVITS)、[modelscope/FunASR](https://github.com/modelscope/FunASR)、[SYSTRAN/faster-whisper](https://github.com/SYSTRAN/faster-whisper)、[snakers4/silero-vad](https://github.com/snakers4/silero-vad) |
| 说话人音色质检 | [modelscope/3D-Speaker](https://github.com/modelscope/3D-Speaker)、[iic 的 CAM++ 模型](https://www.modelscope.cn/models/iic/speech_campplus_sv_zh_en_16k-common_advanced/summary)、[k2-fsa/sherpa-onnx 的转换文件](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models) |
| 面部跟踪和角色控制 | [google-ai-edge/mediapipe](https://github.com/google-ai-edge/mediapipe)、[opencv/opencv](https://github.com/opencv/opencv)、[Live2D Cubism SDK](https://www.live2d.com/en/sdk/) |
| 本地训练和字符续写 | [pytorch/pytorch](https://github.com/pytorch/pytorch) |

## 早期界面参考

早期开发树曾引入 [LBEILC/RhineLabUI](https://github.com/LBEILC/RhineLabUI)（MIT），其中提及 [kitlangton/rolling-number](https://github.com/kitlangton/rolling-number)、[mrdoob/three.js](https://github.com/mrdoob/three.js)、MiSans 字体和[《明日方舟》特别映像《莱茵生命：访问》](https://www.bilibili.com/video/BV1rr4y1b7sz/)。这些历史引用用于说明来源。本版未打包该早期界面、音频或字体。原作、字体和音视频的权利归各自权利人。
