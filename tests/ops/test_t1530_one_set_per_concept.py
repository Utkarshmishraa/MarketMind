"""T-1530 (simplify review 23 Oct, sections 16 and 20): one definition per concept in the Python services.

A concept below has ONE home; every other module imports it. A NEW copy anywhere in the scanned tree fails; a listed
copy that is gone fails too, so a listed exception can only shrink (each one names why it is still there).
The scanned tree is the one code index of tests/ops/architecture (mia/ Python, no tests), so this guard never reads a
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
        "home": "mia/orchestrator/ideas/lifecycle.py",
        "known": {},
    },
    # shared by decisions, the Tracker and research tools, so it lives in a shared module (owners.yaml `shared`)
    "stop-hit kinds": {
        "members": frozenset({"STOP_HIT", "TRAILING_STOP_HIT"}),
        "home": "mia/market_contracts/event_kinds.py",
        "known": {},
    },
    # T-1653: the kinds that end an idea; was six copies (ideas store / review / messages / simulate, replay_ideas,
    # exit_experiments) with the same members
    "terminal event kinds": {
        "members": frozenset({"TARGET_HIT", "STOP_HIT", "TRAILING_STOP_HIT", "TIME_EXIT", "EXPIRY_EXIT"}),
        "home": "mia/market_contracts/event_kinds.py",
        "known": {},
    },
}


@functools.lru_cache(maxsize=1)
def _trees() -> dict[str, ast.AST]:
    out = {}
    for rel in index().py:
        if rel.startswith("mia/"):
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


# ── percentile: one nearest-rank helper (market_observability.percentile.nearest_rank) ───────────────────────────────
PERCENTILE_HOME = "mia/market_observability/percentile.py"
# Functions named like a percentile that are NOT the nearest-rank latency percentile. Each gives a different answer for
# the same values, so merging one would change a number on screen (T-1530: reported, not chosen).
PERCENTILE_OTHERS = {
    ("mia/orchestrator/ideas/service.py", "percentile"): "T-1530: nearest rank on a rounded (n-1) index, rounded to "
                                                         "0.1 s (alert latency view); differs from nearest_rank",
    ("mia/trade_tracker/analytics.py", "_percentile"): "T-1530: linear interpolation, q in 0..100 (trade analytics IQR "
                                                        "and over-trading cut); differs from nearest_rank",
    ("mia/orchestrator/ideas/scan.py", "percentile"): "T-1530: a percentile RANK of one value (relative strength), "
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
    assert PERCENTILE_HOME in found, "market_observability.percentile no longer computes the nearest rank"
    others = {rel: lines for rel, lines in found.items() if rel != PERCENTILE_HOME}
    assert not others, f"a second nearest-rank percentile; call market_observability.percentile.nearest_rank: {others}"


def test_percentile_named_functions_are_the_known_others():
    named = {(rel, name) for rel, f in index().py.items() if rel.startswith("mia/") and rel != PERCENTILE_HOME
             for _, name in f.defs if name.lstrip("_") == "percentile"}
    assert named == set(PERCENTILE_OTHERS), (
        f"new: {sorted(named - set(PERCENTILE_OTHERS))} (call market_observability.percentile.nearest_rank); "
        f"gone: {sorted(set(PERCENTILE_OTHERS) - named)} (delete their PERCENTILE_OTHERS entry)")


# ── IST in the decisions engine: one 'HH:MM' formatter (orchestrator.clock.ist_hhmm) and no new IST constant ──────────
DECISIONS = "mia/orchestrator/"
IST_HOME = "mia/orchestrator/clock.py"
# x.astimezone(IST).strftime("%H:%M") written out by hand (none left; a listed one may only be removed).
HHMM_KNOWN: dict[str, str] = {}
# Decisions modules that still define their own IST constant (list only shrinks: import orchestrator.clock.IST). The
# fixed-offset ones (timezone(+05:30)) differ from clock's ZoneInfo("Asia/Kolkata") in tzname(), so each is moved
# with a check of its own output, not in bulk.
IST_CONSTANT_KNOWN = {
    "mia/orchestrator/alert_budget.py", "mia/orchestrator/alerts/model.py", "mia/orchestrator/ban_list.py",
    "mia/orchestrator/budget_report.py", "mia/orchestrator/candles.py",
    "mia/orchestrator/config_snapshot.py", "mia/orchestrator/data_integrity.py", "mia/orchestrator/desk_ai_router.py",
    "mia/orchestrator/forecast.py", "mia/orchestrator/guardrails.py",
    "mia/orchestrator/http_perf.py", "mia/orchestrator/ideas/series.py",
    "mia/orchestrator/observed_signals.py",
    "mia/orchestrator/option_guide.py", "mia/orchestrator/personal_closed_router.py",
    "mia/orchestrator/personal_day_review.py", "mia/orchestrator/providers.py", "mia/orchestrator/replay.py",
    "mia/orchestrator/risk.py", "mia/orchestrator/session.py",
    "mia/orchestrator/settings_overview.py", "mia/orchestrator/storage_view.py", "mia/orchestrator/system_status.py",
}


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
    assert IST_HOME in found, "orchestrator.clock.ist_hhmm no longer formats HH:MM"
    new = {rel: lines for rel, lines in found.items() if rel != IST_HOME and rel not in HHMM_KNOWN}
    assert not new, f"HH:MM IST written by hand; call orchestrator.clock.ist_hhmm: {new}"
    gone = sorted(set(HHMM_KNOWN) - set(found))
    assert not gone, f"these now use clock.ist_hhmm; delete them from HHMM_KNOWN: {gone}"


def test_no_new_ist_constant_in_decisions():
    found = {rel for rel, tree in _trees().items() if rel.startswith(DECISIONS) and _defines_ist(tree)}
    assert IST_HOME in found
    new = sorted(found - IST_CONSTANT_KNOWN - {IST_HOME})
    assert not new, f"a new IST constant in decisions; import orchestrator.clock.IST instead: {new}"
    gone = sorted(IST_CONSTANT_KNOWN - found)
    assert not gone, f"these import the one IST now; delete them from IST_CONSTANT_KNOWN: {gone}"


# T-1852: the Test-a-day sandbox (replay_lab/sandbox) has no IST constant of its own either; it imports orchestrator.clock.IST.
SANDBOX = "mia/replay_lab/sandbox/"


def test_no_ist_constant_in_the_test_day_sandbox():
    found = sorted(rel for rel, tree in _trees().items() if rel.startswith(SANDBOX) and _defines_ist(tree))
    assert not found, f"an IST constant in the Test-a-day sandbox; import orchestrator.clock.IST instead: {found}"


# ── deleted test-only shims and dead helpers (retire means delete): a fake carries the real interface instead ────────
SHIMS = {
    "mia/orchestrator/system_status.py": ('hasattr(supervisor, "degraded")',
                                          "Supervisor.degraded always exists; give a test fake the method"),
    "mia/signal_engine/bars_read.py": ('getattr(engine.collector, "symbol_live"',
                                       "Collector.symbol_live always exists; give a test fake the method"),
    "mia/orchestrator/ideas/service.py": ("def equity_triggered(",
                                          "dead outside tests: the slow pass reads equity_shortfall directly"),
}


@pytest.mark.parametrize("rel", sorted(SHIMS))
def test_deleted_shim_stays_deleted(rel):
    text, why = SHIMS[rel]
    assert text not in (ROOT / rel).read_text(encoding="utf-8"), f"{rel}: {text} is back ({why})"
