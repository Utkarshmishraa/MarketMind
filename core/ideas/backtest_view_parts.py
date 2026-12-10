"""T-3273 (owner 8 Nov 2026, Backtest rebuild): the pieces of the Backtest page's prepared view, pure where they can be.

Every figure is one the repository already computes (the nightly backtest's kept answer, the strategy register, the
research rule library, the My strategies forward record); this module joins them per tab and adds two things the page
had no home for:

* ``family_grade``: one evidence grade per idea family and side (owner 8 Nov: "look for an edge that can help us"),
  in the research library's three tiers and by its ONE grader (T-3364: ``research_rules.tier_of``, no second
  definition). A family that has a row of its own in the research rule library takes the tier of that row's line on
  the family's side (bull/up/long/cup/W lines for a buy or CE row, bear/down/short/inverted/M for a sell or PE row; a
  rule that trades one side never grades the other; a rule with several lines and none on this side grades nothing,
  never "the first line"). Every other family is graded on its own nightly figures through the same ``tier_of``: the
  mean AFTER the modelled-premium haircut (type_lifecycle's one haircut; modelled trades with no readable benchmark
  fail closed), t from the haircut likely range (the gate's bootstrap level, backtest.yaml gate_cache.bootstrap),
  Benjamini-Hochberg q over every family and side shown beside it (``peers``), and the library's halves and
  neighbour readings, which a nightly figure does not have, so it cannot reach SMALL EDGE until it is a library rule.
  PROVEN only on a CERTIFIED holdout verdict. A label only: it never switches, ranks, sizes or gates anything.
* ``equity_curves``: each family and side's backtest trades summed by month after costs, from the night run's trades
  file (the gate's layers, the exit the gate judges, survivor-only stock rows left out as the gate leaves them out).

RESEARCH / MODELLED figures, advisory. Nothing here places, modifies or cancels an order or approves an idea.
"""
from __future__ import annotations

import functools
import json
import logging
import re
from collections import defaultdict
from pathlib import Path
from statistics import NormalDist
from typing import Any

from backtest import research_rules as rr
from shared.contracts.numeric import finite_number as _num

GRADES = (rr.PROVEN, rr.SMALL_EDGE, rr.NO_EDGE)
_log = logging.getLogger(__name__)
NO_CONTROL = "no plain-buying control for this idea type: graded on its own result after costs"


LONG_WORDS = {"bull", "up", "long", "cup", "w", "breakout", "call", "calls", "ce", "buy"}
SHORT_WORDS = {"bear", "down", "short", "inverted", "m", "breakdown", "put", "puts", "pe", "sell"}
NO_HALVES = "the nightly figure has no halves or neighbour readings: SMALL EDGE needs it as a research library rule"


def _side_of(side: Any) -> str | None:
    """"long" / "short" of a backtest row's side (BUY or CE / SELL or PE), None when unknown."""
    s = str(side or "").upper()
    return "long" if s in ("BUY", "CE", "LONG") else "short" if s in ("SELL", "PE", "SHORT") else None


def _line_side(line: str) -> str | None:
    words = set(re.split(r"[^a-z0-9]+", str(line).lower()))
    long_, short_ = bool(words & LONG_WORDS), bool(words & SHORT_WORDS)
    return "long" if long_ and not short_ else "short" if short_ and not long_ else None


def library_tier(name: str, research: dict | None, side: Any = None) -> dict | None:
    """The research library's tier of the rule named ``name`` on the row's ``side`` (module doc; its basis says whether
    it is graded on its own net, with its edge over the no-signal control and its gross edge against its cost beside it: T-3433), or None
    when the library has no scored line for that side."""
    if not research or research.get("state") != "OK":
        return None
    rule = next((r for r in research.get("rules") or [] if r.get("name") == name), None)
    if not rule or rule.get("state") not in ("OK", "WAITING_BUDGET"):
        return None
    want = _side_of(side)
    if want and rule.get("sides") in ("long", "short") and rule["sides"] != want:
        return None
    lines = [(k, v) for k, v in (rule.get("tiers") or {}).items() if isinstance(v, dict)]
    if len(lines) > 1:
        lines = [(k, v) for k, v in lines if want and _line_side(k) == want]
    if len(lines) != 1 or lines[0][1].get("tier") not in GRADES:
        return None
    line = lines[0][1]
    over = _num(line.get("edge_over_control_pct"))
    # T-3433 C3 / C5: graded on its own net; the edge over plain buying and the gross edge against the cost are shown beside it
    basis = "graded by the research library on its own result after costs"
    if over is not None:
        basis += f"; beside it, {over:+.2f}% a trade over plain buying"
    if line.get("cost_words"):
        basis += f"; {line['cost_words']}"
    return {"grade": line["tier"], "basis": basis, "missing": list(line.get("reasons") or []), "source": "library",
            "line": lines[0][0]}


