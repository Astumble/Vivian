# 本机中文检索模型

使用 [BAAI/bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5) 的 [Xenova ONNX 转换版](https://huggingface.co/Xenova/bge-small-zh-v1.5/tree/75c43b069aac4d136ba6bc1122f995fedcfd2781)，固定提交 75c43b069aac4d136ba6bc1122f995fedcfd2781。模型许可和用途请参阅上游模型卡。

| 上游路径 | SHA-256 |
|---|---|
| onnx/model.onnx | 69a0b846f4f116b5e6aabf9546ea6754d02264f3211a13a1bd69b31b8040749a |
| tokenizer.json | 48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26 |

两个文件在本目录平放。首次加载时校验哈希。推理使用 ONNX Runtime CPU，最多 512 个 token，取最后一层的首位置向量并归一化。查询附加中文检索指令，文档片段不加指令。模型参数保持冻结。修改分词、分段、池化或模型时需更新编码版本，避免沿用旧索引。
