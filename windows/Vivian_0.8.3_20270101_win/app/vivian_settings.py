"""Windows per-user encrypted settings. Optional, explicit verification uses only the DeepSeek model list."""
import ctypes as c
import json
import os
import re
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

FILE = Path(__file__).resolve().parents[1] / ".venv" / "vivian.dpapi"


class Blob(c.Structure):
    _fields_ = [("size", c.c_uint32), ("data", c.c_void_p)]


def _transform(data, protect):
    library = c.WinDLL("crypt32", use_last_error=True, winmode=0x800)
    fn = library.CryptProtectData if protect else library.CryptUnprotectData
    raw = c.create_string_buffer(data)
    src = Blob(len(data), c.cast(raw, c.c_void_p))
    out = Blob()
    if not fn(c.byref(src), None, None, None, None, 1, c.byref(out)):
        raise c.WinError(c.get_last_error())
    try:
        return c.string_at(out.data, out.size)
    finally:
        c.memset(out.data, 0, out.size)
        c.windll.kernel32.LocalFree(c.c_void_p(out.data))


BASE_URL = "https://api.deepseek.com/anthropic"
MODEL = "deepseek-flash"


def load(path=FILE):
    if not path.exists():
        return {}
    return json.loads(_transform(path.read_bytes(), False))


def normalize_key(value):
    """Remove common copy/paste wrappers, never guess missing or damaged content."""
    trim = " \t\r\n\u00a0\u200b\ufeff\u2028\u2029\u3000\u2060"
    value = value.strip(trim)
    value = re.sub(r"(?i)^(?:export[ \t]+)?DEEPSEEK_API_KEY[ \t]*=[ \t]*", "", value)
    value = re.sub(r"(?i)^(?:authorization:[ \t]*)?bearer[ \t]+", "", value).strip(trim)
    if len(value) >= 2 and value[0] in ("'", '"', "\x60") and value[-1] == value[0]:
        value = value[1:-1].strip(trim)
    return value


def key_issue(value):
    """Only catch likely paste mistakes. Authentication belongs to DeepSeek."""
    if not isinstance(value, str) or not value:
        return "请先粘贴密钥。"
    if any(part in value for part in ("*", "...", "…", "•", "●")):
        return "检测到掩码，请复制完整的原始密钥。"
    if "://" in value:
        return "这是网址。请粘贴完整密钥。"
    if not value.isprintable() or any(c.isspace() for c in value):
        return "密钥中含空白或控制字符，请复制单行密钥。"
    if not value.isascii():
        return "密钥中含非英文字符，请检查全角符号或隐藏字符。"
    if len(value) < 16:
        return "输入过短，可能只复制了部分密钥。"
    if len(value) > 4096:
        return "输入内容过长，请只复制密钥。"
    return ""


def key_valid(value):
    return not key_issue(value)


