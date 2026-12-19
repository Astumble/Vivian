"""工程脚本从契约生成客户端，CI 比较预期内容，不覆盖用户修改。"""
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
spec = json.loads((root / "contracts/api/v1/openapi.json").read_text("utf8"))
out = root / "src/vivian_agent/ui/app/api-v1.js"
patterns = []
lines = ['// Generated from contracts/api/v1/openapi.json', 'import {get, post, patch, del} from "./api.js";']
lines.append('function queryString(params) { const s = new URLSearchParams(params).toString(); return s ? "?" + s : ""; }')
for path, actions in spec["paths"].items():
    for method, operation in actions.items():
        if operation.get("x-workbench"):
            patterns.append(f"{method.upper()} /api{path}")
        url = spec["servers"][0]["url"] + path.replace("{id}", "${encodeURIComponent(id)}")
        name = operation["operationId"]
        args = ["id"] if "{id}" in path else []
        if "requestBody" in operation:
            args.append("body")
        query = [p["name"] for p in operation.get("parameters", []) if p["in"] == "query"]
        if query and name != "events":
            args.append("query = {}")
            url += "${queryString(query)}"
        if name == "events":
            lines.append("export const eventURL = since => `" + url + "?since=${encodeURIComponent(since)}`;")
        else:
            extra = ", body" if "body" in args else ""
            lines.append(f"export const {name} = ({', '.join(args)}) => {'del' if method == 'delete' else method}(`{url}`{extra});")

# 单独生成路径表，避免 api.js 与具名客户端互相导入。
paths = lines[0] + "\nconst prefix = " + json.dumps(spec["servers"][0]["url"]) + ";\n"
paths += "const rules = " + json.dumps(patterns, indent=2) + """.map(rule => rule.split("/"));

export function resourceURL(method, path) {
  if (!path.startsWith("/api/") || path.startsWith(prefix + "/")) return null;
  const parts = (method.toUpperCase() + " " + path.split("?", 1)[0]).split("/");
  const matched = rules.some(rule => rule.length === parts.length &&
    rule.every((part, i) => part === "{id}" ? parts[i].length > 0 : part === parts[i]));
  return matched ? prefix + path.slice(4) : null;
}
"""
outputs = {out: "\n".join(lines) + "\n", out.with_name("resource-paths.js"): paths}
for target, content in outputs.items():
    if "--check" in sys.argv:
        if not target.is_file() or target.read_text("utf8") != content:
            raise SystemExit(f"Regenerate {target.name}")
    else:
        target.write_text(content, "utf8")
