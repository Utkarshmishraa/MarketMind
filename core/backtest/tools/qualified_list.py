"""T-4333 (owner 21 Nov 2026: "run the qualified list of ideas / strategies / rules ONE FINAL TIME against the only data we hold with real option-chain /
price detail"): the qualified list, frozen BEFORE that run. RESEARCH ONLY: it reads the stored "What works so far" payload
(``backtest.research.works_list``) and writes one pre-registration file; it changes no grade, no setting, no alert.

    python -m backtest.tools.qualified_list build --works <works payload> --out <pre-registration file> [--neighbours <late-day result>]

Who is on the list (every rule is the owner's of 21 Nov 2026, written down here before any real-price figure):
  1. PROVEN: the library's own grade (research_rules.tier_of) is PROVEN.
  2. SMALL EDGE: the library's grade is SMALL EDGE.
  3. CORRECTED: the line passes the whole-search correction (Hansen SPA / White reality check, Benjamini-Yekutieli across families).
  4. DEV POSITIVE: positive net mean after costs with the library's own clustered t of at least 2 in development AND a positive mean in both
     2018-2021 and 2022 to April 2024 (the repo's own out-of-sample cut). A line whose windows are not stored is listed with the reason, never
     dropped and never counted as positive in both windows.
  5. LIVE: every live idea type the works list holds, for comparison (their modelled results are an upper bound).
  6. OWNER: the owner's rows of "positive in development, not confirmed" (named in OWNER_ROWS), each STUDIED TO A CONCLUSION from its stored figures
     by ``conclude`` (confirmed on later data / rejected / edge smaller than costs / forward contradicts / within chance / waiting for N more results).
A line is on the list once however many of these hold. The counts per tier are exact and no row is relabelled to reach a number.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

LABEL = ("RESEARCH / PAPER / SIMULATED, NOT CERTIFIED. The qualified list for the one final run on real recorded prices: a list of what to test, "
         "never a list of what works.")
SIGNIFICANT_T = 2.0
CONFIRM_MIN = 30
FIRST_WINDOW, LATER_WINDOW = "2018 to 2021", "2022 to April 2024"
# the owner's "positive in development, not confirmed" rows, by the stored key (a prefix of the works row key); the first column is the owner's own name for it
OWNER_ROWS = (
    ("RSI(14) re-cross of 30 / 70, retunes", "OSC_RSI_30_70_STOCKS|"),
    ("RSI(14) cross of 50, day, long", "OSC_RSI_50_STOCKS|day|long"),
    ("NIFTY 60-minute opening range, puts", "TRIAL_NIFTY_ORB60|PE"),
    ("Strong running trend", "MY_STRONG_RUNNING_TREND|"),
    ("Other indexes breakdown, DEMA 7/11, 45 minutes", "MY_OTHER_INDEX_BREAKDOWN_DEMA_45|"),
    ("Index breakout, EMA 10/22, 45 minutes", "MY_INDEX_BREAKOUT_EMA_45|"),
    ("BANKNIFTY breakdown, DEMA 10/21, 15 minutes", "MY_BANKNIFTY_BREAKDOWN_DEMA_15|"),
    ("NIFTY opening range reversal, 60 minutes", "ORB_GROWW_NIFTY|REVERSAL|60"),
)
OWNER_ROWS_NAMED = len(OWNER_ROWS)   # the brief counts 10 rows and names these eight: the other two are on the list anyway by their figures (tier 4)
CONCLUSIONS = ("confirmed on later data", "rejected", "edge smaller than costs", "forward record contradicts development", "within chance",
               "waiting for more results")


def _f(x):
    return None if x is None else float(x)


def _t(dev: dict):
    """The line's clustered t where the library stored one, else its plain t."""
    return _f(dev.get("t_cluster")) if dev.get("t_cluster") is not None else _f(dev.get("t"))


def windows(row: dict) -> dict:
    """{first, later: mean or None, both_positive: True / False / None (not stored)} of a rule line's two development windows."""
    dev = row.get("development") or {}
    first = _f((dev.get("selection_window") or {}).get("mean"))
    later = _f((dev.get("later_window") or {}).get("mean"))
    both = None if first is None or later is None else (first > 0 and later > 0)
    return {"first": first, "later": later, "both_positive": both}


