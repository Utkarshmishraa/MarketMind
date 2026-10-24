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
        "known": {
            "mia/orchestrator/nifty_context.py": "T-1530: file is being edited by T-1641 (special sessions); import "
                                                 "lifecycle.STAGED_FAMILIES once that merges",
        },
    },
    # shared by decisions, the Tracker and research tools, so it lives in a shared module (owners.yaml `shared`)
    "stop-hit kinds": {
        "members": frozenset({"STOP_HIT", "TRAILING_STOP_HIT"}),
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