@functools.lru_cache(maxsize=1)
def _ci_z() -> float | None:
    """The z of the nightly rows' likely range (backtest.yaml gate_cache.bootstrap.ci_level, two-sided)."""
    try:
        from backtest.core import load_config
        level = float(((load_config().get("gate_cache") or {}).get("bootstrap") or {})["ci_level"])
        return NormalDist().inv_cdf(0.5 + level / 2) if 0 < level < 1 else None
    except Exception:  # noqa: BLE001 - no level: no t, the grade says so (fails closed)
        _log.warning("backtest_view_ci_level_unreadable", exc_info=True)
        return None


def own_figures(row: dict) -> dict:
    """{n, mean, t, haircut, missing}: a nightly row's mean per trade after the modelled-premium haircut and its t from
    the likely range (shifted by the same haircut). Unknown stays None and is named in ``missing``."""
    from ideas.ideas.type_lifecycle import _haircut
    n, mean = int(row.get("trades") or 0), _num(row.get("expectancy_rs"))
    missing: list[str] = []
    after, cut = mean, None
    if mean is not None and n:
        h = _haircut([row], n)
        after, cut = h["expectancy_after_haircut_rs"], h["haircut_rs_per_trade"]
        if after is None:
            missing.append("modelled premiums with no readable haircut benchmark")
    ci = row.get("expectancy_ci") if isinstance(row.get("expectancy_ci"), list) and len(row["expectancy_ci"]) == 2 else None
    lo, hi = (_num(ci[0]), _num(ci[1])) if ci else (None, None)
    z, t = _ci_z(), None
    if after is not None and lo is not None and hi is not None and z and hi > lo:
        t = round(after / ((hi - lo) / (2 * z)), 2)
    elif after is not None:
        missing.append("no likely range: t unknown")
    return {"n": n, "mean": after, "t": t, "haircut": cut, "missing": missing}


