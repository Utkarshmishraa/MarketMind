"""T-3273 (owner 8 Nov 2026, Backtest rebuild): the pieces of the Backtest page's prepared view, pure where they can be.

Every figure is one the repository already computes (the nightly backtest's kept answer, the strategy register, the
research rule library, the My strategies forward record); this module joins them per tab and adds two things the page
had no home for:

* ``family_grade``: one evidence grade per idea family and side (owner 8 Nov: "look for an edge that can help us"),
  in the research library's three tiers. A family that has a row of its own in the research rule library takes that
  row's tier (graded over its plain-buying control where the library has one); every other family is graded on its
  own nightly figures: PROVEN only on a CERTIFIED holdout verdict; SMALL EDGE with 30+ trades, a positive after-cost
  result whose likely range stays above zero and a positive last 60 sessions; NO EDGE otherwise, with what is missing.
  A label only: it never switches, ranks, sizes or gates anything.
* ``equity_curves``: each family and side's backtest trades summed by month after costs, from the night run's trades
  file (the gate's layers, the exit the gate judges, survivor-only stock rows left out as the gate leaves them out).

RESEARCH / MODELLED figures, advisory. Nothing here places, modifies or cancels an order or approves an idea.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from backtest import research_rules as rr

GRADES = (rr.PROVEN, rr.SMALL_EDGE, rr.NO_EDGE)
NO_CONTROL = "no plain-buying control for this idea type: graded on its own result after costs"


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def library_tier(name: str, research: dict | None) -> dict | None:
    """The research library's first line tier of the rule named ``name`` (its basis says whether it was graded over
    the no-signal control), or None when the library has no such scored row."""
    if not research or research.get("state") != "OK":
        return None
    rule = next((r for r in research.get("rules") or [] if r.get("name") == name), None)
    if not rule or rule.get("state") not in ("OK", "WAITING_BUDGET"):
        return None
    line = next(iter((rule.get("tiers") or {}).values()), None)
    if not line or line.get("tier") not in GRADES:
        return None
    over = _num(line.get("edge_over_control_pct"))
    basis = (f"graded on its edge over plain buying ({over:+.2f}% a trade)" if over is not None
             else "graded by the research library on its own result after costs")
    return {"grade": line["tier"], "basis": basis, "missing": list(line.get("reasons") or []), "source": "library"}


def family_grade(row: dict, recent_ok: bool, research: dict | None = None) -> dict:
    """{grade, basis, missing, source} of one nightly backtest row (see the module doc)."""
    from_library = library_tier(str(row.get("family") or ""), research)
    if from_library:
        return from_library
    if row.get("basis") == "RECENT_ONLY":
        return {"grade": rr.NO_EDGE, "basis": NO_CONTROL, "missing": ["recent sessions only: no long-run figure"],
                "source": "own"}
    if row.get("certification") == "CERTIFIED":
        return {"grade": rr.PROVEN, "basis": f"{NO_CONTROL}; passed every test including the holdout",
                "missing": [], "source": "own"}
    n, mean = int(row.get("trades") or 0), _num(row.get("expectancy_rs"))
    ci = row.get("expectancy_ci") if isinstance(row.get("expectancy_ci"), list) else None
    low = _num(ci[0]) if ci else None
    last60 = _num(((row.get("recent") or {}).get("last_60") or {}).get("expectancy_rs")) if recent_ok else None
    checks = {f"{rr.MIN_N}+ trades": n >= rr.MIN_N,
              "after-cost result above zero": mean is not None and mean > 0,
              "likely range above zero": low is not None and low > 0,
              "last 60 sessions above zero": last60 is not None and last60 > 0}
    missing = [k for k, ok in checks.items() if not ok]
    if not missing:
        missing = ["a passing holdout test for Proven"]
        return {"grade": rr.SMALL_EDGE, "basis": NO_CONTROL, "missing": missing, "source": "own"}
    return {"grade": rr.NO_EDGE, "basis": NO_CONTROL, "missing": missing, "source": "own"}


def equity_curves(trades_path: Path, layers: set[str], validation: dict | None = None) -> dict[str, list[dict]]:
    """{"FAMILY-SIDE": [{month, trades, net_rupees}, ...]} month order, over the night run's trades file: rows of the
    gate's ``layers`` only, each as the gate judges it (stats.judged_rows), survivor-only rows left out
    (stats.certifying_rows). Streams the file; only the month sums are kept."""
    from backtest.core import stats
    sums: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(lambda: [0, 0.0]))
    with open(trades_path, encoding="utf-8") as handle:
        for line in handle:
            if '"family"' not in line or not any(f'"{lay.split("|")[0]}"' in line for lay in layers):
                continue
            row = json.loads(line)
            if f"{row.get('layer')}|{row.get('interval')}" not in layers:
                continue
            for t in stats.certifying_rows(stats.judged_rows([row], validation)):
                net, session = _num(t.get("net_rupees")), str(t.get("session") or "")
                if net is None or len(session) < 7:
                    continue
                cell = sums[f"{t['family']}-{t['side']}"][session[:7]]
                cell[0] += 1
                cell[1] += net
    return {key: [{"month": m, "trades": c[0], "net_rupees": round(c[1], 2)} for m, c in sorted(months.items())]
            for key, months in sums.items()}


def run_status(summary: dict | None, research: dict | None) -> dict:
    """Tonight's run in one block: the nightly backtest's freshness verdict and run time, and the research library's
    night (its session, when it was built, how many rules failed or wait for the next night's budget)."""
    s = summary or {}
    rules = (research or {}).get("rules") or []
    return {"backtest": {"state": s.get("state") or "UNAVAILABLE", "finished_at": (s.get("run") or {}).get("finished_at"),
                         "freshness": s.get("freshness"), "reason": s.get("reason"), "rebuilding": bool(s.get("rebuilding"))},
            "research": {"state": (research or {}).get("state") or "UNAVAILABLE", "session": (research or {}).get("session"),
                         "built_at": (research or {}).get("built_at"), "reason": (research or {}).get("reason"),
                         "rules": len([r for r in rules if not str(r.get("name") or "").startswith(rr.CONTROL_PREFIX)]),
                         "failed": sum(1 for r in rules if r.get("state") == "FAILED"),
                         "waiting": sum(1 for r in rules if r.get("state") == "WAITING_BUDGET")}}


def _register_rows(register: dict | None) -> dict[str, dict]:
    return {str(r.get("family")): r for r in (register or {}).get("families") or []}


def families_tab(summary: dict | None, register: dict | None, stages: dict | None, curves: dict | None,
                 research: dict | None) -> dict:
    """The Families tab body: one row per family and side (long run, then recent only), each with its grade, its
    register row (rules, stage, live paper cells, go-live) and its equity curve; the families the register lists with
    no backtest side; and the drawer's facts. A part that could not be read is UNAVAILABLE with its reason."""
    s = summary or {}
    recent_ok = (s.get("recent") or {}).get("state") == "OK"
    reg = _register_rows(register)
    rows = []
    for kind, source in (("LONG_RUN", s.get("families") or []), ("RECENT_ONLY", s.get("recent_only_families") or [])):
        for f in source:
            key = f"{f.get('family')}-{f.get('side')}"
            rows.append({**f, "key": key, "kind": kind, "grade": family_grade({**f, "basis": kind if kind == "RECENT_ONLY" else f.get("basis")}, recent_ok, research),
                         "register": reg.get(str(f.get("family"))), "curve": (curves or {}).get(key)})
    tested = {str(r.get("family")) for r in rows}
    untested = [r for name, r in reg.items() if name not in tested]
    return {"state": s.get("state") or "UNAVAILABLE", "reason": s.get("reason"), "rows": rows, "untested": untested,
            "basis": s.get("basis"), "judged_exit": s.get("judged_exit"), "older_note": s.get("older_note"),
            "modelled_upper_bound": s.get("modelled_upper_bound"), "recent": {k: v for k, v in (s.get("recent") or {}).items() if k != "families"},
            "drawer": {"closest_to_certified": s.get("closest_to_certified"), "study_evidence": s.get("study_evidence"),
                       "stages": stages, "owner_review": (register or {}).get("owner_review") or [],
                       "stage_rule": (register or {}).get("stage_rule"), "trend_basis": (register or {}).get("trend_basis"),
                       "min_n": (register or {}).get("min_n"), "sources": (register or {}).get("sources") or {},
                       "paper_label": (register or {}).get("paper_label")}}


def research_tab(research: dict | None) -> dict:
    """The Research rules tab body: the library's read as it is (tiers, edge over the control, market-type cells, the
    session's fired list), or UNAVAILABLE with its reason."""
    return research if research else {"state": "UNAVAILABLE", "reason": "the research rules could not be read"}


# ── T-3426 (owner 13 Nov 2026 00:00): every setup and research rule the system found, in one stable order, each with its switch ──
RULE_NO_SWITCH = ("Research only: a research rule never raises an alert, so there is nothing to switch on. It becomes switchable once it is "
                  "certified and you approve it as a live setup.")
GRADE_ORDER = {rr.PROVEN: 0, rr.SMALL_EDGE: 1, rr.NO_EDGE: 2}
GRADE_WORDS = {rr.PROVEN: "Proven", rr.SMALL_EDGE: "Small edge", rr.NO_EDGE: "No edge yet"}


def switch_list(strategies: list[dict], research: dict | None) -> list[dict]:
    """One row per live My strategy (``strategies``: the my-strategies rows with ``switch`` and ``priority`` laid over) and per
    research rule of the library (a rule backing a setup is that setup's row; a no-signal control is not a rule), ordered
    priority first, then the grade (Proven, Small edge, No edge yet, not graded), then the name: an order that never moves
    with a day's counts. A rule's grade is its primary line's tier as the library stored it (my_strategies.nightly_of). Pure."""
    from ideas.ideas import my_strategies as my
    rows = [{"key": s["family"], "kind": "strategy", "name": s.get("name") or s["family"], "grade": s.get("grade") or None,
             "grade_word": GRADE_WORDS.get(s.get("grade"), "Not graded"), "on": bool(s.get("enabled")),
             "priority": s.get("priority"), "switch": s.get("switch"), "reason": None} for s in strategies]
    mine = {s["family"] for s in strategies}
    view = research if (research or {}).get("state") == "OK" else None
    for r in (view or {}).get("rules") or []:
        name = r.get("name")
        if not name or name in mine or r.get("state") == "CONTROL":
            continue
        tier = my.nightly_of(name, view).get("tier")
        rows.append({"key": name, "kind": "rule", "name": r.get("title") or name, "grade": tier if tier in GRADE_ORDER else None,
                     "grade_word": GRADE_WORDS.get(tier, "Not graded"), "on": False, "priority": None, "switch": None,
                     "reason": RULE_NO_SWITCH})
    rows.sort(key=lambda x: (x["priority"] is None, GRADE_ORDER.get(x["grade"], 3), str(x["name"]).casefold(), x["key"]))
    return rows
