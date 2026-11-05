"""T-1530 (simplify review 23 Oct, sections 16 and 20): one definition per concept in the Python services.

A concept below has ONE home; every other module imports it. A NEW copy anywhere in the scanned tree fails; a listed
copy that is gone fails too, so a listed exception can only shrink (each one names why it is still there).
The scanned tree is the one code index of tests/ops/architecture (core/ Python, no tests), so this guard never reads a
smaller tree than the architecture guards."""
from __future__ import annotations

import ast
import functools

import pytest

from architecture.index import ROOT, index

# A literal set / tuple / list (inside frozenset(...) too) whose string members are exactly a concept's is a copy of it.
CONCEPTS = {
    "staged families": {
        "members": frozenset({"STAGED_BREAKOUT", "STAGED_BREAKDOWN"}),
        "home": "core/ideas/ideas/lifecycle.py",
        "known": {},
    },
    # shared by ideas, the Tracker and research tools, so it lives in a shared module (owners.yaml `shared`)
    "stop-hit kinds": {
        "members": frozenset({"STOP_HIT", "TRAILING_STOP_HIT"}),
        "home": "core/shared/contracts/event_kinds.py",
        "known": {},
    },
    # T-1653: the kinds that end an idea; was six copies (ideas store / review / messages / simulate, replay_ideas,
    # exit_experiments) with the same members
    "terminal event kinds": {
        "members": frozenset({"TARGET_HIT", "STOP_HIT", "TRAILING_STOP_HIT", "TIME_EXIT", "EXPIRY_EXIT"}),
        "home": "core/shared/contracts/event_kinds.py",
        "known": {},
    },
}


@functools.lru_cache(maxsize=1)
def _trees() -> dict[str, ast.AST]:
    out = {}
    for rel in index().py:
        if rel.startswith("core/"):
            try:
                out[rel] = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
            except SyntaxError:
                continue
    return out


def _literal_members(node: ast.AST) -> frozenset[str] | None:
    if isinstance(node, (ast.Set, ast.Tuple, ast.List)) and node.elts \
            and all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts):
        return frozenset(e.value for e in node.elts)
    return None


def _copies(members: frozenset[str]) -> dict[str, list[int]]:
    found: dict[str, list[int]] = {}
    for rel, tree in _trees().items():
        for node in ast.walk(tree):
            if _literal_members(node) == members:
                found.setdefault(rel, []).append(node.lineno)
    return found


@pytest.mark.parametrize("concept", sorted(CONCEPTS))
def test_one_definition_per_concept(concept):
    spec = CONCEPTS[concept]
    found = _copies(spec["members"])
    assert spec["home"] in found, f"{concept}: the home {spec['home']} no longer defines it"
    new = {rel: lines for rel, lines in found.items() if rel != spec["home"] and rel not in spec["known"]}
    assert not new, f"{concept}: a second copy; import it from {spec['home']} instead: {new}"
    assert len(found[spec["home"]]) == 1, f"{concept}: defined twice in {spec['home']}"


@pytest.mark.parametrize("concept", sorted(CONCEPTS))
def test_known_copies_only_shrink(concept):
    spec = CONCEPTS[concept]
    gone = sorted(set(spec["known"]) - set(_copies(spec["members"])))
    assert not gone, f"{concept}: these copies are gone; delete them from CONCEPTS so they cannot come back: {gone}"


# ── T-1653: one rule for "this event ends the idea" (shared.contracts.event_kinds.closes_idea) ────────────────────
CLOSES_HOME = "core/shared/contracts/event_kinds.py"


def _spelled_closing_rule(tree: ast.AST) -> list[int]:
    """`<kind> in <set> or (<kind>.startswith("TARGET_") and ... "final" ...)` written out: the closing rule again."""
    out = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or)):
            continue
        for part in node.values:
            inner = list(ast.walk(part))
            starts = any(isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "startswith" and n.args
                         and isinstance(n.args[0], ast.Constant) and n.args[0].value == "TARGET_" for n in inner)
            final = any(isinstance(n, ast.Constant) and n.value == "final" for n in inner)
            if starts and final:
                out.append(node.lineno)
                break
    return out


