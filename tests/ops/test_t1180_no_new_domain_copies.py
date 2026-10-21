"""T-1180 (architecture spec 2.2/2.3, docs/architecture/target-2026-10/README.md "Gap audit and plan", 21 Oct): indicator
maths, the F&O risk gate / position sizing and market-calendar / session-schedule parsing each belong to one owner module,
but today they exist in many copies. This is a ratchet like tests/ops/palette_ratchet.json: every module that defines
such a function today is listed below with the ticket that removes (or keeps) it. A NEW module that defines one fails;
a listed module that no longer defines one fails too, so the list only shrinks (delete the entry when its copy goes).

Detection: Python by AST (every def, nested ones included), the browser code by a regex over function declarations
and arrow-function constants. Names are normalised to snake_case before matching (sessionVwap -> session_vwap)."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PY_ROOTS = ("mia", "aiad/src", "scripts")
JS_ROOTS = ("mia/web/app", "mia/web/components", "mia/web/lib",
            "mia/orchestrator/dashboard")
SKIP_DIRS = {"node_modules", ".venv", "venv", "__pycache__", ".next", "tests", "test", "e2e", "build", "dist",
             "local-data", "out", "coverage", "__screenshots__"}

FAMILIES = {
    # EMA / ATR / RSI / VWAP / Wilder smoothing (and the RMA alias), bare or with a series/bands/ref/kernel suffix.
    "indicator": re.compile(r"^(session_|wilder_|cont_)?(ema|atr|rsi|vwap|wilder|rma)"
                            r"(_(series|bands|ref|core|nb|wilder|line|value|win))*$"),
    # F&O risk gate and position sizing.
    "risk": re.compile(r"(^|_)(position_size|position_sizing|size_position|risk_gate|fno_risk|lots_fit|position_quantity"
                       r"|stop_targets)(_|$)"),
    # Market calendar (trading day / holidays) and session-schedule (market open / trading window) parsing.
    "calendar": re.compile(r"^(is_|load_|previous_|prev_|next_|nearest_|in_)?(trading_days?|trading_sessions|holidays?"
                           r"|market_calendar|session_schedule|session_config|trading_window|market_session"
                           r"|session_window|india_market_open|market_open)(_between|_to|_for)?$|^load_calendar$"),
}

T958 = "T-958 one indicator implementation per service boundary"
T958_OWNER = "T-958 owner module (stays)"
# T-958 (21 Oct): the copies in orchestrator/indicators.py, orchestrator/api.py, option_charts.py and the server's chart,
# holdings and research services are gone; what remains next to the owner is held to it by the two kinds below.
T958_ACCEL = "T-958 accelerator over the owner (numba + streaming, bit-for-bit / 1e-9 parity-tested; stays)"
T958_ADAPTER = "T-958 adapter over the owner (signature differs, no maths of its own; stays)"
ORCH_RISK = "Orchestrator risk owner (stays; T-1177 retired the server copies, 21 Oct)"
T904 = "T-904 one source of truth: calendar/session parsing moves to mia/market_schedule.py"
CAL_OWNER = "calendar/session owner (stays)"

KNOWN: dict[str, dict[str, str]] = {
    "indicator": {
        "mia/market_contracts/indicators.py": T958_OWNER,                    # the one Python implementation
        "mia/signal_engine/indicators.py": T958_ACCEL,                       # numba kernels + streaming form
        "mia/server/src/services/wilder_indicators.py": T958_ADAPTER,  # numpy/pandas in and out
        "mia/orchestrator/ideas/series.py": T958_ADAPTER,                    # Bar lists in
        "mia/insight_data/signals.py": T958,
        "mia/signal_engine/variants.py": T958,
        "mia/replay_lab/tools/inspect_history.py": T958,
        "mia/replay_lab/tools/user_conditions_study.py": T958,
        "mia/web/components/chart/indicators.js": T958 + " (browser copy, T-958 extended)",
        "mia/orchestrator/dashboard/dashboard.js": T958 + " (Desk browser copy)",
    },
    "risk": {
        "mia/orchestrator/option_guide.py": ORCH_RISK,                         # lots-fit
    },
    "calendar": {
        "mia/market_schedule.py": CAL_OWNER,
        "mia/server/src/services/market_state_service.py": T904,
        "mia/batch_scheduler/jobs.py": T904,
        "mia/insight_data/chain.py": T904,
        "mia/orchestrator/alert_budget.py": T904,
        "mia/orchestrator/desk_day.py": T904,
        "mia/orchestrator/ideas/backtest_gate.py": T904,
        "mia/orchestrator/ideas/ban_gate.py": T904,
        "mia/orchestrator/ideas/event_check.py": T904,
        "mia/orchestrator/ideas/monitor.py": T904,
        "mia/orchestrator/ideas/risk_gate.py": T904,
        "mia/orchestrator/option_guide.py": T904,
        "mia/orchestrator/session.py": T904,
        "mia/orchestrator/settings_overview.py": T904,
        "mia/replay_lab/backtest/engine.py": T904,
        "mia/replay_lab/tools/kite_archive.py": T904,
        "mia/signal_engine/bars.py": T904,
        "mia/signal_engine/collector.py": T904,
        "mia/signal_engine/service.py": T904,
        "mia/signal_engine/validation.py": T904,
        "mia/trade_tracker/personal_trades.py": T904,
        "scripts/mm_policy.py": T904,
        "mia/web/components/market-insight/model.js": T904,
        "mia/web/components/portfolio/PortfolioPage.jsx": T904,
        "mia/web/components/session/model.js": T904,
        "mia/web/components/session/server-config.js": T904,
        "mia/web/lib/trading-window.js": T904 + " (browser owner of the session window)",
        "mia/orchestrator/dashboard/alerts-fx.js": T904,
        "mia/orchestrator/dashboard/desk-model.js": T904,
    },
}

JS_FUNC = re.compile(r"(?:function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(|(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
                     r"(?:async\s*)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>))")


def snake(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name).lower().lstrip("_")


def _files(root: Path, base: str, suffixes: set[str]):
    top = root / base
    if not top.is_dir():
        return
    for path in sorted(top.rglob("*")):
        rel = path.relative_to(root)
        if (path.suffix in suffixes and path.is_file() and not SKIP_DIRS & set(rel.parts)
                and not path.name.startswith("test_") and not re.search(r"\.(test|spec)\.", path.name)):
            yield path


def scan(root: Path = ROOT) -> dict[str, dict[str, set[str]]]:
    """family -> module path -> the matching function names it defines."""
    found: dict[str, dict[str, set[str]]] = {family: {} for family in FAMILIES}

    def hit(rel: str, name: str) -> None:
        for family, pattern in FAMILIES.items():
            if pattern.search(snake(name)):
                found[family].setdefault(rel, set()).add(name)

    for base in PY_ROOTS:
        for path in _files(root, base, {".py"}):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    hit(path.relative_to(root).as_posix(), node.name)
    for base in JS_ROOTS:
        for path in _files(root, base, {".js", ".jsx", ".ts", ".tsx", ".mjs"}):
            for match in JS_FUNC.finditer(path.read_text(encoding="utf-8")):
                hit(path.relative_to(root).as_posix(), match.group(1) or match.group(2))
    return found


@pytest.fixture(scope="module")
def found():
    return scan()


@pytest.mark.parametrize("family", sorted(FAMILIES))
def test_no_new_module_defines_a_copy(found, family):
    new = {path: sorted(names) for path, names in found[family].items() if path not in KNOWN[family]}
    assert not new, (f"new {family} implementation(s) outside the known list; call the owner module instead "
                     f"(T-1180, see tests/ops/test_t1180_no_new_domain_copies.py): {new}")


@pytest.mark.parametrize("family", sorted(FAMILIES))
def test_known_list_only_shrinks(found, family):
    gone = sorted(set(KNOWN[family]) - set(found[family]))
    assert not gone, f"these {family} copies are gone; delete their KNOWN entries so they cannot come back: {gone}"


def test_every_known_entry_names_its_ticket():
    for family, entries in KNOWN.items():
        for path, reason in entries.items():
            assert re.search(r"T-\d+|owner", reason), (family, path)


def test_t958_adapters_hold_no_maths_of_their_own():
    """An adapter next to the owner (T958_ADAPTER) must import market_contracts.indicators, and its indicator-named
    functions only convert inputs and outputs: no for/while loop (a loop is a recurrence, i.e. a new copy)."""
    for path, reason in KNOWN["indicator"].items():
        if reason != T958_ADAPTER:
            continue
        tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
        imports = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        assert "market_contracts" in imports or "market_contracts.indicators" in imports, path
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and FAMILIES["indicator"].search(snake(node.name)):
                loops = [n for n in ast.walk(node) if isinstance(n, (ast.For, ast.While, ast.AsyncFor))]
                assert not loops, f"{path}:{node.name} computes indicator maths itself; call market_contracts.indicators"
