"""本机资料与项目偏好分开保存。仅接受小型 JPEG 缩略图，不接收认证凭据。"""
from base64 import b64decode
from pathlib import Path
import json
import re

PROFILE = Path(__file__).resolve().parent / ".runtime" / "profile.json"
BLANK = dict(name="本地用户", handle="", email="", avatar="")
DEFAULTS = dict(density="regular", labels=True, files=True, send="enter", zoom=100, motion=True)


def profile(data):
    if not isinstance(data, dict) or data.keys() != BLANK.keys() or not all(
            isinstance(value, str) for value in data.values()):
        raise ValueError("资料字段无效。")
    values = {k: v.strip() for k, v in data.items()}
    name, handle, email = values["name"], values["handle"], values["email"]
    if not 1 <= len(name) <= 40 or any(ord(c) < 32 for c in name):
        raise ValueError("显示名称需要 1 至 40 个字符。")
    if handle and not re.fullmatch(r"[\w.-]{1,30}", handle):
        raise ValueError("用户名只能使用字母、数字、点、下划线或短横线。")
    if email and (len(email) > 160 or not re.fullmatch(r"[^@\s]+@[^@\s]+", email)):
        raise ValueError("请检查邮箱格式。")
    avatar = values["avatar"]
    if avatar:
        if len(avatar) > 90000 or not avatar.startswith("data:image/jpeg;base64,"):
            raise ValueError("请重新选择头像。")
        raw = b64decode(avatar.split(",", 1)[1], validate=True)
        if not raw.startswith(b"\xff\xd8\xff") or not raw.endswith(b"\xff\xd9"):
            raise ValueError("头像格式无效。")
    return values


def local_profile(save, data=None):
    path = PROFILE
    if path.resolve() != path or path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("本机资料路径不可用。")
    if data is not None:
        values = profile(data)
        path.parent.mkdir(exist_ok=True)
        save(path, json.dumps(values, ensure_ascii=False).encode())
        return values
    if not path.exists():
        return BLANK.copy()
    if path.stat().st_size > 100000:
        raise ValueError("本机资料文件过大。")
    return profile(json.loads(path.read_text("utf8")))


def preferences(data):
    if not isinstance(data, dict) or data.keys() - DEFAULTS.keys():
        raise ValueError("不支持的设置。")
    options = DEFAULTS | data
    if (options["density"] not in ("regular", "compact", "relaxed")
            or options["send"] not in ("enter", "ctrl")
            or any(type(options[k]) is not bool for k in ("labels", "files", "motion"))
            or type(options["zoom"]) is not int or options["zoom"] not in range(80, 141, 10)):
        raise ValueError("请检查布局与快捷键设置。")
    return options
