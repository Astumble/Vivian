# 角色音色质检模型

这个目录中的 `3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx` 供本机角色语音质检使用。原始模型为 [iic 的 CAM++ 中英文模型](https://www.modelscope.cn/models/iic/speech_campplus_sv_zh_en_16k-common_advanced/summary)，项目参考 [3D-Speaker](https://github.com/modelscope/3D-Speaker)，ONNX 文件来自 [sherpa-onnx 的发布页](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models)。

本次下载的[具体文件](https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx)共 28,281,165 字节。下载后已对照 GitHub 发布记录检查 SHA-256。载入时也会检查文件内容。

```text
53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b
```

- 运行时使用项目 `desktop.lock` 的 ONNX Runtime 与 CPU。模型文件的内嵌元数据记录了中英文、16 kHz、输入维度 80 和输出维度 192。
- 代码位于 [timbre.py](../../app/native_app/gsv_training/timbre.py)。只在内存中比较当前候选和该音色档案已授权的参考片段，报告保存分数，不保存特征向量。分数只作语音质检。
- 运行时没有下载步骤。缺文件、依赖或校验失败会进入复核。复建环境时可从上述发布页取得同名文件，核对摘要后放到本目录。
- 本机验收使用独立合成样本，未发布模型。另行分发前请核对原模型和发行方条款。
