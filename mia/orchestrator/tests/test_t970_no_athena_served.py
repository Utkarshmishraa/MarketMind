"""T-970 (owner, 17 Oct 2026: "there is no athena now ... please correct that as well").

"Athena" is a retired product name. It stays in folder names, Python package paths, env var names, internal keys,
log event names, comments and docstrings, but no text a service serves to a screen may carry it: API detail and
reason strings, Operations / batch-health messages, system links, and the settings registry's user-facing fields.

Guard: every non-docstring string constant (f-string parts included) in the served Python services, and every
string value in mia/config/settings_registry.yaml, must not contain the word "Athena".
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from orchestrator import settings_overview as so

MIA = Path(__file__).resolve().parents[2]
WORD = re.compile(r"\bAthena\b")
SERVED = ("athena/app/ai/src", "orchestrator", "trade_tracker", "insight_data", "signal_engine", "batch_scheduler",
          "telegram_bot", "market_observability", "data_quality")


def athena_strings(source: str) -> list[tuple[int, str]]:
    """(line, text) of every string constant that is not a docstring and contains "Athena"."""
    tree = ast.parse(source)
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docstrings.add(id(first.value))
    return [(n.lineno, n.value[:160]) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings and WORD.search(n.value)]


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def test_scanner_ignores_comments_docstrings_and_names_but_catches_served_text():
    src = '''"""Athena module docstring."""
# Athena comment
import athena_core
ATHENA_URL = "ATHENA_API_BASE_URL"
class AthenaAdapter:
    """Athena class docstring."""
def f(code):
    log("athena_unreachable")
    raise RuntimeError(f"Athena positions HTTP {code}")
DETAIL = "Kite margins unavailable: Athena unreachable"
'''
    assert sorted(text for _, text in athena_strings(src)) == ["Athena positions HTTP ",
                                                               "Kite margins unavailable: Athena unreachable"]


@pytest.mark.parametrize("package", SERVED)
def test_no_served_string_says_athena(package):
    root = MIA / package
    assert root.is_dir(), root
    found = [f"{path.relative_to(MIA)}:{line} {text!r}"
             for path in sorted(root.rglob("*.py")) if "tests" not in path.relative_to(root).parts
             for line, text in athena_strings(path.read_text(encoding="utf-8"))]
    assert found == []


def test_settings_registry_user_facing_text_never_says_athena():
    registry = so.load_registry()
    found = [text[:160] for text in _strings(registry) if WORD.search(text)]
    assert found == []