def test_one_closing_event_rule():
    found = {rel: lines for rel, tree in _trees().items() if (lines := _spelled_closing_rule(tree))}
    others = {rel: lines for rel, lines in found.items() if rel != CLOSES_HOME}
    assert not others, f"the closing-event rule spelled again; call shared.contracts.event_kinds.closes_idea: {others}"


def test_ai_intake_closing_kinds_match_the_terminal_set():
    """ai/ cannot import core (a separate project), so its intake keeps a literal copy; it may never drift."""
    terminal = CONCEPTS["terminal event kinds"]["members"]   # the home defines exactly these (test_one_definition_...)
    tree = ast.parse((ROOT / "ai/src/aiad/knowledge/intake.py").read_text(encoding="utf-8"))
    closing = [n.value for n in ast.walk(tree) if isinstance(n, ast.Assign)
               and any(isinstance(t, ast.Name) and t.id == "CLOSING" for t in n.targets)]
    assert len(closing) == 1, "ai intake CLOSING moved; point this guard at its new home"
    assert _literal_members(closing[0]) == terminal


# ── T-2167: one real clock (shared.session.SYSTEM_CLOCK); ideas.clock is the engine's seam over it ────────────────
REAL_CLOCK_HOME = "core/shared/session.py"
_WALL_READS = {("now", "datetime"), ("monotonic", "time"), ("monotonic", "_time")}


def _real_clock_classes(tree: ast.AST) -> list[str]:
    """Classes with a now() / monotonic() method that reads the wall clock (datetime.now / time.monotonic)."""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and any(
                isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and f.name in ("now", "monotonic")
                and any(isinstance(n, ast.Attribute) and (n.attr, getattr(n.value, "id", "")) in _WALL_READS
                        for n in ast.walk(f)) for f in node.body):
            out.append(node.name)
    return out


def test_one_real_clock():
    found = {rel: names for rel, tree in _trees().items() if (names := _real_clock_classes(tree))}
    assert found.get(REAL_CLOCK_HOME) == ["SystemClock"], f"the real clock left {REAL_CLOCK_HOME}: {found}"
    others = {rel: names for rel, names in found.items() if rel != REAL_CLOCK_HOME}
    assert not others, f"a second real clock; use shared.session.SYSTEM_CLOCK (ideas.clock in the engine): {others}"


# ── percentile: one nearest-rank helper (shared.observability.percentile.nearest_rank) ───────────────────────────────
PERCENTILE_HOME = "core/shared/observability/percentile.py"
# Functions named like a percentile that are NOT the nearest-rank latency percentile. Each gives a different answer for
# the same values, so merging one would change a number on screen (T-1530: reported, not chosen).
PERCENTILE_OTHERS = {
    ("core/ideas/ideas/service.py", "percentile"): "T-1530: nearest rank on a rounded (n-1) index, rounded to "
                                                         "0.1 s (alert latency view); differs from nearest_rank",
    ("core/trades/analytics.py", "_percentile"): "T-1530: linear interpolation, q in 0..100 (trade analytics IQR "
                                                        "and over-trading cut); differs from nearest_rank",
    ("core/ideas/ideas/scan.py", "percentile"): "T-1530: a percentile RANK of one value (relative strength), "
                                                      "another concept",
}


def _ceil_of_len(tree: ast.AST) -> list[int]:
    """math.ceil(len(x) * p): the nearest-rank index."""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", None)) == "ceil" \
                and any(isinstance(n, ast.Call) and getattr(n.func, "id", None) == "len" for a in node.args
                        for n in ast.walk(a)):
            out.append(node.lineno)
    return out


def test_one_nearest_rank_percentile():
    found = {rel: lines for rel, tree in _trees().items() if (lines := _ceil_of_len(tree))}
    assert PERCENTILE_HOME in found, "shared.observability.percentile no longer computes the nearest rank"
    others = {rel: lines for rel, lines in found.items() if rel != PERCENTILE_HOME}
    assert not others, f"a second nearest-rank percentile; call shared.observability.percentile.nearest_rank: {others}"


def test_percentile_named_functions_are_the_known_others():
    named = {(rel, name) for rel, f in index().py.items() if rel.startswith("core/") and rel != PERCENTILE_HOME
             for _, name in f.defs if name.lstrip("_") == "percentile"}
    assert named == set(PERCENTILE_OTHERS), (
        f"new: {sorted(named - set(PERCENTILE_OTHERS))} (call shared.observability.percentile.nearest_rank); "
        f"gone: {sorted(set(PERCENTILE_OTHERS) - named)} (delete their PERCENTILE_OTHERS entry)")