def save(config, path=FILE):
    if set(config) - {"chat"}:
        raise ValueError("DeepSeek chat only")
    if "chat" in config and not key_valid(config["chat"]):
        raise ValueError("INVALID_DEEPSEEK_KEY_FORMAT")
    ciphertext = _transform(json.dumps(config).encode(), True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as fh:
        fh.write(ciphertext)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(fh.name, path)


def console_secret(prompt):
    """Read a whole Windows console line. Never fall back to echoed input."""
    import msvcrt
    if not sys.stdin.isatty():
        raise RuntimeError("A private console is required")
    kernel = c.WinDLL("kernel32", use_last_error=True, winmode=0x800)
    handle = c.c_void_p(msvcrt.get_osfhandle(sys.stdin.fileno()))
    mode = c.c_uint32()
    if not kernel.GetConsoleMode(handle, c.byref(mode)):
        raise c.WinError(c.get_last_error())
    # ENABLE_LINE_INPUT, ENABLE_PROCESSED_INPUT, no ENABLE_ECHO_INPUT.
    if not kernel.SetConsoleMode(handle, (mode.value | 3) & ~4):
        raise c.WinError(c.get_last_error())
    buf = c.create_unicode_buffer(4096)
    count = c.c_uint32()
    try:
        print(prompt, end="", flush=True)
        if not kernel.ReadConsoleW(handle, buf, len(buf), c.byref(count), None):
            raise c.WinError(c.get_last_error())
        if not count.value:
            raise EOFError
        # .value would silently truncate at the first embedded NUL.
        line = buf[:count.value]
        if not line.endswith(("\r", "\n")):
            raise ValueError("Incomplete console line")
        return line.rstrip("\r\n")
    finally:
        c.memset(buf, 0, c.sizeof(buf))
        kernel.SetConsoleMode(handle, mode.value)
        print()


def check_access(key, *, transport=None):
    return verify_access(key, transport=transport)[1]


def verify_access(key, *, transport=None):
    """Only contact the official model-list endpoint. Do not log response bodies."""
    import httpx
    if not key_valid(key):
        return False, "格式异常，未发送请求。"
    try:
        with httpx.Client(timeout=10, trust_env=False, follow_redirects=False, transport=transport) as client:
            response = client.get("https://api.deepseek.com/models", headers={"Authorization": "Bearer " + key})
        if response.status_code == 200:
            data = response.json()
            if isinstance(data, dict) and isinstance(data.get("data"), list):
                if any(isinstance(row, dict) and row.get("id") == MODEL for row in data["data"]):
                    return True, "验证通过，DeepSeek 已列出 " + MODEL + "。未发起对话。"
                return False, "认证成功，但模型列表中没有 " + MODEL + "。请核对账户的模型权限。"
            return False, "模型列表格式异常，无法确认。"
        issue = {401: "认证失败，请重新配置有效的密钥", 402: "余额不足", 403: "访问受限",
                 429: "请求过于频繁，请稍后重试", 500: "服务暂时不可用", 503: "服务暂时不可用"}
        return False, f"DeepSeek HTTP {response.status_code} · {issue.get(response.status_code, '未通过验证')}。"
    except (httpx.HTTPError, ValueError, OSError):
        return False, "无法读取 DeepSeek 模型列表，请检查网络连接或稍后重试。"


def configure(path, read):
    config = load(path)
    print("Vivian 0.8.3  |  DeepSeek Harness")
    print("请从 DeepSeek 开放平台复制完整 API Key。不要粘贴掩码、网址或密码。")
    print("输入不回显。可用 Ctrl+V 或右键粘贴，按回车保存。")
    print("直接回车保留原设置，单独输入 - 清除。BGE 在本机运行，无需第二把密钥。")
    if "chat" in config and not key_valid(config["chat"]):
        print("原密钥格式异常，无法用于启动对话。")
    while True:
        chat = normalize_key(read("DeepSeek API Key > "))
        if not chat:
            break
        if chat == "-":
            save({}, path)
            print("已清除本机对话密钥。")
            return
        if not key_valid(chat):
            print(key_issue(chat), "请重新粘贴，原设置未改动。")
            continue
        save({"chat": chat}, path)
        print("已保存到 .venv，由当前 Windows 账户加密。")
        config = load(path)
        break
    if not key_valid(config.get("chat")):
        print("尚无可用的对话密钥。")
        return
    print("本机格式检查通过。可选验证只向 api.deepseek.com 发送密钥查询模型列表，不发送聊天内容。")
    if read("输入 Y 并回车进行验证，直接回车跳过 > ").strip().upper() == "Y":
        print(check_access(config["chat"]))
    else:
        print("未联网验证。")
    print("密钥在下次发送时生效，不会自动重发。")


def main():
    configure(FILE, console_secret)


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print("已取消后续设置。")
    except Exception:
        print("配置失败。请核对当前 Windows 账户和虚拟环境目录。")
        sys.exit(1)
