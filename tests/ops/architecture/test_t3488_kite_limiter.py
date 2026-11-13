"""T-3488 (review 13 Nov 2026): every active Kite REST / WebSocket path spends the shared per-key Kite budget
(core/kite_limiter.py) or is a named, reasoned exception (docs/architecture/owners.yaml ``kite_gateway.limiter_exceptions``).

A Kite caller is exactly test_kite_gateway's definition (Kite facts, the Kite client / budget modules, the Kite REST base
variable, the Kite MCP host / tool). It takes the budget when it loads ``kite_limiter`` itself, or loads a module whose
file does (one hop: ``market_data.kite``, ``src.services.broker_positions._kite_wait``). A Kite MCP path never counts as
budgeted (Zerodha's hosted server calls Kite on its own login). Shrink-only: an exception whose file now takes the
budget, or no longer calls Kite, fails. Run with -s to print the inventory."""
from __future__ import annotations

import re

import pytest

from .index import index, module_name
from .test_kite_gateway import why_kite

MCP_REASONS = re.compile(r"names:.*(mcp\.kite\.trade|get_historical_data)")


def _module_files(py: dict) -> dict[str, str]:
    """Every name a file is imported by: its module name, and for the broker's ``src`` package the name the broker's own
    code uses (``core/broker/src/services/x.py`` is imported as ``src.services.x``)."""
    out = {}
    for rel in py:
        mod = module_name(rel)
        if not mod:
            continue
        out[mod] = rel
        if mod.startswith("broker.src."):
            out[mod[len("broker."):]] = rel
    return out


def _takes_budget_itself(f) -> bool:
    return any(m == "kite_limiter" or m.startswith("kite_limiter.") for m in f.loads)


def _resolve(name: str, files: dict[str, str]) -> str | None:
    parts = name.split(".")
    for end in range(len(parts), 0, -1):   # "src.services.broker_positions._kite_wait" -> its module file
        rel = files.get(".".join(parts[:end]))
        if rel:
            return rel
    return None


def budget_route(rel: str, py: dict, files: dict[str, str]) -> str | None:
    """How the file spends the shared budget: "kite_limiter" (itself), "via <file>" (one hop) or None."""
    f = py[rel]
    if _takes_budget_itself(f):
        return "kite_limiter"
    for name in sorted(f.loads):
        dep = _resolve(name, files)
        if dep and dep != rel and _takes_budget_itself(py[dep]):
            return f"via {dep}"
    return None


@pytest.fixture(scope="module")
def inventory():
    idx = index()
    files = _module_files(idx.py)
    rows = {}
    for rel, f in sorted(idx.py.items()):
        why = why_kite(rel, f)
        if not why:
            continue
        mcp = any(MCP_REASONS.match(w) for w in why)
        rows[rel] = {"why": why, "mcp": mcp, "route": None if mcp else budget_route(rel, idx.py, files)}
    return idx.owners["kite_gateway"].get("limiter_exceptions") or [], rows


def test_every_kite_path_takes_the_shared_budget_or_is_a_named_exception(inventory):
    exceptions, rows = inventory
    named = {e["path"] for e in exceptions}
    for rel, row in rows.items():
        print(f"{rel}: {row['route'] or ('MCP' if row['mcp'] else 'NO BUDGET')}"
              f"{' (named exception)' if rel in named else ''} <- {', '.join(row['why'])}")
    unbudgeted = {rel: row["why"] for rel, row in rows.items() if row["route"] is None and rel not in named}
    assert not unbudgeted, (f"Kite paths that do not spend the shared budget (core/kite_limiter.py): {unbudgeted}. "
                            "Take a slot (kite_limiter.acquire_sync / broker_positions._kite_wait) or read through "
                            "market-data; never add an exception to make this pass.")


def test_every_limiter_exception_is_still_unbudgeted_and_says_why(inventory):
    exceptions, rows = inventory
    paths = [e["path"] for e in exceptions]
    assert len(paths) == len(set(paths)), paths
    stale = [p for p in paths if p not in rows or rows[p]["route"] is not None]
    assert not stale, f"these files now spend the shared budget or no longer call Kite: delete their exception: {stale}"
    for e in exceptions:
        assert e.get("reason") and re.fullmatch(r"T-\d+", e.get("ticket", "")), e


def test_the_known_paths_are_classified(inventory):
    """The inventory is real: the Kite REST client and the server's REST reader spend the budget themselves, the
    permission probe through broker_positions, the WebSocket and the MCP fallbacks are named exceptions."""
    _, rows = inventory
    assert rows["core/market_data/kite.py"]["route"] == "kite_limiter"
    assert rows["core/broker/src/services/broker_positions.py"]["route"] == "kite_limiter"
    assert rows["core/broker/src/services/kite_auth_service.py"]["route"] == "kite_limiter"
    assert rows["core/broker/src/controllers/broker_controller.py"]["route"] == "via core/broker/src/services/broker_positions.py"
    assert rows["core/market_data/chain.py"]["route"] == "via core/market_data/kite.py"
    assert rows["core/collector/collector.py"]["route"] is None
    assert rows["core/broker/src/services/holdings_sync_service.py"]["mcp"] is True


def test_no_ticketless_growth(inventory):
    """Shrink-only, as measured on 14 Nov 2026 (T-3488): five named exceptions. Lower this when one goes."""
    exceptions, _ = inventory
    assert len(exceptions) <= 5
