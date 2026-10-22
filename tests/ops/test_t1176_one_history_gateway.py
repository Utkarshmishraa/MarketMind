"""T-1176 static guard: insight_data is the ONE Kite REST history gateway.

Nothing outside ``mia/insight_data`` calls Kite's historical endpoint (``/instruments/historical``), the kiteconnect
``historical_data`` method or the Kite MCP ``get_historical_data`` tool, except the named, reasoned exceptions.
Thin wrapper since T-1235 (22 Oct): the exceptions are the `candles` domain (fact kite_history) of
docs/architecture/owners.yaml and the facts come from the one code index (tests/ops/architecture/index.py).
The live Orchestrator readers (ideas service, NIFTY pipeline) call the Insight history client only from the
``history`` fallback they hand to ``orchestrator.bar_source.read_candles`` (engine 1m bars first).
"""
from __future__ import annotations

import ast
from pathlib import Path

from architecture.index import ROOT, index
from architecture.rules import result_for

MIA = ROOT / "mia"


def test_no_kite_historical_call_outside_insight_data():
    result = result_for(index(), "kite_history")
    offenders = [f"{f.path}:{f.line}: {f.detail[:120]}" for f in result.violations]
    assert offenders == [], "Kite historical outside insight_data (T-1176):\n" + "\n".join(offenders)


def test_allowlist_has_no_stale_entries():
    result = result_for(index(), "kite_history")
    assert not result.stale, result.stale
    assert len([f for f in result.facts if not f.path.startswith("mia/insight_data/")]) >= 1


def _calls_outside_history(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    bad = []

    def visit(node, enclosing: str | None):
        for child in ast.iter_child_nodes(node):
            name = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else enclosing
            if isinstance(child, ast.Call):
                func = child.func
                called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
                if called == "fetch_zerodha_candles" and enclosing != "history":
                    bad.append(f"{path.name}:{child.lineno} (in {enclosing})")
            visit(child, name)

    visit(tree, None)
    return bad


def test_live_orchestrator_readers_reach_insight_history_only_through_the_bar_source_fallback():
    for rel in ("orchestrator/ideas/service.py", "orchestrator/pipeline.py"):
        path = MIA / rel
        assert "bar_source.read_candles(" in path.read_text(encoding="utf-8"), rel
        assert _calls_outside_history(path) == [], rel