def family_grade(row: dict, recent_ok: bool, research: dict | None = None, peers: list[dict] | None = None) -> dict:
    """{grade, basis, missing, source} of one nightly backtest row (see the module doc). ``peers``: every row graded
    beside it, ``row`` itself among them (the BH family); without them q is unknown and the grade fails closed."""
    from_library = library_tier(str(row.get("family") or ""), research, row.get("side"))
    if from_library:
        return from_library
    if row.get("basis") == "RECENT_ONLY":
        return {"grade": rr.NO_EDGE, "basis": NO_CONTROL, "missing": ["recent sessions only: no long-run figure"],
                "source": "own"}
    if row.get("certification") == "CERTIFIED":
        # T-3547: the grade names the layer whose holdout earned it, never the row's mixed trade-weighted figures
        from ideas.ideas.idea_status import basis_of
        layer = str(row.get("certified_layer") or "").split("|", 1)[0] or None
        on = f"certified on the {basis_of({'layer': layer})} holdout" if layer else "certified on the holdout (its price basis was not recorded)"
        return {"grade": rr.PROVEN, "basis": f"{NO_CONTROL}; {on}: passed every test including it",
                "missing": [], "source": "own", "layer": layer, "layer_words": basis_of({"layer": layer}) if layer else None}
    own = own_figures(row)
    q = None
    if peers:
        from backtest.core.certify import bh_adjusted
        ps = {i: rr.one_sided_p(own_figures(p)["t"]) for i, p in enumerate(peers) if p.get("basis") != "RECENT_ONLY"}
        me = next((i for i, p in enumerate(peers) if p is row), None)
        if me is not None and ps.get(me) is not None:
            q = bh_adjusted({k: (1.0 if v is None else v) for k, v in ps.items()}).get(me)
    got = rr.tier_of({"all": {"n": own["n"], "mean": own["mean"], "t": own["t"]}, "halves": {}}, [], None, q, None)
    tier = rr.NO_EDGE if got["tier"] == rr.PROVEN else got["tier"]   # PROVEN only through the holdout certificate
    last60 = _num(((row.get("recent") or {}).get("last_60") or {}).get("expectancy_rs")) if recent_ok else None
    missing = own["missing"] + [r.removeprefix("not ") for r in got["reasons"]]
    if not (last60 is not None and last60 > 0):
        missing.append("last 60 sessions above zero")
    missing.append(NO_HALVES)
    if own["haircut"]:
        from shared.contracts.money import rupees
        missing.insert(0, f"graded after the {rupees(own['haircut'])}/trade modelled-premium haircut")
    return {"grade": tier, "basis": NO_CONTROL, "missing": missing, "source": "own",
            "t": own["t"], "bh_q": q, "mean_after_haircut": own["mean"]}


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
    sources = (("LONG_RUN", s.get("families") or []), ("RECENT_ONLY", s.get("recent_only_families") or []))
    graded = {id(f): {**f, "basis": kind if kind == "RECENT_ONLY" else f.get("basis")} for kind, src in sources for f in src}
    peers = list(graded.values())
    for kind, source in sources:
        for f in source:
            key = f"{f.get('family')}-{f.get('side')}"
            rows.append({**f, "key": key, "kind": kind, "grade": family_grade(graded[id(f)], recent_ok, research, peers),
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
    """The Research rules tab body: the library's tiers, edge over the control, market-type cells and the session's fired
    list, or UNAVAILABLE with its reason. T-4362 (live 10 Dec 2026: 29.7 MB, 3.4 MB gzipped, about 950 ms to load): only
    what the page shows is sent; the grading workings and the per-year splits stay in the library. Built once per library
    value (the same object while its file is unchanged), so http_perf.KeptJson keeps its bytes."""
    global _RESEARCH_KEPT
    if not research:
        return {"state": "UNAVAILABLE", "reason": "the research rules could not be read"}
    held = _RESEARCH_KEPT
    if held is None or held[0] is not research:
        held = _RESEARCH_KEPT = (research, _page_library(research))
    return held[1]


_RESEARCH_KEPT: tuple[dict, dict] | None = None   # (the library's value, what the tab sends of it)
# grading workings no screen reads (components/backtesting/research-rules.js, research-cells.js, research-groups.js)
TIER_WORKINGS = frozenset({"forward_cost_basis", "checks", "dsr_basis", "evidence_reasons", "evidence_ladder", "basis",
                           "t_basis", "cost_check", "baseline", "control"})
FIGURE_KEYS = ("n", "mean", "t")
CELL_KEYS = ("rule", "line", "tier", "timeframe", "side", "market_type", "n", "win_pct", "mean_net_pct", "edge_over_control_pct")


def _page_tier(tier: dict) -> dict:
    out = {k: v for k, v in tier.items() if k not in TIER_WORKINGS}
    for k in ("primary", "forward"):
        if isinstance(out.get(k), dict):
            out[k] = {f: out[k][f] for f in FIGURE_KEYS if f in out[k]}
    if isinstance(out.get("decay"), dict):
        out["decay"] = {k: v for k, v in out["decay"].items() if k != "control"}
    return out


def _page_library(research: dict) -> dict:
    out = dict(research)
    if "rules" in out:
        out["rules"] = [{**{k: v for k, v in r.items() if k != "lines"},
                         **({"tiers": {line: _page_tier(t) for line, t in r["tiers"].items()}} if r.get("tiers") else {})}
                        for r in out["rules"] or []]
    if "market_cells" in out:
        out["market_cells"] = [{k: c[k] for k in CELL_KEYS if k in c} for c in out["market_cells"] or []]
    return out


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
