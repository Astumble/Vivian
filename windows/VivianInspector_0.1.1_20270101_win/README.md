# VivianInspector 0.1.1 · Windows 源码

先按 [Vivian 0.8.3 构建说明](../Vivian_0.8.3_20270101_win/README.md) 准备 Python 和应用依赖。保留两个目录的名称和相邻位置。在本目录执行以下命令。

```powershell
uv venv --python 3.14.7 .venv
uv pip install --python .venv/Scripts/python.exe PySide6==6.12.0
.\build.ps1
.\Vivian测试台.exe
```

首次使用时导入一个版本目录作为基准，修改后再次导入即可比较。快照和本机路径保存在本地 `data/adjacent.sqlite`，请勿公开该文件。ZIP 适用于静态比较。实时模型测试需要可用的本机版本目录、对应权重和运行环境。

从实时模型页运行测试，再打开 M01 查看同一任务的计算过程。语音模型依赖本地 GPT-SoVITS 环境和合成样例。微型训练实验还需配套的 `Simulation_Training_LLM_of_CPU` Python 环境。没有随源码提供历史快照、个人输入、模型权重或运行截图。

## 工作台现场

打开“训练与向量”下的“Vivian 向量”，选择配套工作台和“实时会话”。本版接收上限为 2,048 个会话，最多展示 1,024 个轮次。右侧分母为总轮数。连线表示前后轮或召回关系。监测器只保留当次现场数据，关闭或切换来源后清除。文件对比只保留相邻版本所需的本地资料。大图刷新时可能明显掉帧。
