"""T-4333 (owner 21 Nov 2026: "show it on the Research page 'What works so far'"): the edge search's one summary, in order, for Research > Results.
RESEARCH / PAPER / SIMULATED only: nothing here certifies, sizes or approves anything.

The summary is one committed file (``studies/results/2026-11-21-edge-search/summary.json``) made by ``compose`` from the stored results of the search (the
frozen qualified list, the real-price final run, the tuning, the lane scenarios); ``works_list.build`` carries it as ``edge_search`` and the card draws it.
The list is in the owner's order: proven; small edge; tuned small edge that survived real prices; positive on model prices but gone on real prices; no
edge. A count here is a count of rows of the frozen list and no row is relabelled to reach a number.
"""
from __future__ import annotations

import json
from pathlib import Path

SUMMARY = Path(__file__).resolve().parent.parent / "studies" / "results" / "2026-11-21-edge-search" / "summary.json"
SCHEMA = "edge_search/1"
ORDER = (("PROVEN", "Proven"),
         ("SMALL_EDGE", "Small edge"),
         ("TUNED_SURVIVED", "Tuned small edge that survived real prices"),
         ("REAL_POSITIVE", "Positive on model prices and on real prices (readable)"),
         ("MODEL_ONLY", "Positive on model prices, gone on real prices"),
         ("NOT_READABLE", "Positive on model prices, too few real trades to read"),
         ("NO_EDGE", "No edge found"))
CODES = tuple(c for c, _ in ORDER)


def read(path: Path | None = None) -> dict | None:
    """The stored summary, or None while none is stored (the card then says the search has not finished, never an empty list)."""
    p = Path(path or SUMMARY)
    if not p.is_file():
        return None
    body = json.loads(p.read_text(encoding="utf-8"))
    return body if body.get("schema") == SCHEMA else None


def group_of(entry: dict, real: dict | None, tuned: dict | None = None) -> str:
    """The summary group of one frozen-list row from its own stored figures and, where it was priced, its real-price record. A readable real record is 30
    or more priced trades; below that the row says "too few real trades", never "gone"."""
    tiers = entry.get("tiers") or []
    if "PROVEN" in tiers:
        return "PROVEN"
    if "SMALL_EDGE" in tiers:
        return "SMALL_EDGE"
    if tuned and tuned.get("survived_real"):
        return "TUNED_SURVIVED"
    if entry.get("conclusion") not in ("waiting for more results", "confirmed on later data"):
        return "NO_EDGE"   # a loss, within chance, an edge smaller than costs, a forward record that contradicts it: no edge found
    summary = (real or {}).get("summary") or {}
    n = summary.get("n") or 0
    if n < 30:
        return "NOT_READABLE"
    mean = (summary.get("net_per_lot") or {}).get("mean")
    return "REAL_POSITIVE" if (mean or 0) > 0 else "MODEL_ONLY"


def compose(qlist: dict, final: dict | None, *, tuned: dict | None = None, lanes: dict | None = None, extras: dict | None = None) -> dict:
    """The summary body from the frozen list and the stored results. ``extras``: the plain-word lists written by the lead of the search (what to forward-paper
    trade, the weakest assumptions, what the owner decides, what the collector should record)."""
    groups = {c: [] for c in CODES}
    real_by = (final or {}).get("my_strategies") or {}
    for e in qlist["entries"]:
        real = real_by.get(e["key"])
        g = group_of(e, real, (tuned or {}).get(e["key"]))
        s = (real or {}).get("summary") or {}
        groups[g].append({"key": e["key"], "name": e.get("name"), "tiers": e.get("tiers"), "conclusion": e.get("conclusion"), "why": e.get("why"),
                          "development": e.get("development"), "real": None if not s else {
                              "priced": real.get("priced"), "signals": real.get("signals_on_recorded_sessions"), "win_pct": s.get("win_pct"),
                              "net_per_lot": s.get("net_per_lot"), "ret_on_premium_pct": s.get("ret_on_premium_pct"), "profit_factor": s.get("profit_factor"),
                              "max_drawdown": s.get("max_drawdown"), "readable": s.get("readable"), "capital": s.get("capital")}})
    out = {"schema": SCHEMA, "label": "RESEARCH / PAPER / SIMULATED · NOT CERTIFIED. The edge search, in order. Nothing here approves, sizes or places a trade.",
           "as_of": (extras or {}).get("as_of"), "groups": [{"code": c, "title": t, "count": len(groups[c]), "items": groups[c]} for c, t in ORDER],
           "counts": {c: len(groups[c]) for c in CODES} | {"on_the_list": len(qlist["entries"])},
           "real_run": None if final is None else {"sessions": final.get("recorded_sessions"), "label": final.get("label"),
                                                   "families": final.get("families_real_vs_model"), "not_priced_here": final.get("not_priced_here")},
           "lanes": lanes}
    out.update({k: v for k, v in (extras or {}).items() if k != "as_of"})
    return out
