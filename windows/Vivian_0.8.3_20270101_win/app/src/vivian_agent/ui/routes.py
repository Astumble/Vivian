"""
HTTP 路由表：把 /api/* 映射到 LocalService（M6 面板）与 WorkbenchService（M7 工作台）。

所属层：应用层（ui）。
上游调用者：vivian_agent/ui/shell.py 的 _Handler。
下游依赖：service.LocalService + workbench.api.WorkbenchService。

为什么从 shell.py 拆出来：
  shell.py 只该管"窗口 + 进程生命周期 + HTTP 服务器"；路由表单独成文件后
  每加一个端点不用碰生命周期代码，也让单文件行数守住 CODE-STANDARD R1（<=400 行）。
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote
from vivian_agent.ui.route_dispatch import (
    _query, _NOTE_RE, _EDGE_RE, _ZONE_RE, get_resource, post_resource,
)

from vivian_agent.service import LocalService
from vivian_agent.ui.radar_static import radar_asset

# 允许被浏览器直接取到的静态文件（白名单；防止任意文件读取，M6 不变式 6）。
STATIC_FILES = {"index.html": "text/html", "app.css": "text/css", "workspace.css": "text/css",
                "studio-layout.css": "text/css", "desktop.css": "text/css"}
_APP_JS_RE = re.compile(r"^/app/([a-z0-9-]+\.js)$")


def static_asset(path: str) -> tuple[str, str] | None:
    """
    路径 -> (ui 目录下的相对文件名, content-type)；不是白名单内的静态文件返回 None。

    前端使用本机 ES modules、样式表和固定的应用图标路径。
    """
    clean = path.split("?")[0]
    if clean in ("/", "/index.html"):
        return "index.html", STATIC_FILES["index.html"]
    if clean in ("/app.css", "/workspace.css", "/studio-layout.css", "/desktop.css"):
        return clean[1:], STATIC_FILES[clean[1:]]
    if clean == "/vivian.jpg":
        return "vivian.jpg", "image/jpeg"
    if clean == "/vivian.png":
        return "vivian.png", "image/png"
    if clean in ("/favicon.ico", "/vivian-agent.ico"):
        return "vivian-agent.ico", "image/x-icon"
    match = _APP_JS_RE.match(clean)
    if match:
        return f"app/{match.group(1)}", "text/javascript"
    return radar_asset(clean)




def _workbench(service: LocalService) -> Any:
    """取工作台门面（service 构造时就建好了）。"""
    return service.workbench


def handle_get(service: LocalService, path: str) -> dict[str, Any]:
    """路由所有 GET /api/*；未知路径返回 ok:false（HTTP 层会转 404）。"""
    clean = unquote(path.split("?")[0])
    if clean == "/api/health":
        return service.health()
    if clean == "/api/activity":
        after = int(_query(path).get("after", "-1"))
        return service.workbench.flows.activity.changes(after)
    if clean == "/api/usage":
        return service.usage()
    if clean == "/api/providers":
        # 模型目录：只给 provider/model 列表与"有没有凭据"，绝不回传 apiKey。
        return service.providers()
    if clean == "/api/versions":
        return service.versions()
    if clean == "/api/skills":
        return service.skills()
    if clean == "/api/evolution/candidates":
        return service.evolution_candidates()
    if clean == "/api/plan":
        return service.plan()
    return get_resource(_workbench(service), clean, path)


def handle_post(service: LocalService, path: str, payload: dict[str, Any]) -> dict[str, Any]:
    """路由所有 POST /api/*（写操作全部要带明确参数；权限由服务端再校验）。"""
    clean = unquote(path.split("?")[0])
    workbench = _workbench(service)
    if clean == "/api/chat":
        return service.chat(str(payload.get("text") or ""), confirm=bool(payload.get("confirm")))
    if clean == "/api/versions/activate":
        return service.activate_version(str(payload.get("version_id") or ""), approve=bool(payload.get("approve")))
    if clean == "/api/skills/approve":
        return service.approve_skill(str(payload.get("name") or ""), approve=bool(payload.get("approve")))
    if clean == "/api/skills/reject":
        return service.approve_skill(str(payload.get("name") or ""), approve=False)
    if clean == "/api/evolution/discover":
        return service.discover()
    if clean == "/api/evolution/promote":
        return service.promote(str(payload.get("version_id") or ""), approve=bool(payload.get("approve")))
    return post_resource(workbench, clean, payload)


def handle_patch(service: LocalService, path: str, payload: dict[str, Any]) -> dict[str, Any]:
    """路由 PATCH：笔记内容/布局、箭头模式、方框档位。"""
    clean = unquote(path.split("?")[0])
    workbench = _workbench(service)
    match = _NOTE_RE.match(clean)
    if match:
        return workbench.patch_note(match.group(1), payload)
    match = _EDGE_RE.match(clean)
    if match:
        return workbench.update_edge(match.group(1), payload)
    match = _ZONE_RE.match(clean)
    if match:
        return workbench.update_zone(match.group(1), payload)
    return {"ok": False, "error": f"not found: {clean}"}


def handle_delete(service: LocalService, path: str) -> dict[str, Any]:
    """路由 DELETE：删笔记（真实目录）/ 删箭头。"""
    clean = unquote(path.split("?")[0])
    workbench = _workbench(service)
    match = _NOTE_RE.match(clean)
    if match:
        return workbench.delete_note(match.group(1))
    match = _EDGE_RE.match(clean)
    if match:
        return workbench.delete_edge(match.group(1))
    return {"ok": False, "error": f"not found: {clean}"}
