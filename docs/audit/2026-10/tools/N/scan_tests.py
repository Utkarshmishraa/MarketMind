"""Agent N: static scan of the test suite (AST). Usage: python scan_tests.py <root-of-archive> """
import ast, json, sys, re
from pathlib import Path

root = Path(sys.argv[1])
files = [p for p in root.rglob("test_*.py") if "node_modules" not in str(p)]
stats = {"files": len(files), "tests": 0, "no_assert": [], "weak_only": [], "tautology": [], "same_call_both_sides": [],
         "broad_except_pass": [], "mock_heavy": [], "asserts_total": 0, "membership_range_only": []}


def is_weak(node: ast.Assert) -> bool:
    t = node.test
    if isinstance(t, ast.Constant) and t.value is True:
        return True
    if isinstance(t, ast.Compare) and len(t.ops) == 1:
        op, right = t.ops[0], t.comparators[0]
        if isinstance(op, (ast.IsNot,)) and isinstance(right, ast.Constant) and right.value is None:
            return True
        if isinstance(op, (ast.In,)) and isinstance(right, (ast.Tuple, ast.List, ast.Set)):
            return True      # membership in an enumerated set: passes for every enumerated value
        if isinstance(op, (ast.GtE, ast.Gt, ast.LtE, ast.Lt)) and isinstance(right, ast.Constant):
            return True      # bare range / positivity check
    if isinstance(t, ast.Call) and getattr(t.func, "id", "") in ("isinstance", "bool", "len"):
        return True
    if isinstance(t, (ast.Name, ast.Attribute, ast.Subscript)):
        return True          # truthiness only
    return False


def call_names(n):
    return {getattr(c.func, "attr", getattr(c.func, "id", None)) for c in ast.walk(n) if isinstance(c, ast.Call)} - {None}


for p in files:
    try:
        tree = ast.parse(p.read_text(encoding="utf-8", errors="ignore"))
    except SyntaxError:
        continue
    rel = str(p.relative_to(root))
    for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")]:
        stats["tests"] += 1
        asserts = [n for n in ast.walk(fn) if isinstance(n, ast.Assert)]
        raises = [n for n in ast.walk(fn) if isinstance(n, ast.With) and any("raises" in ast.dump(i.context_expr) for i in n.items)]
        calls = [c for c in ast.walk(fn) if isinstance(c, ast.Call)]
        mock_asserts = [c for c in calls if getattr(c.func, "attr", "").startswith(("assert_", "assert", "fail"))]
        stats["asserts_total"] += len(asserts)
        tag = f"{rel}::{fn.name}"
        if not asserts and not raises and not mock_asserts:
            stats["no_assert"].append(tag)
        elif asserts and all(is_weak(a) for a in asserts) and not raises:
            stats["weak_only"].append(tag)
        for a in asserts:
            if isinstance(a.test, ast.Constant) and a.test.value is True:
                stats["tautology"].append(tag)
            if isinstance(a.test, ast.Compare) and len(a.test.ops) == 1 and isinstance(a.test.ops[0], ast.Eq):
                l, r = call_names(a.test.left), call_names(a.test.comparators[0])
                shared = (l & r) - {"len", "round", "set", "list", "sorted", "float", "int", "str", "get", "dict", "tuple", "approx", "sum", "max", "min", "abs", "keys", "values", "items", "isoformat", "json", "strip", "join"}
                if shared and not any(c.startswith("test_") for c in shared):
                    stats["same_call_both_sides"].append(f"{tag}: {sorted(shared)}")
        for h in [n for n in ast.walk(fn) if isinstance(n, ast.ExceptHandler)]:
            if all(isinstance(b, ast.Pass) for b in h.body):
                stats["broad_except_pass"].append(tag)
        if len([c for c in calls if getattr(c.func, "attr", "") in ("setattr", "patch", "Mock", "MagicMock", "AsyncMock")]) >= 4:
            stats["mock_heavy"].append(tag)

out = {k: (v if isinstance(v, (int,)) else {"n": len(v), "sample": v[:25]}) for k, v in stats.items()}
print(json.dumps(out, indent=1))
