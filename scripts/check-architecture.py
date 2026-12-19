"""离线静态门禁，不执行待分析的业务代码。"""
import ast
from pathlib import Path

from dependency_graph import cycles, dependencies, imports, module_name

ROOTS = ("src", "vivian_agent", "native_app", "scripts", "tools", "tests_ours", "tests")
LIMITS = {"domain": {"shared", "domain"}, "ports": {"domain", "shared", "ports"},
          "application": {"ports", "domain", "shared", "application"}}


def violations(path: Path):
    source = path.read_text("utf-8-sig")
    if len(source.splitlines()) > 400:
        yield f"{path} exceeds 400"
    tree = ast.parse(source, filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            length = node.end_lineno - node.lineno + 1
            if length > 60:
                yield f"{path}:{node.lineno} oversized {node.name} ({length} > 60)"
    name = module_name(path)
    package = name if path.stem == "__init__" else name.rpartition(".")[0]
    parts = name.split(".")
    if len(parts) < 2 or parts[0] != "vivian_agent" or parts[1] not in LIMITS:
        return
    layer = parts[1]
    for line, target in imports(tree, package, runtime=False):
        ref = target.split(".")
        if ref[0] in {"PySide6", "sqlite3", "native_app"} or (
            len(ref) > 1 and ref[0] == "vivian_agent" and ref[1] not in LIMITS[layer]
        ):
            yield f"{path}:{line} cannot depend on {target}"


def main() -> None:
    paths = sorted(p for root in ROOTS for p in Path(root).rglob("*") if p.suffix in {".py", ".pyw"})
    if not paths or not Path("src/vivian_agent").is_dir():
        raise SystemExit("Run from the VivianAgent root")
    issues = [problem for path in paths for problem in violations(path)]
    modules = {module_name(p): p for p in paths if p.parts[0] not in {"tests", "tests_ours"}}
    graph = dependencies(modules)
    issues.extend("cycle: " + loop for loop in cycles(graph))
    if issues:
        raise SystemExit("\n".join(dict.fromkeys(issues)))
    print(f"Structure OK: {len(paths)} files, {len(graph)} modules, {sum(map(len, graph.values()))} edges")


if __name__ == "__main__":
    main()
