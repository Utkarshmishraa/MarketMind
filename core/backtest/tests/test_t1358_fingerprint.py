"""T-1358 (found 22 Oct: 119 of 222 entry checks had no backtest figure after daytime deploys of live plumbing): the
gate config version fingerprints exactly the code the backtest build and the certification load, plus the
configuration they read; live routing and plumbing changes keep the version, a rule change (an exit rule) changes it.

Code/configuration reproducibility only; no market data, no Kite, no orders.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from backtest.core import gate_store

MIA = Path(gate_store.__file__).resolve().parents[2]
CONFIG_NAME = re.compile(r"\b([a-z_]+\.(?:yaml|json))\b")


def _module_file(module: str) -> Path | None:
    path = MIA / Path(*module.split("."))
    if path.with_suffix(".py").is_file():
        return path.with_suffix(".py")
    if (path / "__init__.py").is_file():
        return path / "__init__.py"
    return None


def _cut(rel: str) -> bool:
    return any(rel == c or (c.endswith("/") and rel.startswith(c)) for c in gate_store.NOT_RESULT_INPUTS)


def _docstring_only(tree: ast.Module) -> bool:
    body = [n for n in tree.body if not (isinstance(n, ast.ImportFrom) and n.module == "__future__")]
    return all(isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) for n in body)


def import_closure(roots: tuple[str, ...] = gate_store.CLOSURE_ROOTS, stop: tuple[str, ...] = ()) -> list[str]:
    """Every repository module the ``roots`` (default CLOSURE_ROOTS) import (module and function level, transitively),
    without the NOT_RESULT_INPUTS and without package __init__ files that hold only a docstring. T-3481: a module in
    ``stop`` (a family part's root) is not entered unless it is one of the ``roots``."""
    found: set[str] = set()
    todo = list(roots)
    visited: set[str] = set()
    while todo:
        module = todo.pop()
        path = _module_file(module)
        if path is None or (module in stop and module not in roots):
            continue
        rel = path.relative_to(MIA).as_posix()
        if rel in visited or _cut(rel):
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
            todo += [n for n in names if _module_file(n) is not None]
    return sorted(found)


def test_fingerprint_is_exactly_the_code_the_backtest_and_certification_load():
    code = sorted(f for f in gate_store.IMPLEMENTATION_FILES if f.endswith(".py"))
    assert code == import_closure()


def test_every_configuration_file_the_backtest_code_names_is_fingerprinted():
    hashed = set(gate_store.IMPLEMENTATION_FILES) | {f"config/{n}" for n in gate_store.VERSIONED_CONFIG}
    named = set()
    for rel in import_closure():
        for name in CONFIG_NAME.findall((MIA / rel).read_text(encoding="utf-8")):
            if (MIA / "config" / name).is_file():
                named.add(f"config/{name}")
    assert named and named <= hashed, sorted(named - hashed)
    for name in ("config/selection.yaml", "config/market_rates.yaml", "config/broker_rules.yaml"):
        assert name in hashed   # regime labels, market rates and the MIS square-off time change trades


def _copy(root: Path) -> Path:
    for name in gate_store.IMPLEMENTATION_FILES:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((MIA / name).read_bytes())
    return root


def test_live_routing_edits_keep_the_version(tmp_path):
    source = _copy(tmp_path / "source")
    before = gate_store.gate_config_version(source_root=source)
    for name in ("ideas/ideas/service.py", "ideas/ideas/policy.py", "ideas/ideas/backtest_gate.py",
                 "ideas/candles.py", "collector/collector.py"):
        assert name not in gate_store.IMPLEMENTATION_FILES, name   # routing / plumbing: never an input
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# SYNTHETIC routing-only revision\n", encoding="utf-8")
    assert gate_store.gate_config_version(source_root=source) == before


def test_threshold_rule_and_exit_rule_edits_change_the_version(tmp_path):
    source = _copy(tmp_path / "source")
    before = gate_store.gate_config_version(source_root=source)
    for name in ("ideas/ideas/lifecycle.py", "backtest/core/gate_rules.py", "config/selection.yaml"):
        target = source / name
        original = target.read_bytes()
        # T-2641: a comment no longer counts; a new value does
        target.write_bytes(original + (b"\nsynthetic_rule_revision: 1\n" if name.endswith(".yaml")
                                       else b"\nSYNTHETIC_RULE_REVISION = 1\n"))
        assert gate_store.gate_config_version(source_root=source) != before, name
        target.write_bytes(original)
    assert gate_store.gate_config_version(source_root=source) == before
