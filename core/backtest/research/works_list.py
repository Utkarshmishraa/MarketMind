"""T-4333 stage 1 (owner 21 Nov 2026: "show what is working on our strategies pages first"): ONE ranked, honest list of every stored
strategy result. RESEARCH / PAPER / SIMULATED only: nothing here certifies, approves, sizes, alerts or places anything, and no grade is
changed (the grade words are the library's own: ``research_rules.tier_of`` for a rule line, the families tab's grader for a live
idea type, added by the ideas service).

Sources, all stored results under the replay data root (read only; a missing source is said in ``sources``, never an empty list):
  * the live idea types (INTRADAY_44EMA_PULLBACK, the TRIAL_* paper trials, BREAKOUT / PULLBACK): ``backtest/trades.jsonl``, one row per
    (family, side, price layer). R is net rupees over the rupees risked to the stop at entry (``backtest.core.sizing.trade_r``).
    Development = sessions before the research development end; a family registered as a forward trial (its preregistration file) is
    confirmed on the sessions after that registration day, and every family on its recorded-price (REAL_OPTION) record.
  * the nightly research rule library: ``backtest/research_rules/latest.json`` (n, net mean after costs, t, halves, grade, forward record,
    the whole-search correction) and each rule's daily development series (``dev/<rule>.json``). A line keeps no stop, so its R figures are
    in units of its own average losing day (``unit`` says so) and its confirmation is its forward record after its registration day.

Positive = net mean after costs above zero. Confirmed = a forward / recorded-price record of at least ``CONFIRM_MIN`` results with a
positive net mean (a later span of the same development data is shown beside it and never counts). Corrected = the library's whole-search
correction (Hansen SPA / White reality check max-t over every try, Benjamini-Yekutieli across families): a line passes when its evidence
tier is above RESEARCH. The order is: passes every check, passes the correction and is confirming, positive on a confirming record
(promising), positive in development only, no edge so far. Counts are exact and no row is relabelled to reach a number.

    python -m backtest.research.works_list build [--root <data root>] [--out <file>]
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import numpy as np

from backtest.research import edge_risk as er, edge_search

SCHEMA = "works/1"
OUT = Path("backtest") / "works" / "latest.json"
LABEL = ("RESEARCH / PAPER / SIMULATED · NOT CERTIFIED. Stored results of the nightly backtest, its research rule library and the paper "
         "trials, net of costs. Nothing here approves, sizes or places a trade.")
SIGNIFICANT_T = 2.0               # the library's own bar for a small edge (research_rules.EDGE_T)
CONFIRM_MIN = 30                  # results a forward / recorded-price record needs before it counts as a confirmation
LATER_FROM = "2022-01-01"         # the repo's own out-of-sample cut inside development (index_study_common OOS_FROM)
DEFAULT_DEV_END = "2024-04-25"
CONTROL = "CONTROL_"
TIERS = (("PASSES", "Passes every check"),
         ("CORRECTED", "Passes the multiple-testing correction, confirming now"),
         ("PROMISING", "Promising: positive in development and on a confirming record"),
         ("DEV_ONLY", "Positive in development (t of 2 or more), not confirmed yet"),
         ("WITHIN_CHANCE", "Positive in development but within chance (t below 2)"),
         ("NO_EDGE", "No edge found so far"))
VEHICLES = {"futures": "Futures round trip on cash bars (proxy)", "delivery": "Shares bought and held (delivery costs)",
            "option": "Option bought, charged on its own premiums"}
FRAMES = {"5minute": "5-minute bars", "day": "daily bars", "15minute": "15-minute bars", "minute": "1-minute bars"}
CLUSTER_NOTE = ("Several lines of one rule are variants of the same idea: they are counted as lines, and the rule count is shown "
                "beside it. A rule line chosen from a search carries every try the repo counted.")


# ------------------------------------------------------------------------------------------------- reading

def _open(path: Path):
    p = Path(path)
    if p.is_file():
        return open(p, "rt", encoding="utf-8")
    gz = Path(str(p) + ".gz")
    if gz.is_file():
        return gzip.open(gz, "rt", encoding="utf-8")
    raise FileNotFoundError(str(p))


def read_json(path: Path) -> Any:
    with _open(path) as handle:
        return json.load(handle)


def read_jsonl(path: Path) -> Iterable[dict]:
    with _open(path) as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def _config_risk_fraction() -> float:
    from config_cache import parse_yaml
    path = Path(__file__).resolve().parents[2] / "config" / "paper_capital.yaml"
    block = (parse_yaml(path.read_bytes(), str(path)) or {}).get("paper_capital") or {}
    return float(block.get("risk_per_trade_pct", 0.5)) / 100.0


def _registered_days() -> dict[str, str]:
    """family -> the day its forward paper trial was written (its preregistration file's ``written``), the first day after which a
    result is forward."""
    out: dict[str, str] = {}
    for path in sorted((Path(__file__).resolve().parents[1] / "studies").glob("*forward_trial_preregistration.json")):
        body = json.loads(path.read_text(encoding="utf-8"))
        if body.get("family") and str(body.get("written") or "")[:10]:
            out[str(body["family"])] = str(body["written"])[:10]
    return out


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def clustered_t(values: list[float], groups: list[str]) -> float | None:
    """t of the mean with whole groups (sessions) as the unit: se^2 = sum_g (S_g - m n_g)^2 / N^2."""
    n = len(values)
    if n < 3 or len(set(groups)) < 2:
        return None
    m = sum(values) / n
    sums: dict[str, float] = defaultdict(float)
    counts: dict[str, int] = defaultdict(int)
    for v, g in zip(values, groups):
        sums[g] += v
        counts[g] += 1
    se2 = sum((sums[g] - m * counts[g]) ** 2 for g in sums) / (n * n)
    return m / math.sqrt(se2) if se2 > 0 else None


# ------------------------------------------------------------------------------------------------- what "no edge" means (display only)

CHECK_WORDS = {"not BH q<=0.1": "the false-discovery check over the whole search", "not both halves>0": "one half of its years loses money",
               "not most neighbours>0": "its neighbouring settings do not agree", "not t>=2": "the result is within chance",
               "not n>=30": "fewer than 30 trades", "not mean>0": "it loses money"}
STATE_WORDS = {"GRADED": "Graded by the library", "LOSES": "Tested: loses money", "CHANCE": "Tested: positive but within chance",
               "HELD_ONE": "Positive, held back by one check", "HELD_MANY": "Positive, held back by more than one check", "TOO_FEW": "Too few trades yet",
               "NO_NEIGHBOURS": "Cannot be graded: no neighbour readings declared", "NOT_SCORED": "Not scored yet", "NOT_JUDGED": "Not judged by the library"}


def state_of(grade: str | None, mean: float | None, n: int | None, reasons: list[str], neighbours_positive: str | None) -> dict:
    """The one library word NO EDGE split into what it means, from the line's own stored figures and reasons (the grade itself is never touched):
    loses money / positive within chance / positive and held back by one named check / too few trades / cannot be graded without neighbour readings /
    not scored yet. A graded line (SMALL EDGE, PROVEN) keeps its grade word."""
    if grade in ("PROVEN", "SMALL EDGE"):
        return {"code": "GRADED", "words": STATE_WORDS["GRADED"], "checks": []}
    if grade == "NOT SCORED YET":
        return {"code": "NOT_SCORED", "words": STATE_WORDS["NOT_SCORED"], "checks": []}
    if n is None or n < 30:
        return {"code": "TOO_FEW", "words": STATE_WORDS["TOO_FEW"], "checks": []}
    if mean is None or mean <= 0 or "not mean>0" in reasons:
        return {"code": "LOSES", "words": STATE_WORDS["LOSES"], "checks": []}
    if "not t>=2" in reasons:
        return {"code": "CHANCE", "words": STATE_WORDS["CHANCE"], "checks": []}
    left = [r for r in reasons if r in CHECK_WORDS]
    named = [CHECK_WORDS[r] for r in left]
    if left == ["not most neighbours>0"] and str(neighbours_positive or "").startswith("0/0"):
        return {"code": "NO_NEIGHBOURS", "words": STATE_WORDS["NO_NEIGHBOURS"], "checks": named}
    if len(left) == 1:
        return {"code": "HELD_ONE", "words": f"{STATE_WORDS['HELD_ONE']}: {named[0]}", "checks": named}
    return {"code": "HELD_MANY", "words": STATE_WORDS["HELD_MANY"] + (": " + "; ".join(named) if named else ""), "checks": named}


# ------------------------------------------------------------------------------------------------- rows

def _row(kind: str, key: str, name: str, **extra) -> dict:
    return {"key": key, "kind": kind, "name": name, **extra}


def _risk(r: list[float], *, unit: str, net_rupees: list[float] | None, groups: list[str] | None, fraction: float, full: bool,
          seed_key: str) -> dict:
    x = [v for v in r if v is not None]
    if not full:   # a result with no positive mean: the record figures only (no Monte Carlo of a losing record)
        rec = er.r_record(x)
        return {"state": "OK" if len(x) >= er.MIN_TRADES else "TOO_FEW_TRADES", "unit": unit, **{k: rec[k] for k in rec if k != "unit"},
                **er.curve_fits(x, net_rupees), "label": er.LABEL, "detail": "record figures only: the mean is not positive"}
    from backtest.quant.rng import keyed_seed
    return er.risk_block(x, unit=unit, net_rupees=net_rupees, groups=groups, risk_fraction=fraction, seed=keyed_seed(er.SEED, seed_key))


def family_rows(root: Path, dev_end: str, fraction: float) -> tuple[list[dict], dict]:
    """One row per (idea type, side, price layer) of the stored backtest trades."""
    from backtest.core import sizing
    trades = list(read_jsonl(Path(root) / "backtest" / "trades.jsonl"))
    registered = _registered_days()
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for t in trades:
        if t.get("family") and t.get("net_rupees") is not None:
            groups[(t["family"], t.get("side"), t.get("layer"))].append(t)

    def pick(rows: list[dict]) -> list[dict]:
        """One price interval per group: the 5-minute rows where both exist (the two intervals replay the same signals)."""
        by: dict[str, list[dict]] = defaultdict(list)
        for t in rows:
            by[str(t.get("interval"))].append(t)
        return by.get("5minute") or max(by.values(), key=len)

    out = []
    for (family, side, layer), rows in sorted(groups.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]), str(kv[0][2]))):
        if layer == "REAL_OPTION":
            continue   # joined below as the confirming record of the same family and side
        rows = sorted(pick(rows), key=lambda t: (str(t.get("session")), str(t.get("entry_at")), str(t.get("symbol"))))
        reg = registered.get(family)
        dev = [t for t in rows if str(t["session"]) <= dev_end]
        later = [t for t in rows if str(t["session"]) > dev_end]
        fwd_model = [t for t in rows if reg and str(t["session"]) > reg]
        real_all = groups.get((family, side, "REAL_OPTION")) or []
        real = sorted(pick(real_all), key=lambda t: (str(t.get("session")), str(t.get("entry_at")))) if real_all else []
        # the confirming record: recorded option prices where there are any, else the paper trial's own forward modelled sessions
        confirm_rows, basis = (real, "recorded option prices since the paper record began") if real else (fwd_model, "forward paper sessions after the trial was registered")
        out.append(_family_row(family, side, layer, dev, later, confirm_rows, basis, reg, fraction, sizing))
    return out, {"trades_file": len(trades), "registered": registered}


def _family_row(family, side, layer, dev, later, confirm, basis, registered, fraction, sizing) -> dict:
    def figures(rows: list[dict]) -> dict:
        rs = [sizing.trade_r(t) for t in rows]
        ok = [(r, t) for r, t in zip(rs, rows) if r is not None]
        nets = [float(t["net_rupees"]) for t in rows]
        n = len(rows)
        mean = sum(nets) / n if n else None
        return {"n": n, "mean_net_rupees": mean, "win_pct": (100.0 * sum(1 for v in nets if v > 0) / n) if n else None,
                "mean_r": (sum(r for r, _ in ok) / len(ok)) if ok else None,
                "t": clustered_t(nets, [str(t["session"]) for t in rows]) if n else None,
                "from": rows[0]["session"] if rows else None, "to": rows[-1]["session"] if rows else None}

    d, lt, c = figures(dev), figures(later), figures(confirm)
    pool = dev if dev else later   # a type with no development record (stock families since Oct 2025) is read on what it has
    rs = [sizing.trade_r(t) for t in pool]
    keep = [(r, t) for r, t in zip(rs, pool) if r is not None]
    r_list, nets = [r for r, _ in keep], [float(t["net_rupees"]) for _, t in keep]
    dev_positive = bool(dev) and (d["mean_net_rupees"] or 0) > 0 and (d["t"] is None or d["t"] > 0)
    risk = _risk(r_list, unit=er.UNIT_R, net_rupees=nets, groups=[str(t["session"]) for _, t in keep], fraction=fraction,
                 full=dev_positive, seed_key=f"{family}|{side}|{layer}")
    state = _confirm_state(c)
    modelled = layer == "MODELLED"
    vehicle = ("Option bought, modelled prices (an upper bound: recorded prices lose more per trade)" if modelled
               else "Shares, cash market")
    return _row("LIVE_FAMILY", f"{family}|{side}|{layer}", f"{family} {side}", family=family, side=side, layer=layer, universe="F&O stocks and indexes" if modelled else "F&O stocks",
                vehicle=vehicle, frame="5-minute bars" if modelled else "15-minute bars",
                development={"basis": "modelled trades up to the research development end" if dev else "no development record: this type has only recent sessions",
                             **d, "net_positive": dev_positive, "unit": "rupees per lot, one trade"},
                later_window={"basis": "modelled sessions after the development end, as the nightly page already shows them (not used to rank)", **lt},
                confirmation={"state": state, "basis": basis if confirm else "no recorded-price or forward record yet", **c, "min_results": CONFIRM_MIN,
                              "registered": registered},
                correction={"state": "NOT_RUN", "words": "a live idea type is judged by the nightly gate's own certification, not by the rule library's whole-search correction"},
                grade=None, trials=None, risk=risk, state=_family_state(dev, dev_positive, d, lt))


def _family_state(dev: list, dev_positive: bool, d: dict, lt: dict) -> dict:
    """A live idea type's state in plain words (it is graded by the families tab, not the rule library)."""
    mean = d["mean_net_rupees"] if dev else lt["mean_net_rupees"]
    n = d["n"] if dev else lt["n"]
    if not n:
        return {"code": "TOO_FEW", "words": STATE_WORDS["TOO_FEW"], "checks": []}
    if (mean or 0) <= 0:
        return {"code": "LOSES", "words": STATE_WORDS["LOSES"], "checks": []}
    return {"code": "NOT_JUDGED", "words": "Positive on modelled prices: the live gate has not certified it", "checks": []}


def _confirm_state(c: dict) -> str:
    n, mean = c.get("n") or 0, c.get("mean_net_rupees", c.get("mean"))
    if n >= CONFIRM_MIN:
        return "POSITIVE" if (mean or 0) > 0 else "NEGATIVE"
    return "WAITING" if n else "NONE"


def _series_figures(series: dict[str, float]) -> dict:
    """Mean and clustered t over day values of one window of a daily development series."""
    vals = list(series.values())
    n = len(vals)
    if n < 3:
        return {"days": n, "mean": (sum(vals) / n) if n else None, "t": None}
    m = sum(vals) / n
    sd = math.sqrt(sum((v - m) ** 2 for v in vals) / (n - 1))
    return {"days": n, "mean": m, "t": (m / (sd / math.sqrt(n))) if sd > 0 else None}


def rule_rows(root: Path, fraction: float) -> tuple[list[dict], dict]:
    """One row per scored line of the nightly research rule library."""
    latest = read_json(Path(root) / "backtest" / "research_rules" / "latest.json")
    corr = latest.get("search_correction") or {}
    critical = corr.get("critical_t")
    dev_dir = Path(root) / "backtest" / "research_rules" / "dev"
    out = []
    unscored = 0
    series_missing = []
    for rule in latest.get("rules") or []:
        name = str(rule.get("name") or "")
        if name.startswith(CONTROL):
            continue
        try:
            series_all = read_json(dev_dir / f"{name}.json").get("series") or {}
        except (FileNotFoundError, ValueError):
            series_all = {}
        for line, tier in (rule.get("tiers") or {}).items():
            if tier.get("tier") == "NOT SCORED YET":
                unscored += 1
                continue
            out.append(_rule_row(rule, line, tier, series_all.get(f"{line}\tprimary") or {}, critical, fraction, latest))
    return out, {"rules_scored": len({r["rule"] for r in out}), "lines_not_scored_yet": unscored, "series_missing": series_missing,
                 "critical_t": critical, "tries_counted": latest.get("tries_counted"), "session": latest.get("session"),
                 "built_at": latest.get("built_at"), "fdr": corr.get("fdr"), "lines_registered": (latest.get("coverage") or {}).get("lines_registered"),
                 "development_span": (latest.get("development") or {}).get("span")}


def _rule_row(rule: dict, line: str, tier: dict, series: dict, critical, fraction: float, latest: dict) -> dict:
    p = tier.get("primary") or {}
    fwd = tier.get("forward") or {}
    days = sorted(series)
    sel = _series_figures({d: series[d] for d in days if d < LATER_FROM})
    late = _series_figures({d: series[d] for d in days if d >= LATER_FROM})
    dev_mean = _num(p.get("mean"))
    t_dev = _num(p.get("t") if p.get("t") is not None else p.get("t_cluster"))   # the library's graded t (Newey-West on the daily net series)
    positive = dev_mean is not None and dev_mean > 0 and (t_dev is None or t_dev > 0)
    values = [series[d] for d in days]
    scaled, unit = er.to_loss_units(values)
    fwd_n = int(fwd.get("n") or 0)
    fwd_mean = _num(fwd.get("mean"))
    state = "NONE" if not fwd_n else ("WAITING" if fwd_n < CONFIRM_MIN else ("POSITIVE" if (fwd_mean or 0) > 0 else "NEGATIVE"))
    ev = tier.get("evidence_tier")
    passes = ev is not None and ev != "RESEARCH"
    risk = _risk(list(scaled), unit=unit, net_rupees=None, groups=None, fraction=fraction, full=positive and unit == er.UNIT_LOSS,
                 seed_key=f"{rule['name']}|{line}") if len(values) else {"state": "TOO_FEW_TRADES", "unit": unit, "label": er.LABEL}
    if risk.get("state") == "OK":
        risk["unit_words"] = ("units of this line's average losing signal day: the library keeps no stop for a line, so this is not an R "
                              "of its own stop")
    return _row("RULE_LINE", f"{rule['name']}|{line}", str(rule.get("title") or rule["name"]), rule=rule["name"], line=line.replace("|", " · "),
                universe=", ".join(rule.get("universe") or []) if isinstance(rule.get("universe"), list) else str(rule.get("universe")),
                vehicle=VEHICLES.get(rule.get("costs"), str(rule.get("costs"))), frame=FRAMES.get(rule.get("timeframe"), str(rule.get("timeframe"))),
                side=str(rule.get("sides")), registered=rule.get("registered"),
                development={"basis": "development sessions (holdout never read)", "n": p.get("n"), "mean_net_pct": dev_mean, "t": t_dev, "t_cluster": _num(p.get("t_cluster")),
                             "win_pct": _num(p.get("win_pct")), "net_positive": positive, "unit": "% of entry per trade, after costs",
                             "gross_pct": _num(p.get("gross_mean")), "cost_pct": _num(p.get("cost_mean")), "days": p.get("days"),
                             "selection_window": {"to": "2021-12-31", **sel}, "later_window": {"from": LATER_FROM, **late}},
                confirmation={"state": state, "basis": "forward record after the rule was registered", "n": fwd_n, "mean_net_pct": fwd_mean,
                              "win_pct": _num(fwd.get("win_pct")), "t": _num(fwd.get("t_cluster") or fwd.get("t")), "min_results": CONFIRM_MIN},
                correction={"state": "PASSES" if passes else "FAILS", "evidence_tier": ev, "t": _num(tier.get("spa_t")), "critical_t": critical,
                            "by_q": _num(tier.get("by_q")), "words": "; ".join(tier.get("evidence_reasons") or []) or None},
                grade=tier.get("tier"), grade_reasons=list(tier.get("reasons") or []), neighbours_positive=tier.get("neighbours_positive"),
                state=state_of(tier.get("tier"), dev_mean, p.get("n"), list(tier.get("reasons") or []), tier.get("neighbours_positive")),
                trials=tier.get("dsr_trials"), risk=risk)


# ------------------------------------------------------------------------------------------------- ranking

def classify(row: dict) -> str:
    dev = row.get("development") or {}
    conf = (row.get("confirmation") or {}).get("state")
    corrected = (row.get("correction") or {}).get("state") == "PASSES"
    if not dev.get("net_positive"):
        return "NO_EDGE"
    if corrected and conf == "POSITIVE":
        return "PASSES"
    if corrected and conf != "NEGATIVE":
        return "CORRECTED"
    if (dev.get("t") or 0) < SIGNIFICANT_T:
        return "WITHIN_CHANCE"
    return "PROMISING" if conf == "POSITIVE" else "DEV_ONLY"


def _strength(row: dict) -> float:
    t = (row.get("development") or {}).get("t")
    return float(t) if t is not None else -99.0


def rank(rows: list[dict]) -> list[dict]:
    order = {code: i for i, (code, _) in enumerate(TIERS)}
    for row in rows:
        row["tier"] = classify(row)
    rows.sort(key=lambda r: (order[r["tier"]], -_strength(r), r["key"]))
    for i, row in enumerate(rows, 1):
        row["rank"] = i
    return rows


def counts(rows: list[dict], meta: dict) -> dict:
    """Exact counts, in the owner's words: positive in development, confirmed, passing the correction, and each tier."""
    by = {code: sum(1 for r in rows if r["tier"] == code) for code, _ in TIERS}
    pos = [r for r in rows if (r.get("development") or {}).get("net_positive")]
    return {"results": len(rows), "rules": len({r.get("rule") or r["key"] for r in rows}),
            "positive_in_development": len(pos), "positive_with_t_2_or_more": sum(1 for r in pos if (r["development"].get("t") or 0) >= SIGNIFICANT_T), "confirmed_positive": sum(1 for r in pos if r["confirmation"]["state"] == "POSITIVE"),
            "passes_correction": sum(1 for r in pos if r["correction"]["state"] == "PASSES"),
            "passes_correction_and_confirmed": by["PASSES"], "tiers": by,
            "grades": {g: sum(1 for r in rows if r.get("grade") == g) for g in sorted({str(r.get("grade")) for r in rows if r.get("grade")})},
            "states": dict(sorted(Counter(r["state"]["code"] for r in rows if r.get("state")).items())),
            "held_back": {"only_neighbours_missing": sum(1 for r in pos if r.get("state", {}).get("code") == "NO_NEIGHBOURS"),
                          "one_check": sum(1 for r in pos if r.get("state", {}).get("code") == "HELD_ONE"),
                          "only_false_discovery_check": sum(1 for r in pos if r.get("state", {}).get("code") == "HELD_ONE"
                                                            and r["state"]["checks"] == [CHECK_WORDS["not BH q<=0.1"]])},
            "lines_not_scored_yet": meta.get("lines_not_scored_yet"), "lines_registered": meta.get("lines_registered")}


def build(root: Path, *, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    fraction = _config_risk_fraction()
    sources: dict[str, Any] = {}
    rows: list[dict] = []
    meta: dict = {}
    try:
        rules, meta = rule_rows(root, fraction)
        rows += rules
        sources["research_rules"] = {"state": "OK", **meta}
    except FileNotFoundError as exc:
        sources["research_rules"] = {"state": "UNAVAILABLE", "reason": f"the research rule library is not stored yet ({exc.filename or exc})"}
    span = meta.get("development_span") or [None, DEFAULT_DEV_END]
    dev_end = span[1] or DEFAULT_DEV_END
    try:
        fam, info = family_rows(root, dev_end, fraction)
        rows += fam
        sources["families"] = {"state": "OK", "trades": info["trades_file"], "registered_trials": info["registered"], "development_end": dev_end}
    except FileNotFoundError as exc:
        sources["families"] = {"state": "UNAVAILABLE", "reason": f"the backtest trades file is not stored yet ({exc.filename or exc})"}
    rank(rows)
    return {"schema": SCHEMA, "label": LABEL, "built_at": now.isoformat(timespec="seconds"), "state": "OK" if rows else "UNAVAILABLE",
            "risk_fraction": fraction, "risk_basis": f"fixed risk of {fraction * 100:g} % of equity per 1 R (config/paper_capital.yaml); "
            f"{er.PATHS} seeded paths of {er.HORIZON_TRADES} trades; ruin = equity at or below {er.RUIN_FLOOR * 100:g} % of the start at any time (UNCALIBRATED)",
            "confirm_min": CONFIRM_MIN, "tiers": [{"code": c, "words": w} for c, w in TIERS], "counts": counts(rows, meta), "sources": sources,
            "note": CLUSTER_NOTE, "rows": rows, "edge_search": edge_search.read()}


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry; build() carries the logic
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=["build"])
    ap.add_argument("--root", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args(argv)
    from backtest.tools.forward_paper_trial import default_root
    root = a.root or default_root()
    body = build(root)
    out = a.out or (Path(root) / OUT)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(body, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    print(json.dumps(body["counts"], indent=1))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