# ── IST in the ideas engine: one 'HH:MM' formatter (ideas.clock.ist_hhmm) and no new IST constant ──────────
DECISIONS = "core/ideas/"
IST_HOME = "core/ideas/clock.py"
# x.astimezone(IST).strftime("%H:%M") written out by hand (none left; a listed one may only be removed).
HHMM_KNOWN: dict[str, str] = {}
# T-2159 (Structure B D2): no ideas module builds its own IST zone any more. clock.IST is shared.session.IST (the
# session owner, which sits below orchestrator); ideas import ideas.clock.IST. This set stays empty.
IST_CONSTANT_KNOWN: set[str] = set()


def _ist_name(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id.lstrip("_") == "IST" or \
        isinstance(node, ast.Attribute) and node.attr.lstrip("_") == "IST"


def _hand_hhmm(tree: ast.AST) -> list[int]:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "strftime" \
                and node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == "%H:%M":
            inner = node.func.value
            if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute) \
                    and inner.func.attr == "astimezone" and inner.args and _ist_name(inner.args[0]):
                out.append(node.lineno)
    return out


def _defines_ist(tree: ast.Module) -> bool:
    """A module-level ``IST = <a timezone>`` / ``_IST = ...`` that builds its own zone (an import does not count)."""
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id.lstrip("_") == "IST"
                                                for t in node.targets) and isinstance(node.value, ast.Call):
            return True
    return False


def test_one_ist_hhmm_formatter():
    found = {rel: lines for rel, tree in _trees().items() if rel.startswith(DECISIONS) and (lines := _hand_hhmm(tree))}
    assert IST_HOME in found, "ideas.clock.ist_hhmm no longer formats HH:MM"
    new = {rel: lines for rel, lines in found.items() if rel != IST_HOME and rel not in HHMM_KNOWN}
    assert not new, f"HH:MM IST written by hand; call ideas.clock.ist_hhmm: {new}"
    gone = sorted(set(HHMM_KNOWN) - set(found))
    assert not gone, f"these now use clock.ist_hhmm; delete them from HHMM_KNOWN: {gone}"


def test_no_new_ist_constant_in_decisions():
    found = {rel for rel, tree in _trees().items() if rel.startswith(DECISIONS) and _defines_ist(tree)}
    clock = _trees()[IST_HOME]
    assert any(isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "IST" for t in n.targets)
               and ast.unparse(n.value) == "shared.session.IST" for n in clock.body), \
        "ideas.clock.IST is no longer shared.session.IST (the one IST zone)"
    new = sorted(found - IST_CONSTANT_KNOWN)
    assert not new, f"a new IST constant in ideas; import ideas.clock.IST instead: {new}"
    gone = sorted(IST_CONSTANT_KNOWN - found)
    assert not gone, f"these import the one IST now; delete them from IST_CONSTANT_KNOWN: {gone}"


# T-1852: the Test-a-day sandbox (backtest/sandbox) has no IST constant of its own either; it imports ideas.clock.IST.
SANDBOX = "core/backtest/sandbox/"


def test_no_ist_constant_in_the_test_day_sandbox():
    found = sorted(rel for rel, tree in _trees().items() if rel.startswith(SANDBOX) and _defines_ist(tree))
    assert not found, f"an IST constant in the Test-a-day sandbox; import ideas.clock.IST instead: {found}"


# ── T-1859 (T-1447 audit items 1 and 2): stop growth of IST zones and raw sqlite3.connect in all of core/ ─────────────
# Shrink-only: a module NOT listed, or a listed one with MORE calls, fails; a listed one with fewer calls (or none)
# fails too until its count is lowered / its entry deleted. Code is not moved here; each move gets its own output check.
def _call_name(func: ast.AST) -> str:
    return getattr(func, "id", None) or getattr(func, "attr", "")


