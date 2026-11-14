"""The one repository import-closure walker (T-3367, 14 Nov 2026; moved here from test_t1358_fingerprint).

``import_closure(roots)`` lists every repository module the ``roots`` import, at module and function level, transitively,
as paths relative to ``core/``. The gate fingerprint test (T-1358 / T-3481) checks gate_store's file list against it, and
the research library keys each rule's cached development figure on its detector's closure (research_rules._dev_key).
Code reading only; no market data, no Kite, no orders.
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]   # core/


def module_file(module: str, root: Path = ROOT) -> Path | None:
    path = root / Path(*module.split("."))
    if path.with_suffix(".py").is_file():
        return path.with_suffix(".py")
    if (path / "__init__.py").is_file():
        return path / "__init__.py"
    return None


def _cut(rel: str, cut: tuple[str, ...]) -> bool:
    return any(rel == c or (c.endswith("/") and rel.startswith(c)) for c in cut)


def _docstring_only(tree: ast.Module) -> bool:
    body = [n for n in tree.body if not (isinstance(n, ast.ImportFrom) and n.module == "__future__")]
    return all(isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) for n in body)


def import_closure(roots: tuple[str, ...], stop: tuple[str, ...] = (), cut: tuple[str, ...] = (),
                   root: Path = ROOT) -> list[str]:
    """Every repository module the ``roots`` import (module and function level, transitively), without the files in
    ``cut`` (a path, or a folder ending in /) and without package __init__ files that hold only a docstring. T-3481: a
    module in ``stop`` is not entered unless it is one of the ``roots``."""
    found: set[str] = set()
    todo = list(roots)
    visited: set[str] = set()
    while todo:
        module = todo.pop()
        path = module_file(module, root)
        if path is None or (module in stop and module not in roots):
            continue
        rel = path.relative_to(root).as_posix()
        if rel in visited or _cut(rel, cut):
            continue
        visited.add(rel)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if not (path.name == "__init__.py" and _docstring_only(tree)):
            found.add(rel)
        parts = module.split(".")
        todo += [".".join(parts[:i]) for i in range(1, len(parts))]   # parent packages run first
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level:   # T-3021: collector's modules import each other this way
                package = module.split(".") if path.name == "__init__.py" else module.split(".")[:-1]
                base = ".".join(package[:len(package) - node.level + 1] + ([node.module] if node.module else []))
                names = [base] + [f"{base}.{a.name}" for a in node.names]
            todo += [n for n in names if module_file(n, root) is not None]
    return sorted(found)
