"""本地服务只记录标识、耗时和错误码，避免写入正文。"""
import json
import logging
import time
from uuid import uuid4


class RequestTrace:
    """请求追踪与业务去重相互独立。"""

    def __init__(self, method: str) -> None:
        """生成与参数无关的请求编号。"""
        self.id = uuid4().hex
        self.started = time.monotonic()
        self.method = method

    def finish(self, status: int, code: str = "") -> None:
        """只输出经过筛选的结构字段。"""
        logging.getLogger("pyside").info(json.dumps({
            "request_id": self.id, "status": status, "method": self.method,
            "error_code": code, "duration_ms": round(1000 * (time.monotonic() - self.started)),
        }))