def tiers_of(row: dict, graded: str | None = None) -> list[str]:
    """The list tiers a works row falls in, from its stored figures (``graded``: a grade word that replaces the stored one, the late-day re-run)."""
    out = []
    grade = graded or row.get("grade")
    corr = (row.get("correction") or {})
    dev = row.get("development") or {}
    if row.get("kind") == "LIVE_FAMILY":
        out.append("LIVE")
    if grade == "PROVEN":
        out.append("PROVEN")
    if grade == "SMALL EDGE":
        out.append("SMALL_EDGE")
    if corr.get("state") == "PASSES":
        out.append("CORRECTED")
    pos = (_f(dev.get("mean_net_pct")) or 0) > 0 or bool(dev.get("net_positive"))
    t = _t(dev)
    if row.get("kind") == "RULE_LINE" and pos and (t or 0) >= SIGNIFICANT_T:
        w = windows(row)["both_positive"]
        if w is True:
            out.append("DEV_POSITIVE")
        elif w is None:
            out.append("DEV_POSITIVE_WINDOWS_NOT_STORED")
    return out


def conclude(row: dict) -> dict:
    """A row studied to one conclusion from its own stored figures. Words only; the order of the checks is the order of strength against the row."""
    dev = row.get("development") or {}
    conf = row.get("confirmation") or {}
    corr = row.get("correction") or {}
    mean = _f(dev.get("mean_net_pct"))
    if mean is None:
        mean = _f(dev.get("mean_net_rupees"))
    t = _t(dev)
    if not (dev.get("n") or 0):
        return {"conclusion": "no record yet", "why": "no development result is stored for it"}
    n_conf = int(conf.get("n") or 0)
    cost = _f(dev.get("cost_pct"))
    w = windows(row)
    need = max(CONFIRM_MIN - n_conf, 0)
    if mean is None or mean <= 0:
        return {"conclusion": "rejected", "why": "it does not make money in development after costs"}
    if conf.get("state") == "NEGATIVE" or (n_conf >= CONFIRM_MIN and (_f(conf.get("mean_net_pct")) or 0) <= 0):
        return {"conclusion": "forward record contradicts development", "why": f"{n_conf} later results with a net mean at or below zero"}
    if cost is not None and mean < cost:
        return {"conclusion": "edge smaller than costs", "why": f"net mean {mean:.3f} percent is below one round trip's cost of {cost:.3f} percent"}
    if t is None or t < SIGNIFICANT_T:
        return {"conclusion": "within chance", "why": f"clustered t {t if t is None else round(t, 2)} is below {SIGNIFICANT_T:g}"}
    if corr.get("state") == "PASSES" and w["both_positive"] is True and n_conf >= CONFIRM_MIN and (_f(conf.get("mean_net_pct")) or 0) > 0:
        return {"conclusion": "confirmed on later data", "why": "passes the whole-search correction, positive in both windows and on its forward record"}
    if corr.get("state") == "PASSES" and w["both_positive"] is True:
        return {"conclusion": "waiting for more results",
                "why": f"passes the whole-search correction and is positive in both windows; its forward record has {n_conf} of {CONFIRM_MIN} results"}
    why = (f"t {round(t, 2)}, positive in both windows" if w["both_positive"] is True else
           "positive in only one window" if w["both_positive"] is False else "its two windows are not stored")
    return {"conclusion": "waiting for more results", "why": f"{why}; not through the correction; {need} more forward results needed"}


def entry_of(row: dict, tiers: list[str], graded: str | None, owner_name: str | None) -> dict:
    dev = row.get("development") or {}
    conf = row.get("confirmation") or {}
    out = {"key": row["key"], "rule": row["key"].split("|")[0], "name": row.get("name"), "kind": row.get("kind"), "tiers": tiers, "frame": row.get("frame"),
           "universe": row.get("universe"), "vehicle": row.get("vehicle"), "grade": graded or row.get("grade"),
           "development": {"n": dev.get("n"), "mean_net_pct": dev.get("mean_net_pct"), "t": _t(dev),
                           "win_pct": dev.get("win_pct"), "cost_pct": dev.get("cost_pct")},
           "windows": windows(row), "forward": {"state": conf.get("state"), "n": conf.get("n"), "mean_net_pct": conf.get("mean_net_pct")},
           "neighbours_positive": row.get("neighbours_positive"), **conclude(row),
           "paper_record": "a paper-only forward row from the first session after this pre-registration (recorded prices where the contract is held)"}
    if owner_name:
        out["owner_row"] = owner_name
    return out


