"""Conservative local screening for the memory path only."""
import re

SECRET = re.compile(r"(?i)-----BEGIN [\w ]*PRIVATE KEY-----|\bsk-[\w-]{12,}|"
                    r"(?:api[_ -]?key|password|access[_ -]?token|authorization|密码|密钥)[\s\x22']*[:=]\s*\S+|"
                    r"\bbearer\s+[a-z\d_.-]+")
PERSONAL = re.compile(r"(?i)[\w.+-]+@[\w.-]+\.\w+|(?<!\d)1[3-9]\d{9}(?!\d)|"
                      r"[A-Z]:[\\/]Users[\\/][^\\/\s]+")
ADDRESS = re.compile(r"(?:收件地址|收货地址|家庭地址|通讯地址|住址|地址[:：])\s*[:：]?[^。；\n]*|"
                     r"[\u3400-\u9fff]{2,}(?:街道|街|路|巷)\d+号[^。；\n]*")
PRIVATE = re.compile(r"仅限本地|不要上传|禁止上传|仅本地可见|高度私密")


def classify(text, minimum=1):
    if type(minimum) is not int or minimum not in range(5):
        raise ValueError("INVALID_PRIVACY")
    if SECRET.search(text):
        return 4
    if PRIVATE.search(text):
        return max(3, minimum)
    if PERSONAL.search(text) or ADDRESS.search(text):
        return max(2, minimum)
    return minimum


def outbound(text, level=1):
    level = classify(text, level)
    if level >= 3:
        return None
    return PERSONAL.sub("[已脱敏]", ADDRESS.sub("[已脱敏]", text))[:160 if level == 2 else 400]
