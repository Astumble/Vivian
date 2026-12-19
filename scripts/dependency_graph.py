"""静态解析项目内导入，包括相对导入、包内成员和函数内延迟导入。"""
import ast
from pathlib import Path
from collections.abc import Iterator


def module_name(path: Path) -> str:
    parts = list(path.with_suffix("").parts)
    if parts[0] == "src":
        parts.pop(0)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def imports(tree: ast.AST, package: str, *, runtime: bool = True) -> Iterator[tuple[int, str]]:
    if isinstance(tree, ast.If) and runtime:
        test = tree.test
        if (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
            isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
        ):
            for branch in tree.orelse:
                yield from imports(branch, package)
            return
    if isinstance(tree, ast.Import):
        for item in tree.names:
            yield tree.lineno, item.name
    elif isinstance(tree, ast.ImportFrom):
        base = tree.module or ""
        if tree.level:
            prefix = package.split(".")[:len(package.split(".")) - tree.level + 1]
            base = ".".join([*prefix, base]).rstrip(".")
        if base:
            yield tree.lineno, base
        for item in tree.names:
            yield tree.lineno, f"{base}.{item.name}"
    else:
        for child in ast.iter_child_nodes(tree):
            yield from imports(child, package, runtime=runtime)


def dependencies(modules: dict[str, Path]) -> dict[str, set[str]]:
    graph: dict[str, set[str]] = {}
    for name, path in modules.items():
        package = name if path.stem == "__init__" else name.rpartition(".")[0]
        tree = ast.parse(path.read_text("utf-8-sig"), filename=str(path))
        edges = set()
        refs = list(imports(tree, package))
        for line, ref in refs:
            # from pkg import child 引用真实子模块时，依赖指向 child。
            children = [other for n, other in refs if n == line and other.startswith(ref + ".")]
            if children and all(child in modules for child in children):
                continue
            if ref in modules and not (ref == package and ref == name):
                edges.add(ref)
        graph[name] = edges
    return graph


def cycles(graph: dict[str, set[str]]) -> Iterator[str]:
    """每个回边都返回一条可跟踪到源码的闭环。"""
    stack: list[str] = []
    visited: set[str] = set()

    def visit(module: str) -> Iterator[str]:
        if module in stack:
            yield " -> ".join([*stack[stack.index(module):], module])
            return
        if module in visited:
            return
        visited.add(module)
        stack.append(module)
        for ref in sorted(graph.get(module, set())):
            yield from visit(ref)
        stack.pop()

    for module in sorted(graph):
        yield from visit(module)
