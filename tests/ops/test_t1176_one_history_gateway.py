"""T-1176 static guard: market_data is the ONE Kite REST history gateway.

Nothing outside ``core/market_data`` calls Kite's historical endpoint (``/instruments/historical``), the kiteconnect
``historical_data`` method or the Kite MCP ``get_historical_data`` tool, except the named, reasoned exceptions.
Thin wrapper since T-1235 (22 Oct): the exceptions are the `candles` domain (fact kite_history) of
docs/architecture/owners.yaml and the facts come from the one code index (tests/ops/architecture/index.py).
Owner 24 Oct 2026 (one candle owner): ``ideas.bar_source.insight_history`` is the ONE caller of the Insight
history client ``fetch_zerodha_candles``; the live readers (ideas service, NIFTY pipeline) hand it to
``bar_source.read_candles`` (engine 1m bars first only with the ORCHESTRATOR_UNDERLYING_BARS switch on).
"""
from __future__ import annotations

import ast
from pathlib import Path

from architecture.index import ROOT, index
from architecture.rules import result_for

CORE = ROOT / "core"


def test_no_kite_historical_call_outside_insight_data():
    result = result_for(index(), "kite_history")
    offenders = [f"{f.path}:{f.line}: {f.detail[:120]}" for f in result.violations]
    assert offenders == [], "Kite historical outside market_data (T-1176):\n" + "\n".join(offenders)


def test_allowlist_has_no_stale_entries():
    result = result_for(index(), "kite_history")
    assert not result.stale, result.stale
    assert len([f for f in result.facts if not f.path.startswith("core/market_data/")]) >= 1


INSIGHT_CLIENT = ("core/ideas/bar_source.py", "insight_history")   # the ONE caller (T-1176, owner 24 Oct)


def _fetch_uses(path: Path) -> list[tuple[str, int, str | None]]:
    """(kind, line, outermost enclosing function) of every call to / import of ``fetch_zerodha_candles`` in a file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []

    def visit(node, enclosing: str | None):
        for child in ast.iter_child_nodes(node):
            is_def = isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            name = child.name if is_def and enclosing is None else enclosing
            if isinstance(child, ast.Call):
                func = child.func
                called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
                if called == "fetch_zerodha_candles":
                    found.append(("call", child.lineno, enclosing))
            if isinstance(child, ast.ImportFrom) and any(a.name == "fetch_zerodha_candles" for a in child.names):
                found.append(("import", child.lineno, enclosing))
            visit(child, name)

    visit(tree, None)
    return found


def _production_files():
    for path in sorted(CORE.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if "/tests/" in rel or rel.startswith("core/web/") or "/node_modules/" in rel:
            continue
        yield rel, path


def test_no_insight_history_caller_outside_the_one_insight_client():
    """Acceptance (T-1176): no fetch_zerodha_candles caller outside the Insight client, bar_source.insight_history.
    The definition lives in ideas/candles.py; every Orchestrator reader builds its history read through it."""
    offenders = [f"{rel}:{line} {kind} (in {where})" for rel, path in _production_files()
                 for kind, line, where in _fetch_uses(path) if (rel, where) != INSIGHT_CLIENT]
    assert offenders == [], "fetch_zerodha_candles outside the Insight client (T-1176):\n" + "\n".join(offenders)
    rel, where = INSIGHT_CLIENT
    assert [u for u in _fetch_uses(ROOT / rel) if u[0] == "call" and u[2] == where], "the Insight client is gone"


def test_live_orchestrator_readers_go_through_the_one_bar_path():
    for rel in ("ideas/ideas/bar_reads.py", "ideas/nifty_context_source.py"):   # T-2144: was pipeline.py; 8 Nov: the bar reads left service.py
        text = (CORE / rel).read_text(encoding="utf-8")
        assert "bar_source.read_candles(" in text and "bar_source.insight_history(" in text, rel


def test_a_new_direct_caller_is_caught(tmp_path):
    probe = tmp_path / "probe.py"
    probe.write_text("from ideas.candles import fetch_zerodha_candles\n"
                     "async def history(c):\n    return await fetch_zerodha_candles(c, 1, '5m', None, None)\n",
                     encoding="utf-8")
    assert [(kind, where) for kind, _, where in _fetch_uses(probe)] == [("import", None), ("call", "history")]