def build(works: dict, *, graded: dict[str, str] | None = None, source_sha: str | None = None) -> dict:
    """The pre-registration body. ``graded``: {row key: grade word} replacing the stored grade (the late-day neighbours re-run)."""
    graded = graded or {}
    rows = works["rows"]
    named, lines_seen = {}, {}
    for owner_name, prefix in OWNER_ROWS:
        hits = [r for r in rows if r["key"].startswith(prefix)]
        if hits:   # the best-evidenced line of the rule stands for the owner's row (the highest development t; a named line is exact)
            named[owner_name] = max(hits, key=lambda r: (_t(r.get("development") or {}) if _t(r.get("development") or {}) is not None else -99))
            lines_seen[owner_name] = len(hits)
    entries, seen = [], set()
    owner_of = {r["key"]: n for n, r in named.items()}
    for row in rows:
        tiers = tiers_of(row, graded.get(row["key"]))
        if row["key"] in owner_of:
            tiers = tiers + ["OWNER"]
        if tiers:
            entries.append(entry_of(row, tiers, graded.get(row["key"]), owner_of.get(row["key"])))
            seen.add(row["key"])
    counts = {tier: sum(1 for e in entries if tier in e["tiers"]) for tier in
              ("PROVEN", "SMALL_EDGE", "CORRECTED", "DEV_POSITIVE", "DEV_POSITIVE_WINDOWS_NOT_STORED", "LIVE", "OWNER")}
    counts["on_the_list"] = len(entries)
    counts["rules_behind_the_rows"] = len({e["rule"] for e in entries})
    counts["rules_by_tier"] = {tier: len({e["rule"] for e in entries if tier in e["tiers"]}) for tier in
                               ("SMALL_EDGE", "CORRECTED", "DEV_POSITIVE", "DEV_POSITIVE_WINDOWS_NOT_STORED", "LIVE", "OWNER")}
    counts["owner_rows_named"] = len(OWNER_ROWS)
    counts["owner_rows_found"] = len(named)
    for e in entries:
        if e.get("owner_row"):
            e["owner_row_lines_examined"] = lines_seen.get(e["owner_row"])
    outcomes: dict[str, int] = {}
    for e in entries:
        if "OWNER" in e["tiers"]:
            outcomes[e["conclusion"]] = outcomes.get(e["conclusion"], 0) + 1
    counts["owner_rows_by_conclusion"] = outcomes
    return {"id": "T-4333-qualified-list", "ticket": "T-4333", "registered": "2026-11-21", "label": LABEL,
            "owner_words": ("the whole point of all backtests is to FIND the edge; run the qualified list of ideas / strategies / rules one final time against "
                            "the only data we hold with real option-chain / price detail (21 Nov 2026)"),
            "source": {"works_payload": "backtest/works/latest.json built on the 19 Nov 2026 backup copy of the replay data", "sha256": source_sha,
                       "windows": {"first": FIRST_WINDOW, "later": LATER_WINDOW}, "holdout": "never read (pinned from 30 Apr 2024)"},
            "selection": {"PROVEN": "the library's grade", "SMALL_EDGE": "the library's grade", "CORRECTED": "passes the whole-search correction",
                          "DEV_POSITIVE": "net mean above zero, clustered t of 2 or more, positive mean in both windows", "LIVE": "every live idea type of the works list",
                          "OWNER": "the owner's named rows, each studied to a conclusion"},
            "caveats": ["The later window (2022 to April 2024) lies INSIDE the development span: a My strategy tuned on all years (its own evidence line says so) "
                        "was fitted on it too, so a positive later window is not an out-of-sample confirmation; the holdout from 30 Apr 2024 is unread.",
                        "A rule with several lines (RSI retunes, opening-range variants) lists its lines as rows; the counts say rows and rules apart.",
                        "A live idea type is listed for comparison; its modelled figures are an upper bound, recorded prices lose more per trade."],
            "counts": counts, "entries": entries,
            "frozen": "this file is committed before the final run; a line added or dropped afterwards is a new pre-registration and its tries are counted"}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("action", choices=["build"])
    p.add_argument("--works", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--neighbours", help="the late-day neighbours re-run result (its tier replaces the stored grade of MY_LATE_DAY_INDEX_CALLS)")
    a = p.parse_args(argv)
    raw = Path(a.works).read_bytes()
    works = json.loads(raw)
    graded = {}
    if a.neighbours:
        res = json.loads(Path(a.neighbours).read_text(encoding="utf-8"))
        graded["MY_LATE_DAY_INDEX_CALLS|signal"] = res["tier"]["tier"]
    out = build(works, graded=graded, source_sha=hashlib.sha256(raw).hexdigest())
    Path(a.out).write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out["counts"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
