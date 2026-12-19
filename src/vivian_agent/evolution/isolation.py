"""
实验分支隔离：每个分支一个**独立 venv**（U2 裁决 §4 方案 A）。

所属层：领域层（evolution）。
上游调用者：cli、m4.5 验证脚本、tests_ours。
下游依赖：versioning.materialize（把版本落成树）、uv（系统工具，通过子进程调用）、
          shared.errors。

为什么必须独立 venv（本轮要补的技术债）：
  M4 第一版用 PYTHONPATH 指向独立代码树，**同一个 venv 内** import 会命中 sys.modules
  与 .pyc 缓存 ⇒ 可能出现「显示换了版本、实际还在跑旧代码」。独立 venv 让 Python
  从一开始就只解析到那棵树的 vivian_agent，缓存也不可能串味。

做法（U2 要求）：
  uv venv --system-site-packages <exp>/.venv     # 继承主依赖（raven 等），不联网
  uv pip install --python <venv> --no-deps --no-build-isolation -e <exp>
  # ↑ 只把「本项目的版本树」装进这个 venv；--system-site-packages 让它仍能 import raven。

安全：全部子进程输出重定向到文件（本机沙箱禁止命名管道）。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from vivian_agent.shared.errors import FusionError
from vivian_agent.versioning import materialize, store

# uv 的常见位置（PATH 上没有时兜底）
UV_FALLBACK = Path.home() / ".local" / "bin" / "uv.exe"

# 实验分支里 pyproject.toml 的内容：只声明 vivian_agent 这一个包（版本树的根就是它）。
PYPROJECT_TEMPLATE = """[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "vivian-agent-exp"
version = "0.0.0"
requires-python = ">=3.12"

[tool.hatch.build.targets.wheel]
packages = ["vivian_agent"]
"""


class IsolationError(FusionError):
    """隔离环境建立失败（找不到 uv / venv 创建失败 / 安装失败）。"""


def find_uv() -> Path:
    """
    找到 uv 可执行文件。

    返回：
        uv 的路径。

    异常：
        IsolationError: PATH 与兜底路径都找不到。
    """
    found = shutil.which("uv")
    if found:
        return Path(found)
    if UV_FALLBACK.is_file():
        return UV_FALLBACK
    raise IsolationError("找不到 uv（PATH 与兜底路径都没有）")


def _run_cli(
    argv: list[Path | str], *, cwd: Path, log_path: Path, timeout: int = 300, env_extra: dict[str, str] | None = None
) -> dict[str, Any]:
    """
    跑一个外部命令，输出重定向到文件（不用管道）。

    参数：
        argv: 命令行。
        cwd: 工作目录。
        log_path: 输出文件（stdout 与 stderr 都写进去）。
        timeout: 超时秒数。
        env_extra: 追加的环境变量（例如把 uv 的缓存目录指到工作区内）。

    返回：
        {returncode, log_tail}。

    异常：
        IsolationError: 命令失败（附日志尾部，便于诊断）。
    """
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = dict(__import__("os").environ)
    env.update(env_extra or {})
    with log_path.open("w", encoding="utf-8") as log:
        completed = subprocess.run(
            [str(item) for item in argv],
            cwd=str(cwd),
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
        )
    tail = log_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-8:]
    if completed.returncode != 0:
        raise IsolationError(f"命令失败（exit {completed.returncode}）: {argv[1:]} | {tail}")
    return {"returncode": completed.returncode, "log_tail": tail}


def venv_python(exp_dir: Path) -> Path:
    """实验分支 venv 里的解释器路径。"""
    return exp_dir / ".venv" / "Scripts" / "python.exe"


def venv_site_packages(exp_dir: Path) -> Path:
    """实验分支 venv 的 site-packages 目录（写 .pth 用）。"""
    return exp_dir / ".venv" / "Lib" / "site-packages"


def main_venv_site_packages() -> Path:
    """
    当前主 venv 的 site-packages（即运行本代码的那个 venv）。

    返回：
        路径；可用环境变量 M45_MAIN_SITE 覆盖。

    为什么要它：uv venv --system-site-packages 暴露的是**基础解释器**的 site-packages，
    不是主 venv 的；实验分支要 import raven / hatchling，必须显式可见主 venv 的目录。
    """
    override = __import__("os").environ.get("M45_MAIN_SITE")
    if override:
        return Path(override)
    # sys.executable = <main venv>/Scripts/python.exe ⇒ 上两级就是 venv 根
    return Path(sys.executable).resolve().parent.parent / "Lib" / "site-packages"


def _write_pth(site_packages: Path, name: str, target: Path) -> Path:
    """
    在 venv 的 site-packages 里写一个 .pth（一行一个要加入 sys.path 的目录）。

    参数：
        site_packages: 目标 venv 的 site-packages。
        name: .pth 文件名。
        target: 要加入 sys.path 的目录。

    返回：
        写好的文件路径。
    """
    site_packages.mkdir(parents=True, exist_ok=True)
    path = site_packages / name
    path.write_text(str(target) + "\n", encoding="utf-8")
    return path


def write_pyproject(exp_dir: Path) -> Path:
    """
    在实验分支根写 pyproject.toml（**隔离脚手架，不属于版本内容**）。

    参数：
        exp_dir: 实验分支根（里面应有 vivian_agent/ 包）。

    返回：
        写好的路径。
    """
    target = exp_dir / "pyproject.toml"
    target.write_text(PYPROJECT_TEMPLATE, encoding="utf-8")
    return target


def create_experiment_branch(
    layout: store.StoreLayout,
    version_id: str,
    exp_dir: Path,
    *,
    force: bool = True,
) -> dict[str, Any]:
    """
    为一个版本建立「独立 venv + 独立代码树」的实验分支。

    参数：
        layout: 版本库（M3 StoreLayout）。
        version_id: 要落地的版本。
        exp_dir: 实验分支根目录（如 .m4/exp-01）。
        force: 允许覆盖旧的实验产物（materialize 的 force 语义）。

    返回：
        {ok, versionId, exp_dir, venv_python, install_mode, uv_cache, ...}。
        install_mode = uv-pip-editable（正常）或 pth-fallback（离线兜底）。

    异常：
        IsolationError: venv 或安装失败。
    """
    exp_dir.mkdir(parents=True, exist_ok=True)
    materialized = materialize.materialize_version(layout, version_id, exp_dir / "vivian_agent", force=force)
    project_file = write_pyproject(exp_dir)
    uv = find_uv()
    log = exp_dir / "isolation.log"
    # uv 默认缓存放在用户目录（C:\Users\...\AppData\Local\uv\cache），本机沙箱禁止子进程写那里
    # ⇒ 把缓存目录指到工作区内（实测：不指就报 'Could not acquire lock ... os error 5'）。
    cache_dir = layout.root.parent / ".m4" / "uv-cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    uv_env = {"UV_CACHE_DIR": str(cache_dir), "UV_NO_PROGRESS": "1"}
    # ① 建 venv：--system-site-packages 暴露基础解释器的 site-packages（不联网）
    _run_cli([uv, "venv", "--system-site-packages", str(exp_dir / ".venv")], cwd=exp_dir, log_path=log, env_extra=uv_env)
    # ② 让本 venv 看得见**主 venv** 的 site-packages（raven / hatchling 都在那里）。
    #    注意：--system-site-packages 只暴露 base 解释器的目录，不包含主 venv 的，所以要显式加。
    main_site = main_venv_site_packages()
    _write_pth(venv_site_packages(exp_dir), "zz-main-venv-site.pth", main_site)
    # raven 在主 venv 里是 editable 安装（它的 .pth 不会被二次处理）⇒ 直接把 raven 源码根加进来。
    _write_pth(venv_site_packages(exp_dir), "zz-raven-src.pth", layout.root.parent / "raven")
    # ③ 只装本项目（版本树）：--no-deps 不解析依赖；--no-build-isolation 用主 venv 的 hatchling
    install_mode, install = _install_project(uv, exp_dir, log, uv_env)
    return {
        "ok": True,
        "versionId": version_id,
        "exp_dir": str(exp_dir),
        "venv_python": str(venv_python(exp_dir)),
        "pyproject": str(project_file),
        "vivian_agent_tree": materialized["target"],
        "uv": str(uv),
        "uv_cache": str(cache_dir),
        "main_site_pth": str(main_site),
        "install_mode": install_mode,
        "install_log_tail": install["log_tail"],
    }


def host_command(exp_dir: Path, port: int) -> list[str]:
    """
    实验分支宿主的启动命令（**不含任何 PYTHONPATH**，代码只来自该 venv 的安装）。

    参数：
        exp_dir: 实验分支根。
        port: 控制口端口。

    返回：
        argv 列表（供 subprocess / 文档引用）。
    """
    return [str(venv_python(exp_dir)), "-m", "vivian_agent.runtime_host", "--port", str(port)]


def import_probe(exp_dir: Path, *, cwd: Path | None = None) -> dict[str, Any]:
    """
    用该分支的 venv 解释器探测 import 解析结果（隔离证据）。

    参数：
        exp_dir: 实验分支根。
        cwd: 子进程工作目录（默认 exp_dir.parent，**刻意不是 exp_dir**，避免 cwd 混入 sys.path）。

    返回：
        {ok, python, vivian_agent_file, marker, evolution_importable, raw}。

    为什么 cwd 不用 exp_dir：
        要证明「venv 装的是这棵树」，就不能靠 cwd 恰好也在 sys.path 里。
    """
    probe = (
        "import json\n"
        "import vivian_agent\n"
        "result = {'vivian_agent_file': getattr(vivian_agent, '__file__', None)}\n"
        "try:\n"
        "    from vivian_agent._isolation_marker import MARKER\n"
        "    result['marker'] = MARKER\n"
        "except Exception:\n"
        "    result['marker'] = None\n"
        "try:\n"
        "    import vivian_agent.evolution  # noqa: F401\n"
        "    result['evolution_importable'] = True\n"
        "except Exception:\n"
        "    result['evolution_importable'] = False\n"
        "print(json.dumps(result))\n"
    )
    workdir = cwd or exp_dir.parent
    log = exp_dir / "import-probe.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8") as handle:
        completed = subprocess.run(
            [str(venv_python(exp_dir)), "-c", probe],
            cwd=str(workdir),
            stdout=handle,
            stderr=subprocess.STDOUT,
            timeout=120,
            check=False,
            env={"PYTHONUTF8": "1", "SYSTEMROOT": "C:\\Windows", "PATH": "C:\\Windows\\System32"},
        )
    raw = log.read_text(encoding="utf-8", errors="replace").strip()
    payload: dict[str, Any] = {"ok": False, "python": str(venv_python(exp_dir)), "raw": raw}
    for line in reversed(raw.splitlines()):
        try:
            parsed = __import__("json").loads(line)
        except ValueError:
            continue
        if isinstance(parsed, dict) and "vivian_agent_file" in parsed:
            payload.update(parsed)
            payload["ok"] = completed.returncode == 0
            break
    return payload


def _install_project(uv, exp_dir, log, uv_env):
    install = None
    try:
        install = _run_cli(
            [uv, "pip", "install", "--python", str(venv_python(exp_dir)),
             "--no-deps", "--no-build-isolation", "-e", str(exp_dir)],
            cwd=exp_dir, log_path=log, env_extra=uv_env,
        )
        install_mode = "uv-pip-editable"
    except IsolationError as error:
        # 兜底（不联网、不依赖构建后端）：直接把版本树写进 venv 的 .pth。
        _write_pth(venv_site_packages(exp_dir), "zz-fusion-tree.pth", exp_dir)
        install_mode = "pth-fallback"
        install = {"returncode": 0, "log_tail": [f"editable install failed, fell back to .pth: {error}"]}
    return install_mode, install
