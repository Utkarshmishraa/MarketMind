"""T-1180 (architecture spec 2.2/2.3, docs/architecture/target-2026-10/README.md "Gap audit and plan", 21 Oct): indicator
maths, the F&O risk gate / position sizing and market-calendar / session-schedule parsing each belong to one owner module.

Thin wrapper since T-1235 (22 Oct): the owner modules and the known copies now live in docs/architecture/owners.yaml
(the `indicators`, `decisions` and `market_calendar` domains, facts indicator_def / risk_def / calendar_def) and the
facts come from the one code index (tests/ops/architecture/index.py). This file keeps the T-1180 test ids: a NEW module
that defines such a function fails; a listed module that no longer defines one fails too, so the list only shrinks.
Detection: Python by AST (every def, nested ones included), the browser code by a regex over function declarations
and arrow-function constants; names are snake_cased before matching (sessionVwap -> session_vwap)."""
from __future__ import annotations

import ast
import re

import pytest

from architecture.index import ROOT, index, load_owners, snake
from architecture.rules import allowed_of, exceptions_of, family_facts, family_patterns

FAMILIES = {"indicator": "indicator_def", "risk": "risk_def", "calendar": "calendar_def"}


def known(owners: dict) -> dict[str, dict[str, str]]:
    """family -> module -> reason (the owner module and every listed copy)."""
    out: dict[str, dict[str, str]] = {}
    for family, kind in FAMILIES.items():
        entries = {path: "owner module (stays)" for path in allowed_of(owners, kind)}
        entries.update({e["path"]: f"{e['ticket']} {e['reason']}" for e in exceptions_of(owners, kind)})
        out[family] = entries
    return out


KNOWN = known(load_owners())


@pytest.fixture(scope="module")
def found():
    idx = index()
    return {family: {f.path for f in family_facts(idx, family)} for family in FAMILIES}


@pytest.mark.parametrize("family", sorted(FAMILIES))
def test_no_new_module_defines_a_copy(found, family):
    new = sorted(found[family] - set(KNOWN[family]))
    assert not new, (f"new {family} implementation(s) outside docs/architecture/owners.yaml; call the owner module "
                     f"instead (T-1180): {new}")


@pytest.mark.parametrize("family", sorted(FAMILIES))
def test_known_list_only_shrinks(found, family):
    gone = sorted(set(KNOWN[family]) - found[family])
    assert not gone, f"these {family} copies are gone; delete their owners.yaml entries so they cannot come back: {gone}"


def test_every_known_entry_names_its_ticket():
    for family, entries in KNOWN.items():
        for path, reason in entries.items():
            assert re.search(r"T-\d+|owner", reason), (family, path)


def test_the_family_patterns_are_owners_yaml():
    patterns = family_patterns(load_owners())
    assert patterns["indicator"].search("session_vwap") and patterns["risk"].search("lots_fit")
    assert patterns["calendar"].search("is_trading_day") and not patterns["indicator"].search("emailer")


def test_t958_adapters_hold_no_maths_of_their_own():
    """An adapter next to the owner (reason "adapter over the owner") must import market_contracts.indicators, and its
    indicator-named functions only convert inputs and outputs: no for/while loop (a loop is a recurrence, a new copy)."""
    pattern = family_patterns(load_owners())["indicator"]
    adapters = [e["path"] for e in exceptions_of(load_owners(), "indicator_def") if "adapter over the owner" in e["reason"]]
    assert adapters, "the T-958 adapters are listed in owners.yaml"
    for path in adapters:
        tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
        imports = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        assert "market_contracts" in imports or "market_contracts.indicators" in imports, path
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and pattern.search(snake(node.name)):
                loops = [n for n in ast.walk(node) if isinstance(n, (ast.For, ast.While, ast.AsyncFor))]
                assert not loops, f"{path}:{node.name} computes indicator maths itself; call market_contracts.indicators"
