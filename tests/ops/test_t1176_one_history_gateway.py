"""T-1176 static guard: insight_data is the ONE Kite REST history gateway.

Nothing outside ``mia/insight_data`` calls Kite's historical endpoint (``/instruments/historical``), the kiteconnect
``historical_data`` method or the Kite MCP ``get_historical_data`` tool, except the named, reasoned exceptions below.
The live Orchestrator readers (ideas service, NIFTY pipeline) call the Insight history client only from the
``history`` fallback they hand to ``orchestrator.bar_source.read_candles`` (engine 1m bars first).
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIA = ROOT / "mia"
KITE_HISTORY = re.compile(r"/instruments/historical|\.historical_data\(|[\"']get_historical_data[\"']")
SKIP_PARTS = {"tests", "node_modules", "__pycache__", ".docker-context", "insight_data", ".venv", "venv",
              "site-packages"}
# path (relative to mia/) -> why it may name Kite historical. Each one is a follow-up, never a pattern to copy.
ALLOWED = {
    "kite_limiter.py": "maps the endpoint path to its rate family; makes no call",
    "server/src/controllers/broker_controller.py": "one-off Kite permission probe (user-run diagnostic)",
    "server/src/services/candle_sync.py": "Kite MCP day-candle fallback (follow-up: retire onto insight_data)",
    "server/src/services/mcp_sse_client.py": "read-only MCP tool allowlist (a name, not a call)",
    "server/src/services/chart_history_service.py": "comment citing the Kite docs URL; reads via insight_data",
    "server/src/services/data_fetcher.py": "docstring naming the source; reads via insight_data",
}


def _python_sources():
    for path in MIA.rglob("*.py"):
        rel = path.relative_to(MIA)
        if SKIP_PARTS.intersection(rel.parts):
            continue
        yield rel.as_posix(), path


def test_no_kite_historical_call_outside_insight_data():
    offenders = []
    for rel, path in _python_sources():
        if rel in ALLOWED:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            if KITE_HISTORY.search(line):
                offenders.append(f"mia/{rel}:{number}: {line.strip()[:120]}")
    assert offenders == [], "Kite historical outside insight_data (T-1176):\n" + "\n".join(offenders)


def test_allowlist_has_no_stale_entries():
    for rel in ALLOWED:
        path = MIA / rel
        assert path.exists(), rel
        assert KITE_HISTORY.search(path.read_text(encoding="utf-8", errors="replace")), f"{rel}: drop it from ALLOWED"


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
