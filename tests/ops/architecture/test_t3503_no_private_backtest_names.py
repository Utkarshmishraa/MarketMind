"""T-3503: no core/ideas module reads a PRIVATE name of the backtest package.

The 13 Nov review found the live options lane and My strategies reading ``backtest.alert_filter._Known`` (a research
module's private class), so a research refactor could change a live rule unseen. The evaluator moved to
``shared.contracts.setup_evaluator`` with public names; this guard keeps it that way: a name starting with ``_`` (not a
dunder) may not be imported from ``backtest...`` nor read as an attribute of a backtest module inside a core/ideas
module (tests excluded). No exception list: a needed name is made public in its owner (or moved to shared.contracts);
the research loop's ``param_search._prep`` became ``prepare_search`` with this guard."""
from __future__ import annotations

import ast

from .index import ROOT

SCOPE = ROOT / "core" / "ideas"


def _private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def private_backtest_uses(source: str) -> list[str]:
    """Each private backtest name ``source`` imports or reads, as 'line: text'."""
    tree = ast.parse(source)
    aliases: set[str] = set()       # local names bound to a backtest module (or a name imported from one)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name == "backtest" or a.name.startswith("backtest."):
                    aliases.add(a.asname or a.name.split(".")[0])
                    found += [f"{node.lineno}: import {a.name}" for part in a.name.split(".") if _private(part)]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module \
                and (node.module == "backtest" or node.module.startswith("backtest.")):
            found += [f"{node.lineno}: from {node.module} import {a.name}" for a in node.names
                      if _private(a.name) or any(_private(p) for p in node.module.split("."))]
            aliases.update(a.asname or a.name for a in node.names)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and _private(node.attr):
            base = node.value
            while isinstance(base, ast.Attribute):
                base = base.value
            if isinstance(base, ast.Name) and base.id in aliases:
                found.append(f"{node.lineno}: {ast.unparse(node)}")
    return sorted(found, key=lambda hit: int(hit.split(":", 1)[0]))


def test_no_ideas_module_reads_a_private_backtest_name():
    bad = []
    for path in sorted(SCOPE.rglob("*.py")):
        if "node_modules" in path.parts or "tests" in path.parts:   # a test may pin a private helper of what it tests
            continue
        rel = path.relative_to(ROOT).as_posix()
        bad += [f"{rel}:{hit}" for hit in private_backtest_uses(path.read_text(encoding="utf-8"))]
    assert not bad, ("core/ideas reads private backtest names; make the name public in its owner or move it to "
                     "shared.contracts:\n" + "\n".join(bad))


def test_the_guard_sees_every_form():
    src = ("from backtest import alert_filter as af\nimport backtest.core.data\nfrom backtest.x import _y\n"
           "from backtest import research_rules\n"
           "def f():\n    af._Known(1)\n    backtest.core.data._cache\n    research_rules._tier\n    af.public\n"
           "    other._private\n    af.__name__\n")
    assert [h.split(":", 1)[0] for h in private_backtest_uses(src)] == ["3", "6", "7", "8"]
    assert private_backtest_uses("from shared.contracts import setup_evaluator as af\naf.KnownBars\n") == []
