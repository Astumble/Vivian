"""配置当前 Windows 用户的流式模型。凭据只允许在交互式终端隐藏输入。"""
import argparse
from getpass import GetPassWarning, getpass
from pathlib import Path
import sys
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from vivian_agent.infrastructure.chat_provider import Profile
from vivian_agent.infrastructure.profiles import configure, profiles, remove
from vivian_agent.infrastructure.windows_secrets import WindowsSecrets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list")
    add = commands.add_parser("set")
    add.add_argument("name")
    add.add_argument("endpoint")
    add.add_argument("model")
    commands.add_parser("remove").add_argument("name")
    args = parser.parse_args()
    if args.action == "list":
        for profile in profiles():
            print(profile.name, profile.model, profile.endpoint)
        return
    if not sys.stdin.isatty():
        parser.error("请在交互式终端运行。")
    if args.action == "remove":
        if input("输入配置名称确认删除本机配置与匹配的应用凭据：") == args.name:
            remove(args.name, WindowsSecrets())
        return
    profile = Profile(args.name, args.endpoint, args.model)
    print("确认目标", profile.endpoint, profile.model)
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        value = getpass("请输入此服务的 API Key（隐藏输入，回车保存）：")
    configure(profile, value, WindowsSecrets())
    print("配置已保存。重新启动工作台后可选择此模型。")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, TypeError, GetPassWarning, EOFError):
        raise SystemExit("配置失败。请检查终端、地址、名称和 Windows 凭据管理器。") from None
