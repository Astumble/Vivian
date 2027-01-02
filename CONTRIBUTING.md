# 参与 VivianAgent 开发

请先阅读[许可](LICENSE)与[第三方来源](THIRD_PARTY_NOTICES.md)。仅限非商业用途。二次开发须保留作者 Astumble、VivianAgent 项目名、[原仓库地址](https://github.com/Astumble/Vivian)和许可，并说明主要改动。引入第三方代码时同步注明源仓库、版本、用途、许可和必要的版权声明。

1. 使用新的独立开发目录，按[主程序说明](windows/Vivian_0.8.3_20270101_win/README.md)准备环境。请只提交与本次更改有关的产品文件。
2. 在仓库根目录用 PowerShell 7 运行 `.\scripts\bootstrap.ps1` 准备离线检查环境。运行 `.\scripts\ci.ps1` 核对交付范围、Python 和 JavaScript 语法、检索与项目隔离。需 Python 3.14.7、uv 和 Node.js 24 或更高版本。
3. 只在隔离目录使用虚构数据验证功能。提交前运行 `.\.venv\Scripts\python.exe -B scripts/privacy.py --staged`，提交后去掉 `--staged` 检查可达历史。不要加入个人信息、密钥、真实工作区、运行日志、原始测试材料或未获授权的素材。
4. 在变更说明中列出用途、验证步骤和限制。发布流程见[版本管理和上传规范](GitHub版本管理和上传规范.md)。
