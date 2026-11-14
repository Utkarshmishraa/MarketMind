"""T-3377 (board review 12 Nov 2026, architecture F2): the live alert path imports no research code.

The review found the live options lane (``option_lane/qualify.py``) reading NIFTY's regime from
``backtest.core.regime_report`` and four more live-pass modules under ``core/ideas/ideas/`` importing ``backtest``, while
the import exception list grew (78 -> 90 since 1 Nov). The lane's regime window now lives with its owner
(``ideas.ideas.regime_window``) and the replay imports it from there. This guard:

1. the options alert lane (``core/ideas/ideas/option_lane/``) imports ``backtest`` nowhere, at module or function level,
   with no exception list;
2. every other ``core/ideas/ideas/`` module that imports ``backtest`` (any level) is one of the ``STILL_IMPORTING``
   modules below, a list that only shrinks: a new one fails, and a listed module that stopped importing ``backtest``
   fails until it is deleted from the list. Each listed module is a ticketed move: its verdict read goes to a
   jobs-written, labelled result or to shared.contracts (T-3004 / T-3377).
Tests are not judged (a test may drive the replay next to the live code)."""
from __future__ import annotations

import ast

from .index import ROOT

PASS_PATH = ROOT / "core" / "ideas" / "ideas"
LANE = PASS_PATH / "option_lane"
# T-3377 follow-ups (shrink only). T-3591: backtest_gate left the list (the live verdict is read from the jobs-written
# verdict file, shared.contracts.backtest_verdict); my_strategies: the research tier grader (T-3233); picks,
# stock_profile, router/card_annotation: display reads of the backtest lookup (T-3004). T-3004: router/links left the
# list (the adoption's gate version is the jobs-written verdict manifest's); picks and router/card_annotation left it
# (the jobs-written lookup view, shared.contracts.backtest_lookup).
STILL_IMPORTING = frozenset({
    "core/ideas/ideas/my_strategies.py",
    "core/ideas/ideas/stock_profile.py",
})


def backtest_imports(source: str) -> list[str]:
    """Each import of the backtest package in ``source`` (any nesting level), as 'line: module'."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [f"{node.lineno}: {a.name}" for a in node.names
                      if a.name == "backtest" or a.name.startswith("backtest.")]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module \
                and (node.module == "backtest" or node.module.startswith("backtest.")):
            found.append(f"{node.lineno}: {node.module}")
    return found


def _importers(folder) -> dict[str, list[str]]:
    out = {}
    for path in sorted(folder.rglob("*.py")):
        if "tests" in path.parts:
            continue
        hits = backtest_imports(path.read_text(encoding="utf-8"))
        if hits:
            out[path.relative_to(ROOT).as_posix()] = hits
    return out


def test_options_lane_imports_no_backtest():
    bad = _importers(LANE)
    assert not bad, ("the options alert lane imports research code; read it through its owner in ideas or "
                     "shared.contracts:\n" + "\n".join(f"{p}: {h}" for p, hits in bad.items() for h in hits))


def test_live_pass_backtest_importers_only_shrink():
    found = _importers(PASS_PATH)
    new = sorted(set(found) - STILL_IMPORTING)
    gone = sorted(STILL_IMPORTING - set(found))
    assert not new, ("new live-pass module(s) import backtest; move the read to its owner (a jobs-written result or "
                     "shared.contracts):\n" + "\n".join(f"{p}: {', '.join(found[p])}" for p in new))
    assert not gone, "these modules no longer import backtest; delete them from STILL_IMPORTING: " + ", ".join(gone)


def test_the_guard_sees_every_form():
    src = ("import backtest\nimport backtest.core.data as d\nfrom backtest.core import gate_store\n"
           "def f():\n    from backtest.core.regime_report import regime_at\n"
           "from ideas.ideas import regime_window\nimport backtesting\nfrom . import backtest\n")
    assert [h.split(":")[0] for h in backtest_imports(src)] == ["1", "2", "3", "5"]
