"""以 pyproject 作为产品版本来源，冻结包携带相同的版本数据。"""
import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
__version__ = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]["version"]
PRODUCT = "M" + ".".join(__version__.split(".")[:2])


def api_major() -> int:
    """发布记录使用 OpenAPI 声明的主版本，核对路由前缀。"""
    spec = json.loads((ROOT / "contracts/api/v1/openapi.json").read_text("utf8"))
    major = int(spec["info"]["version"].split(".")[0])
    if spec["servers"][0]["url"] != f"/api/v{major}":
        raise ValueError("API version and route prefix disagree")
    return major
