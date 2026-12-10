"""T-4333 stage 1 (owner 21 Nov 2026): the Strategies page's "What works so far" body, read from the kept part of
``GET /api/ideas/backtest/view/works`` (ideas/backtest_view.py builds the part with ``backtest.research.works_list`` in a process of
its own, once per state of the night's result files; a request never computes). This module only joins and slims that list:

* ``join_grades``  puts the families tab's own evidence grade on each live idea type's row (one grader, never a second one) and
                   leaves every rule line's stored library grade as it is.
* ``slim``         keeps the full risk block (R, R-squared, Kelly, Monte Carlo, doubling) on the rows the page draws as cards (the
                   tiers that pass or confirm something, and every live idea type) and only the figures the page reads on the rest,
                   without the basis sentences no screen shows, so the body stays small.

RESEARCH / PAPER / SIMULATED labels and the exact counts come through unchanged. Pure; no clock, no file, no order, no alert.
"""
from __future__ import annotations

from typing import Any

CARD_TIERS = ("PASSES", "CORRECTED", "PROMISING", "DEV_ONLY")
RECORD_KEYS = ("state", "unit", "mean_r", "r2_cumulative_r", "r2_equity")   # what works-model.js riskFacts reads of a non-card row
UNREAD = (("development", ("basis", "unit", "selection_window")), ("confirmation", ("basis",)))
ANSWER_WORDS = {
    "good": "Made money after costs on its development record",
    "bad": "Lost money after costs on its development record",
    "none": "No development record to judge",
}


def join_grades(works: dict, families: dict | None) -> dict:
    """The body with each LIVE_FAMILY row's ``grade`` taken from the families tab (``rows[*].key`` "FAMILY-SIDE", ``grade.grade``)."""
    by: dict[str, Any] = {}
    for row in (families or {}).get("rows") or []:
        grade = row.get("grade") or {}
        by[str(row.get("key"))] = grade.get("grade") if isinstance(grade, dict) else grade
    rows = []
    for r in works.get("rows") or []:
        if r.get("kind") == "LIVE_FAMILY":
            r = {**r, "grade": by.get(f"{r.get('family')}-{r.get('side')}")}
        rows.append(r)
    return {**works, "rows": rows}


def _record_only(risk: dict | None) -> dict | None:
    if not risk:
        return risk
    return {k: risk[k] for k in RECORD_KEYS if k in risk}


def _without(block: Any, keys: tuple[str, ...]) -> Any:
    return {k: v for k, v in block.items() if k not in keys} if isinstance(block, dict) else block


def slim(works: dict) -> dict:
    rows = []
    for r in works.get("rows") or []:
        card = r.get("kind") == "LIVE_FAMILY" or r.get("tier") in CARD_TIERS
        out = r if card else {**r, "risk": _record_only(r.get("risk"))}
        # T-4353: the basis sentences and the selection window repeat on 5,000+ rows and no screen reads them
        out = {**out, **{k: _without(out[k], drop) for k, drop in UNREAD if k in out}}
        rows.append(out)
    return {**works, "rows": rows}


def answer(works: dict) -> list[dict]:
    """"Which strategies we used gave good results": one line per live idea type and side, from its own measured record (good or
    bad), in the page's order. Plain figures only; nothing is a recommendation."""
    out = []
    for r in works.get("rows") or []:
        if r.get("kind") != "LIVE_FAMILY":
            continue
        dev = r.get("development") or {}
        conf = r.get("confirmation") or {}
        mean = dev.get("mean_net_rupees")
        out.append({"key": r["key"], "name": r.get("name"), "verdict": ANSWER_WORDS["none" if mean is None else ("good" if dev.get("net_positive") else "bad")],
                    "n": dev.get("n"), "mean_net_rupees": mean, "mean_r": dev.get("mean_r"), "confirmation": conf.get("state"),
                    "confirmation_n": conf.get("n"), "confirmation_mean_net_rupees": conf.get("mean_net_rupees"), "grade": r.get("grade"), "state": r.get("state")})
    return out


def view(works: dict | None, families: dict | None) -> dict | None:
    """The tab's ``works`` body, or None while the part has no value (the part's own state says why)."""
    if not works:
        return None
    joined = join_grades(works, families)
    return {**slim(joined), "used": answer(joined)}