def _is_ist_zone(node: ast.AST) -> bool:
    """timezone(timedelta(hours=5, minutes=30)) (or 330 minutes / 19800 seconds) or ZoneInfo("Asia/Kolkata")."""
    if not isinstance(node, ast.Call) or not node.args:
        return False
    first = node.args[0]
    if _call_name(node.func) == "ZoneInfo":
        return isinstance(first, ast.Constant) and first.value == "Asia/Kolkata"
    if _call_name(node.func) != "timezone" or not (isinstance(first, ast.Call) and _call_name(first.func) == "timedelta"):
        return False
    kw = {k.arg: getattr(k.value, "value", None) for k in first.keywords}
    return (kw.get("hours"), kw.get("minutes")) == (5, 30) or kw.get("minutes") == 330 or kw.get("seconds") == 19800


def _is_raw_sqlite_connect(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "connect" \
        and isinstance(node.func.value, ast.Name) and node.func.value.id == "sqlite3"


_SERVICE = "a service outside ideas: may not import ideas.clock (service boundary); move to one shared IST"
_TOOL = "backtest research tool: import ideas.clock.IST (moved with its own output check)"
# Outside core/ideas/ (that tree keeps IST_CONSTANT_KNOWN above). rel -> (IST zones built, why still there)
IST_ZONE_KNOWN: dict[str, tuple[int, str]] = {
    "core/shared/session.py": (1, "the session owner; it sits below orchestrator, so it cannot import clock"),
    "core/jobs/jobs.py": (1, _SERVICE), "core/jobs/loop.py": (1, _SERVICE),
    "core/data_backup/storage_survey.py": (1, _SERVICE),
    "core/market_data/history_days.py": (1, _SERVICE), "core/market_data/kite.py": (1, _SERVICE),
    "core/market_data/options.py": (1, _SERVICE),
    "core/shared/contracts/notify_format.py": (1, "shared contract module: below orchestrator, cannot import clock"),
    "core/shared/contracts/session_date.py": (1, "shared contract module: below orchestrator, cannot import clock"),
    "core/market_events/store.py": (1, _SERVICE), "core/quote_tape.py": (1, _SERVICE), "core/stream_quote.py": (1, _SERVICE),
    "core/backtest/alert_check.py": (1, _TOOL), "core/backtest/tools/fetch_history.py": (1, _TOOL),
    "core/backtest/tools/fetch_universe.py": (1, _TOOL), "core/backtest/tools/kite_archive.py": (2, _TOOL),
    "core/backtest/tools/session_review.py": (1, _TOOL),
    "core/broker/src/controllers/session_controller.py": (1, _SERVICE),
    "core/broker/src/controllers/system_controller.py": (1, _SERVICE),
    "core/broker/src/services/broker_positions.py": (1, _SERVICE),
    "core/broker/src/services/chart_history_service.py": (1, _SERVICE),
    "core/broker/src/services/kite_auth_service.py": (1, _SERVICE),
    "core/broker/src/services/margins_service.py": (1, _SERVICE),
    "core/broker/src/services/market_data/dashboard_market.py": (1, _SERVICE),
    "core/broker/src/services/market_state_service.py": (1, _SERVICE),
    "core/broker/src/services/trade_journal.py": (6, _SERVICE + " (six in-function zones: one module constant first)"),
    "core/broker/src/services/wilder_indicators.py": (1, _SERVICE),
    "core/collector/bars.py": (1, _SERVICE), "core/collector/rules.py": (1, _SERVICE),
    "core/collector/service.py": (1, _SERVICE),
}

_RO = "read-only (mode=ro / backup source) opener: one shared read-only opener is the follow-up"
_RW = "writer opened raw: move to connect_db() / Repository.connect() (WAL + busy_timeout)"
# rel -> (raw sqlite3.connect calls, why still there). New code uses connect_db() / Repository.connect().
SQLITE_CONNECT_KNOWN: dict[str, tuple[int, str]] = {
    "core/shared/observability/sqlite_pool.py": (1, "the home: connect_db() itself"),
    "core/jobs/store_move.py": (3, _RO), "core/data_backup/snapshot.py": (3, _RO),
    "core/data_backup/storage_survey.py": (2, _RO), "core/market_data/instrument_master.py": (1, _RW),
    "core/market_data/history_days.py": (1, _RO + " (read_day_pieces, T-2204: moved from settle_reconcile)"),
    "core/ideas/ideas/store.py": (1, _RW), "core/ideas/inbox.py": (1, _RW),
    "core/ideas/storage.py": (2, _RW),   # T-2982: option_guide.py reads the IV history from market-data
    "core/backtest/alert_check.py": (3, _RO), "core/backtest/core/data.py": (1, _RO),
    "core/backtest/core/gate_store.py": (2, _RO), "core/backtest/sandbox/day_runs.py": (1, _RO),
    "core/backtest/sandbox/day_snapshot.py": (3, _RO), "core/backtest/sandbox/report.py": (1, _RO),
    "core/backtest/sandbox/run_day.py": (2, _RO), "core/backtest/selection/news_features.py": (2, _RO),
    "core/backtest/studies/live_ideas.py": (1, _RO), "core/backtest/tools/fetch_session_options.py": (1, _RO),
    "core/backtest/tools/kite_archive.py": (1, _RO),
    "core/backtest/tools/replay_gate.py": (1, _RO), "core/backtest/tools/session_review.py": (1, _RO),
    "core/backtest/tools/thin_backtest.py": (3, _RO), "core/broker/src/services/wealth_db.py": (2, _RO),
    "core/collector/state.py": (1, _RW), "core/trades/api.py": (1, _RW),
    "core/trades/carry_repair.py": (1, _RO),
}


def _counts(match, skip: str | None = None) -> dict[str, int]:
    out = {}
    for rel, tree in _trees().items():
        if skip and rel.startswith(skip):
            continue
        if n := sum(1 for node in ast.walk(tree) if match(node)):
            out[rel] = n
    return out


def _shrink_only(found: dict[str, int], known: dict[str, tuple[int, str]]) -> tuple[dict, dict]:
    grew = {rel: n for rel, n in found.items() if n > known.get(rel, (0, ""))[0]}
    shrank = {rel: found.get(rel, 0) for rel, (n, _why) in known.items() if found.get(rel, 0) < n}
    return grew, shrank


def test_no_new_ist_zone_anywhere_in_mia():
    grew, shrank = _shrink_only(_counts(_is_ist_zone, skip=DECISIONS), IST_ZONE_KNOWN)
    assert not grew, f"a new IST zone; use ideas.clock.IST / shared.session (counts now): {grew}"
    assert not shrank, f"fewer IST zones now; lower or delete their IST_ZONE_KNOWN entry (counts now): {shrank}"


def test_no_new_raw_sqlite_connect():
    grew, shrank = _shrink_only(_counts(_is_raw_sqlite_connect), SQLITE_CONNECT_KNOWN)
    assert not grew, f"a new raw sqlite3.connect; use connect_db() / Repository.connect() (counts now): {grew}"
    assert not shrank, f"fewer raw sqlite3.connect now; lower or delete their SQLITE_CONNECT_KNOWN entry: {shrank}"


def test_shrink_only_lists_catch_a_new_copy():
    """The guards fail on the old behaviour: one more call in a listed module, or any in an unlisted one."""
    tree = ast.parse("from datetime import timedelta, timezone\nimport sqlite3\n"
                     "IST = timezone(timedelta(hours=5, minutes=30))\nc = sqlite3.connect('x.db')\n")
    assert sum(map(_is_ist_zone, ast.walk(tree))) == 1 and sum(map(_is_raw_sqlite_connect, ast.walk(tree))) == 1
    assert _shrink_only({"core/new.py": 1}, IST_ZONE_KNOWN)[0] == {"core/new.py": 1}
    assert _shrink_only({"core/trades/api.py": 2}, SQLITE_CONNECT_KNOWN)[0] == {"core/trades/api.py": 2}


# ── deleted test-only shims and dead helpers (retire means delete): a fake carries the real interface instead ────────
SHIMS = {
    "core/ideas/system_status.py": ('hasattr(supervisor, "degraded")',
                                          "Supervisor.degraded always exists; give a test fake the method"),
    "core/collector/bars_read.py": ('getattr(engine.collector, "symbol_live"',
                                       "Collector.symbol_live always exists; give a test fake the method"),
    "core/ideas/ideas/service.py": ("def equity_triggered(",
                                          "dead outside tests: the slow pass reads equity_shortfall directly"),
}


@pytest.mark.parametrize("rel", sorted(SHIMS))
def test_deleted_shim_stays_deleted(rel):
    text, why = SHIMS[rel]
    assert text not in (ROOT / rel).read_text(encoding="utf-8"), f"{rel}: {text} is back ({why})"
