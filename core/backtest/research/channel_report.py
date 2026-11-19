"""The tables of the channel study, from the pickled run (``channel_study run``). RESEARCH, SIMULATED, UNCALIBRATED.

    python -m backtest.research.channel_report --run <dir with raw_results.pkl> --audit <audit dir> [--db <fo_eod.sqlite3>]
                                                 [--trades <backtest trades.jsonl.gz>]

Writes ``10_rule_plan_table.json`` (every registered (rule, plan) cell, development and out of sample), ``11_underlying.json``
(what the underlying did after each rule's signal, recorded prices only), ``12_plan_effects.json`` (paired plan features),
``13_conditions.json`` (slices), ``14_channel_ideas.json`` (the channel's own ideas on our bars), ``15_model_checks.json``
(REAL_OPTION and NSE daily rows against the modelled premium) and ``16_overlay.json`` (our families against the channel's
ideas) into the run folder. Every table says what N it was measured on; a cell below the minimum has no verdict.
"""
from __future__ import annotations

import argparse
import json
import pickle
import re
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np

from backtest.research import channel_audit as au
from backtest.research import channel_stats as cs
from backtest.research.channel_rules import open_minute

REF_PLANS = ("S25_CHAN_BOOK50_EOD", "S25_CHAN_NOBOOK_EOD", "S25_NOTARGET_EOD", "S25_NOTARGET_H45", "S15_TIGHT_BOOK50_H45",
             "LADDER_NIFTY_RUNNER", "LADDER_STOCK_OPTION_RUNNER")
RULES = ("A", "B", "C", "D", "E", "CT", "CR")
HORIZONS = ("15m", "30m", "60m", "120m", "close")


def after_open(run) -> np.ndarray:
    """Each signal's decision, in minutes after the open (shared.session's regular open)."""
    return run.col["decision_min"].astype(float) - open_minute(date(2026, 10, 26))


class Run:
    """The flattened run: one row per rule signal, a result matrix over the registered plans."""

    def __init__(self, path: Path):
        d = pickle.load(open(Path(path) / "raw_results.pkl", "rb"))
        self.plans, self.split, self.label = d["plans"], d["split"], d["label"]
        self.results = d["results"]
        self.rows = [r for res in self.results for r in res.get("rules", [])]
        n, p = len(self.rows), len(self.plans)
        self.R, self.NET, self.RET = (np.full((n, p), np.nan) for _ in range(3))
        self.RES = np.empty((n, p), dtype=object)
        for i, r in enumerate(self.rows):
            for j, name in enumerate(self.plans):
                x = r["res"][name]
                self.R[i, j] = np.nan if x[0] is None else x[0]
                self.NET[i, j] = np.nan if x[1] is None else x[1]
                self.RET[i, j] = np.nan if x[2] is None else x[2]
                self.RES[i, j] = x[3]
        meta = [r["meta"] for r in self.rows]
        keys = ("rule", "underlying", "is_index", "session", "side", "decision_min", "dte", "otm_pct", "iv0", "vix_prev", "gap_pct",
                "prev_range_pct", "expiry_today", "trend_day", "day_dir_aligned", "premium0", "lot", "half_spread")
        self.col = {k: np.array([m.get(k) for m in meta]) for k in keys}
        for h in HORIZONS:
            self.col[f"u_ret_{h}"] = np.array([m.get(f"u_ret_{h}", np.nan) for m in meta], dtype=float)
        for k in ("u_mfe_pct", "u_mae_pct"):
            self.col[k] = np.array([m.get(k, np.nan) for m in meta], dtype=float)
        # memory: the per-plan result tuples now live in the matrices; keep only what the REAL_OPTION pairing reads
        keep = ("S25_CHAN_BOOK50_EOD", "S25_NOTARGET_EOD", "S25_CHAN_NOBOOK_EOD", "LADDER_NIFTY_RUNNER", "LADDER_STOCK_OPTION_RUNNER",
                "S15_TIGHT_BOOK50_H45")
        self.rows = [{"meta": r["meta"], "real": r.get("real"), "res": {p: r["res"][p] for p in keep}} for r in self.rows]
        self.results = None
        self.col["session"] = self.col["session"].astype(int)
        self.col["order"] = self.col["session"] * 2000 + self.col["decision_min"].astype(int)
        self.insample = self.col["session"] < self.split
        self.index_of = {name: j for j, name in enumerate(self.plans)}

    def cell(self, mask: np.ndarray, plan: str, boot: bool = True) -> dict:
        j = self.index_of[plan]
        return cs.cell(self.R[mask, j], self.NET[mask, j], self.RET[mask, j], self.col["session"][mask], self.col["order"][mask], boot)


# ------------------------------------------------------------------------------------------------------ table 1

def rule_plan_table(run: Run) -> dict:
    """Every registered (rule, plan): development and out-of-sample cells, the development deflated Sharpe against all
    registered trials, and the grade."""
    cells: dict = {}
    for rule in RULES:
        m = run.col["rule"] == rule
        for plan in run.plans:
            cells[(rule, plan)] = {"IS": run.cell(m & run.insample, plan), "OOS": run.cell(m & ~run.insample, plan)}
    trials = len(cells)
    var = cs.sharpe_variance([c["IS"] for c in cells.values()])
    out = {"label": run.label, "trials": trials, "sharpe_variance_IS": round(var, 6), "min_trades": cs.MIN_TRADES,
           "min_sessions": cs.MIN_SESSIONS, "cells": {}}
    for (rule, plan), c in cells.items():
        d = cs.dsr(c["IS"], trials, var)
        out["cells"][f"{rule}|{plan}"] = {"IS": cs.strip(c["IS"]), "OOS": cs.strip(c["OOS"]),
                                          "dsr_IS": {k: d.get(k) for k in ("state", "dsr", "sharpe", "sr0", "grade", "trials")},
                                          "grade": cs.grade(c["IS"], c["OOS"], d)}
    grades = defaultdict(int)
    for v in out["cells"].values():
        grades[v["grade"]] += 1
    out["grade_counts"] = dict(grades)
    return out


def ranked(table: dict, rule: str, top: int = 6) -> dict:
    """The best and worst plans of a rule by development mean R, with their out-of-sample cells."""
    rows = [(k.split("|")[1], v) for k, v in table["cells"].items() if k.startswith(rule + "|") and v["IS"].get("trades")]
    rows.sort(key=lambda kv: -(kv[1]["IS"].get("mean_r") or -9))
    pick = lambda it: [{"plan": p, "IS": v["IS"], "OOS": v["OOS"], "grade": v["grade"]} for p, v in it]
    return {"best_IS": pick(rows[:top]), "worst_IS": pick(rows[-3:])}


# ------------------------------------------------------------------------------------------- the underlying alone

def _cluster_diff(a: np.ndarray, sa: np.ndarray, b: np.ndarray, sb: np.ndarray, reps: int = 2000, seed: int = cs.BOOT_SEED) -> dict:
    """mean(a) - mean(b) with a session-clustered bootstrap over the union of sessions (a's and b's trades of one session
    stay together)."""
    ids = np.union1d(sa, sb)
    pos = {s: i for i, s in enumerate(ids)}
    def sums(v, s):
        idx = np.array([pos[x] for x in s])
        return np.bincount(idx, weights=v, minlength=len(ids)), np.bincount(idx, minlength=len(ids)).astype(float)
    sum_a, n_a = sums(a, sa)
    sum_b, n_b = sums(b, sb)
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, len(ids), size=(reps, len(ids)))
    diff = sum_a[pick].sum(1) / np.maximum(n_a[pick].sum(1), 1) - sum_b[pick].sum(1) / np.maximum(n_b[pick].sum(1), 1)
    lo, hi = np.quantile(diff, [0.025, 0.975])
    return {"diff": round(float(a.mean() - b.mean()), 4), "lo": round(float(lo), 4), "hi": round(float(hi), 4)}


def underlying_table(run: Run) -> dict:
    """What the underlying did after each rule's signal (recorded prices, the signal's direction), development and out of
    sample, and the excess over the coin control CR on the same horizon with a clustered interval."""
    out = {"label": "RECORDED underlying prices (no option model), percent from the entry minute's open, in the signal's direction; "
                    "excess = rule minus the coin-flip control at 09:45 (CR)", "rules": {}}
    cr_mask = run.col["rule"] == "CR"
    for rule in RULES:
        blk = {}
        for win, w in (("IS", run.insample), ("OOS", ~run.insample)):
            m = (run.col["rule"] == rule) & w
            row = {"signals": int(m.sum()), "sessions": int(len(np.unique(run.col["session"][m])))}
            for h in HORIZONS:
                v = run.col[f"u_ret_{h}"]
                x = v[m]
                x = x[np.isfinite(x)]
                row[h] = {"mean": round(float(x.mean()), 4) if len(x) else None, "positive": round(float((x > 0).mean()), 4) if len(x) else None}
                if rule != "CR" and len(x) > 30:
                    mc = cr_mask & w
                    y = v[mc]
                    ok = np.isfinite(v)
                    row[h]["excess_vs_CR"] = _cluster_diff(v[m & ok], run.col["session"][m & ok], y[np.isfinite(y)],
                                                           run.col["session"][mc][np.isfinite(y)])
            for k in ("u_mfe_pct", "u_mae_pct"):
                x = run.col[k][m]
                row[k] = round(float(np.nanmean(x)), 4) if len(x) else None
            row["sufficient"] = bool(row["signals"] >= cs.MIN_TRADES and row["sessions"] >= cs.MIN_SESSIONS)
            blk[win] = row
        out["rules"][rule] = blk
    return out


# ------------------------------------------------------------------------------------------------- plan features

PLAN_RE = re.compile(r"^S(\d+)_(TIGHT|CHAN|WIDE)_(BOOK50|NOBOOK)_(H45|EOD)$")
NOTARGET_RE = re.compile(r"^S(\d+)_NOTARGET_(H45|EOD)$")


def parse_plan(name: str) -> dict | None:
    m = PLAN_RE.match(name)
    if m:
        return {"stop": int(m[1]), "ladder": m[2], "part": m[3], "exit": m[4]}
    m = NOTARGET_RE.match(name)
    return {"stop": int(m[1]), "ladder": "NONE", "part": "NONE", "exit": m[2]} if m else None


def feature_delta(run: Run, mask: np.ndarray, feature: str, a, b) -> dict:
    """The paired effect of a plan feature on the SAME signals: for every pair of registered plans that differ only in
    ``feature`` (value ``a`` against ``b``), the per-signal difference in R; averaged over the pairs per signal, then the
    session-clustered bootstrap of the mean."""
    parsed = {n: parse_plan(n) for n in run.plans}
    pairs = []
    for n1, f1 in parsed.items():
        if not f1 or f1[feature] != a:
            continue
        key = {k: v for k, v in f1.items() if k != feature}
        for n2, f2 in parsed.items():
            if f2 and f2[feature] == b and {k: v for k, v in f2.items() if k != feature} == key:
                pairs.append((n1, n2))
    if not pairs:
        return {"pairs": 0}
    d = np.nanmean(np.stack([run.R[:, run.index_of[x]] - run.R[:, run.index_of[y]] for x, y in pairs]), axis=0)
    ok = mask & np.isfinite(d)
    return {"pairs": len(pairs), "signals": int(ok.sum()), "mean_delta_r": round(float(d[ok].mean()), 4),
            "boot": cs.bootstrap_mean(d[ok], run.col["session"][ok])}


def plan_effects(run: Run) -> dict:
    """Which plan features matter: paired deltas for stop size, target ladder, booking, targets or none, time exit and the
    overnight hold, over rules A to E, development and out of sample."""
    five = np.isin(run.col["rule"], ["A", "B", "C", "D", "E"])
    out = {"label": "paired on the same signals (rules A-E pooled); R is net of spread, slippage and charges; MODELLED premium (UNVALIDATED)",
           "effects": {}}
    specs = [("stop 15 % minus 25 %", "stop", 15, 25), ("stop 35 % minus 25 %", "stop", 35, 25),
             ("ladder TIGHT minus CHAN", "ladder", "TIGHT", "CHAN"), ("ladder WIDE minus CHAN", "ladder", "WIDE", "CHAN"),
             ("booking 50/25 + stop to cost minus no booking", "part", "BOOK50", "NOBOOK"),
             ("time exit 45 min minus 15:15", "exit", "H45", "EOD")]
    for label, feat, a, b in specs:
        out["effects"][label] = {win: feature_delta(run, five & w, feat, a, b)
                                 for win, w in (("IS", run.insample), ("OOS", ~run.insample))}
    # targets against no target (NOBOOK CHAN against NOTARGET at the same stop and exit) and the overnight hold
    def pair(planA, planB, w):
        d = run.R[:, run.index_of[planA]] - run.R[:, run.index_of[planB]]
        ok = five & w & np.isfinite(d)
        return {"signals": int(ok.sum()), "mean_delta_r": round(float(d[ok].mean()), 4) if ok.any() else None,
                "boot": cs.bootstrap_mean(d[ok], run.col["session"][ok]) if ok.sum() > 10 else None}
    for label, a, b in (("targets +30/+48 (no booking) minus no target, stop 25 %, 15:15", "S25_CHAN_NOBOOK_EOD", "S25_NOTARGET_EOD"),
                        ("held to next session 15:15 minus same day, booking plan", "S25_CHAN_BOOK50_NEXT", "S25_CHAN_BOOK50_EOD"),
                        ("held to next session 15:15 minus same day, no booking", "S25_CHAN_NOBOOK_NEXT", "S25_CHAN_NOBOOK_EOD"),
                        ("held to next session 15:15 minus same day, no target", "S25_NOTARGET_NEXT", "S25_NOTARGET_EOD")):
        out["effects"][label] = {win: pair(a, b, w) for win, w in (("IS", run.insample), ("OOS", ~run.insample))}
    return out


# -------------------------------------------------------------------------------------------------------- slices

def _bucket(values: np.ndarray, edges: list[float], labels: list[str]) -> np.ndarray:
    idx = np.digitize(values.astype(float), edges)
    return np.array([labels[i] for i in idx], dtype=object)


def slices(run: Run, rules=("A", "B", "C", "D", "E"), plans=("S25_CHAN_BOOK50_EOD", "S25_NOTARGET_EOD", "S25_NOTARGET_H45")) -> dict:
    """Conditions (extra looks, counted): day type (known only after the close: descriptive, not tradeable), first hour,
    days to expiry, India VIX level (development terciles), gap, expiry day, instrument, side, year."""
    out = {"label": "conditional slices are EXTRA LOOKS (counted in looks); the day-type slice uses the whole day (ex-post) and is "
                    "descriptive only", "looks": 0, "cells": {}}
    dev = run.insample
    vix = run.col["vix_prev"].astype(float)
    t1, t2 = np.nanquantile(vix[dev], [1 / 3, 2 / 3])
    feats = {
        "day_type": np.where(run.col["trend_day"].astype(bool), "trend day (ex-post)", "range day (ex-post)").astype(object),
        "hour": _bucket(after_open(run), [45, 75, 135, 255], ["first 45 min", "45-75 min", "75-135 min", "135-255 min", "255 min+"]),
        "dte_days": _bucket(run.col["dte"].astype(float), [2, 3, 5, 10, 20], ["1", "2", "3-4", "5-9", "10-19", "20+"]),
        "vix": _bucket(np.nan_to_num(vix, nan=-1), [0, t1, t2], ["unknown", f"low (<{t1:.1f})", f"mid ({t1:.1f}-{t2:.1f})", f"high (>{t2:.1f})"]),
        "gap": _bucket(np.nan_to_num(run.col["gap_pct"].astype(float)), [-1, -0.3, 0.3, 1], ["gap down >1%", "gap down 0.3-1%", "flat open", "gap up 0.3-1%", "gap up >1%"]),
        "expiry_day": np.where(run.col["expiry_today"].astype(bool), "an expiry day", "not an expiry day").astype(object),
        "instrument": np.where(run.col["is_index"].astype(bool), "index", "stock").astype(object),
        "side": run.col["side"].astype(object),
        "year": np.array([date.fromordinal(int(s)).year for s in run.col["session"]], dtype=object),
    }
    for rule in rules:
        mr = run.col["rule"] == rule
        for fname, f in feats.items():
            for val in sorted({str(x) for x in f[mr]}):
                mv = mr & (f.astype(str) == val)
                for plan in plans:
                    c = run.cell(mv, plan)
                    out["looks"] += 1
                    out["cells"][f"{rule}|{fname}|{val}|{plan}"] = cs.strip(c)
    return out


# ------------------------------------------------------------------------------- the channel's ideas on our bars

def ideas_table(results: list[dict], trades: list[dict], verified: list[dict]) -> dict:
    """The channel's own ideas on our recorded underlying: the path after the idea's minute against the same side at the
    same minute on the symbol's other sessions of the year (the control), per idea; the aggregates by segment."""
    by_id = {t["id"]: t for t in trades}
    setup = {r["id"]: (r["underlying_context"].get("setup") or "unread")[:1] for r in verified}
    rows = []
    for res in results:
        for x in res.get("ideas", []):
            t = by_id.get(x["id"])
            if not t:
                continue
            row = {"id": x["id"], "session": date.fromisoformat(t["idea_time"][:10]).toordinal(), "inst": au.instrument(t),
                   "side": t["side"], "setup": setup.get(x["id"], "unread"), "year": t["idea_time"][:4],
                   "hour": int(t["idea_time"][11:13]) * 60 + int(t["idea_time"][14:16]) - open_minute(date.fromisoformat(t["idea_time"][:10]))}
            for h in ("15m", "30m", "60m", "120m", "close"):
                a, c = x["idea"].get(f"ret_{h}"), x["control"].get(f"ret_{h}")
                row[f"idea_{h}"], row[f"ctrl_{h}"] = a, c
            row["mfe"], row["mae"] = x["idea"].get("mfe_pct"), x["idea"].get("mae_pct")
            row["ctrl_mfe"], row["ctrl_mae"] = x["control"].get("mfe_pct"), x["control"].get("mae_pct")
            row["ctx"] = x.get("context") or {}
            rows.append(row)

    def agg(sel: list[dict]) -> dict:
        out = {"ideas": len(sel), "sessions": len({r["session"] for r in sel}), "sufficient": len(sel) >= au.MIN_N}
        for h in ("15m", "60m", "close"):
            pair = [(r[f"idea_{h}"], r[f"ctrl_{h}"], r["session"]) for r in sel if r[f"idea_{h}"] is not None and r[f"ctrl_{h}"] is not None]
            if len(pair) >= 5:
                a = np.array([p[0] for p in pair]); c = np.array([p[1] for p in pair]); s = np.array([p[2] for p in pair])
                out[h] = {"idea_mean": round(float(a.mean()), 4), "control_mean": round(float(c.mean()), 4),
                          "excess": cs.bootstrap_mean(a - c, s), "excess_mean": round(float((a - c).mean()), 4),
                          "idea_positive": round(float((a > 0).mean()), 4), "n": len(pair)}
        return out
    out = {"label": "the channel's ideas on OUR recorded underlying (percent, in the idea's direction, from the idea minute); "
                    "control = same side, same minute, the symbol's other sessions of the same year", "all": agg(rows), "by": {}}
    for name, key in (("instrument", "inst"), ("side", "side"), ("audit_setup", "setup"), ("year", "year")):
        groups = defaultdict(list)
        for r in rows:
            groups[str(r[key])].append(r)
        out["by"][name] = {k: agg(v) for k, v in sorted(groups.items())}
    first_hour = [r for r in rows if r["hour"] < 75]
    out["by"]["time"] = {"first 75 minutes": agg(first_hour), "later": agg([r for r in rows if r["hour"] >= 75])}
    al = defaultdict(list)
    for r in rows:
        c = r["ctx"]
        if "aligned15" in c:
            al[f"15m trend {'with' if c['aligned15'] else 'against'} the idea"].append(r)
    out["by"]["trend_alignment"] = {k: agg(v) for k, v in sorted(al.items())}
    # touch against close, by the audit's setup letter: where the idea sat against the previous-day level on its side
    tc = {}
    for letter in ("A", "B", "C", "D", "E", "u"):
        sel = [r["ctx"] for r in rows if r["setup"] == letter and "spot_beyond_level" in r["ctx"]]
        if not sel:
            continue
        since_touch = [c["minutes_since_first_touch"] for c in sel if c.get("minutes_since_first_touch") is not None]
        since_close = [c["minutes_since_first_close_beyond"] for c in sel if c.get("minutes_since_first_close_beyond") is not None]
        tc[letter] = {"ideas": len(sel), "spot_beyond_level_share": round(sum(c["spot_beyond_level"] for c in sel) / len(sel), 4),
                      "last_closed_bar_beyond_share": round(sum(c["closed_bar_beyond"] for c in sel) / len(sel), 4),
                      "before_any_close_beyond_share": round(1 - len(since_close) / len(sel), 4),
                      "gap_beyond_level_at_open_share": round(sum(c["gap_beyond_level_at_open"] for c in sel) / len(sel), 4),
                      "minutes_since_first_touch": au.quartiles(since_touch), "minutes_since_first_close_beyond": au.quartiles(since_close)}
    out["touch_vs_close_by_setup"] = {"note": "previous-day level on the idea's side (high for a call, low for a put); the signal bar is "
                                      "5-minute for an index, 15-minute for a stock; minutes since = idea minus the first touch / "
                                      "first closed-bar close beyond the level that day", "by_setup": tc}
    # where my rule would have fired relative to the idea
    lags = defaultdict(list)
    seen = 0
    for r in rows:
        c = r["ctx"]
        if "lag_minutes_by_rule" in c:
            seen += 1
            for rule, lag in c["lag_minutes_by_rule"].items():
                lags[rule].append(lag)
    out["lag"] = {"ideas_with_context": seen,
                  "by_rule": {rule: {"fired_same_day_same_side": len(v), "share": round(len(v) / seen, 4) if seen else None,
                                     "idea_minus_signal_minutes": au.quartiles(v),
                                     "idea_after_signal_share": round(sum(1 for x in v if x > 0) / len(v), 4) if v else None}
                              for rule, v in sorted(lags.items())},
                  "note": "positive = the channel's idea came AFTER my rule's closed-bar signal that day (we would have been earlier)"}
    setup_lag = defaultdict(lambda: defaultdict(list))
    for r in rows:
        for rule, lag in (r["ctx"].get("lag_minutes_by_rule") or {}).items():
            if rule == r["setup"]:
                setup_lag[r["setup"]]["same_rule"].append(lag)
    out["lag"]["audit_setup_vs_my_rule"] = {k: {"n": len(v["same_rule"]), "idea_minus_signal_minutes": au.quartiles(v["same_rule"])}
                                            for k, v in sorted(setup_lag.items())}
    return out


def replay_table(results: list[dict], trades: list[dict]) -> dict:
    """The channel's own contract on a modelled premium: stated entry against the modelled mid, and their own plan on the
    modelled path against the same ideas' claimed result."""
    by_id = {t["id"]: t for t in trades}
    rows = [x for res in results for x in res.get("replay", [])]
    out = {"label": "MODELLED (UNVALIDATED) premium of the channel's own strike and expiry at the idea minute; a derived expiry "
                    "is UNVALIDATED", "ideas": len(rows)}
    for name, sel in (("index", [x for x in rows if x["is_index"]]), ("stock", [x for x in rows if not x["is_index"]])):
        ratios = [x["ratio"] for x in sel]
        out[f"stated_over_modelled_{name}"] = au.quartiles(ratios)
        out[f"within_30min_range_{name}"] = round(sum(1 for x in sel if x["within_30min_range"]) / len(sel), 4) if sel else None
    plans = defaultdict(list)
    for x in rows:
        for p, v in x["res"].items():
            plans[p].append((x, v))
    out["their_plan_on_modelled_path"] = {}
    for p, items in sorted(plans.items()):
        r = np.array([v[0] if v[0] is not None else np.nan for _x, v in items], dtype=float)
        ok = np.isfinite(r)
        s = np.array([x["session"] for (x, _v), k in zip(items, ok) if k])
        out["their_plan_on_modelled_path"][p] = {
            "ideas": int(ok.sum()), "win": round(float((r[ok] > 0).mean()), 4) if ok.any() else None,
            "mean_r": round(float(r[ok].mean()), 4) if ok.any() else None, "boot": cs.bootstrap_mean(r[ok], s) if ok.sum() > 10 else None,
            "sufficient": bool(ok.sum() >= au.MIN_N)}
    claimed_r, modelled_r = [], []
    for x in rows:
        c = au.claimed(by_id[x["id"]])
        v = x["res"].get("THEIR_NOBOOK_EOD")
        if c["kind"] != "unpriced" and c["blend_r"] is not None and v and v[0] is not None:
            claimed_r.append(c["blend_r"]); modelled_r.append(v[0])
    out["same_ideas_claimed_vs_modelled"] = {"ideas": len(claimed_r), "claimed_mean_r": round(float(np.mean(claimed_r)), 4) if claimed_r else None,
                                             "modelled_mean_r": round(float(np.mean(modelled_r)), 4) if modelled_r else None,
                                             "claimed_win": round(float(np.mean([c > 0 for c in claimed_r])), 4) if claimed_r else None,
                                             "modelled_win": round(float(np.mean([m > 0 for m in modelled_r])), 4) if modelled_r else None}
    return out


# ------------------------------------------------------------------------------------------------------ the checks

def real_vs_model(run: Run) -> dict:
    """Paired: the same signals on OUR recorded option bars (REAL_OPTION, 15 Oct - 17 Nov 2026) and on the modelled path."""
    out = {"label": "REAL_OPTION (our recorded 1-minute option bars) against MODELLED on the same rule signals; "
                    "17 sessions, one rising market: a check of the model, not a result", "plans": {}}
    pairs = [(r, r["real"]) for r in run.rows if r.get("real")]
    out["signals_with_real_bars"] = len(pairs)
    out["signals_total_in_window"] = sum(1 for r in run.rows if date.fromordinal(r["meta"]["session"]).isoformat() >= "2026-10-15")
    ratio = [rr["mid"] / r["meta"]["premium0"] for r, rr in pairs if r["meta"]["premium0"] > 0]
    out["real_over_modelled_entry_premium"] = au.quartiles(ratio)
    by_class = defaultdict(list)
    for r, rr in pairs:
        by_class["index" if r["meta"]["is_index"] else "stock"].append(rr["mid"] / r["meta"]["premium0"])
    out["real_over_modelled_entry_by_instrument"] = {k: au.quartiles(v) for k, v in by_class.items()}
    for plan in next(iter(pairs))[1]["res"] if pairs else []:
        a, b, s = [], [], []
        for r, rr in pairs:
            real, mod = rr["res"].get(plan), r["res"].get(plan)
            if real and mod and real[0] is not None and mod[0] is not None:
                a.append(real[0]); b.append(mod[0]); s.append(r["meta"]["session"])
        if len(a) >= 5:
            a, b, s = np.array(a), np.array(b), np.array(s)
            out["plans"][plan] = {"signals": len(a), "real_mean_r": round(float(a.mean()), 4), "modelled_mean_r": round(float(b.mean()), 4),
                                  "real_win": round(float((a > 0).mean()), 4), "modelled_win": round(float((b > 0).mean()), 4),
                                  "real_minus_modelled": cs.bootstrap_mean(a - b, s),
                                  "correlation": round(float(np.corrcoef(a, b)[0, 1]), 3) if a.std() > 0 and b.std() > 0 else None}
    return out


def model_vs_nse_daily(run: Run, db_path: Path, since: date = date(2024, 7, 8)) -> dict:
    """The modelled whole-day premium (open / high / low / close of the ATM contract the rules picked) against the NSE daily
    F&O row of the SAME contract, by days to expiry and moneyness (REAL_PRICES: NSE closes; personal research use only)."""
    from backtest.tools.fo_bhavcopy import Store
    seen: dict = {}
    store = Store(db_path)
    for r in run.rows:
        m = r["meta"]
        d = date.fromordinal(m["session"])
        if d < since:
            continue
        key = (m["session"], m["underlying"], m["expiry"], m["strike"], m["side"])
        if key in seen:
            continue
        inst = "OPTIDX" if m["is_index"] else "OPTSTK"
        with store.connect() as con:
            row = con.execute("select open, high, low, close, contracts from fo_eod where trade_date=? and symbol=? and instrument=? and "
                              "expiry=? and strike=? and option_type=?",
                              (d.isoformat(), m["underlying"], inst, date.fromordinal(m["expiry"]).isoformat(), float(m["strike"]), m["side"])).fetchone()
        seen[key] = (row, m)
    buckets = defaultdict(lambda: defaultdict(list))
    for (_s, _u, _e, _k, _side), (row, m) in seen.items():
        if not row or not row[3] or row[4] is None or row[4] < 10:
            continue
        mo, mh, ml, mc = m["m_day"]
        dte = int(m["dte"])
        bucket = ("DTE 1" if dte <= 1 else "DTE 2-3" if dte <= 3 else "DTE 4-9" if dte <= 9 else "DTE 10-20" if dte <= 20 else "DTE 21+")
        inst = "index" if m["is_index"] else "stock"
        for name, mv, rv in (("close", mc, row[3]), ("high", mh, row[1]), ("low", ml, row[2])):
            if rv > 0 and mv > 0:
                buckets[f"{inst}|{bucket}"][name].append(mv / rv - 1)
        if row[1] > 0 and row[2] > 0 and mh > 0 and ml > 0:
            buckets[f"{inst}|{bucket}"]["range_ratio"].append((mh - ml) / (row[1] - row[2]) if row[1] > row[2] else np.nan)
    out = {"label": "modelled whole-day premium of the contract the rules picked / NSE daily row of the same contract - 1 "
                    "(close, high, low) and the modelled day range over the real range; contracts with at least 10 traded "
                    "contracts that day; from 8 Jul 2024 (UDiFF files)", "cells": {}}
    for k, d in sorted(buckets.items()):
        out["cells"][k] = {name: au.quartiles([x for x in v if np.isfinite(x)]) for name, v in d.items()}
    out["contracts_checked"] = sum(1 for _k, (row, _m) in seen.items() if row)
    out["contracts_asked"] = len(seen)
    return out


def overlay_table(results: list[dict], trades: list[dict], families_path: Path | None) -> dict:
    """Our existing families against the channel's ideas: for each idea, the same-day, same-underlying, same-side trades of
    each of our families (the backtest trades file: MODELLED / EQUITY rows) and how many minutes before or after the idea
    our entry was; the base rate is the same share on all the symbol-days that family traded (lift)."""
    import gzip
    out = {"label": "our backtest families (MODELLED trades file) against the channel's ideas, same underlying, same day, same side",
           "families": {}}
    if not families_path or not Path(families_path).is_file():
        return {**out, "note": "no trades file"}
    fam_rows = defaultdict(lambda: defaultdict(list))   # family -> (symbol, session) -> [(side, entry minute)]
    days_traded = defaultdict(set)
    sessions_all = set()
    with gzip.open(families_path, "rt", encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            if r.get("layer") == "EQUITY":
                continue
            at = r.get("entry_at") or ""
            m = int(at[11:13]) * 60 + int(at[14:16]) if len(at) >= 16 else None
            fam_rows[r["family"]][(r["symbol"], r["session"])].append((r.get("side"), m))
            days_traded[r["family"]].add(r["session"])
            sessions_all.add(r["session"])
    ideas = [t for t in trades if au.option_idea(t)]
    for fam, rows in fam_rows.items():
        lo, hi = min(days_traded[fam]), max(days_traded[fam])
        span = [t for t in ideas if lo <= t["idea_time"][:10] <= hi]
        same_day, same_side, lag = 0, 0, []
        for t in span:
            hits = rows.get((t["underlying"], t["idea_time"][:10]), [])
            same_day += int(bool(hits))
            ss = [h for h in hits if h[0] == t["side"]]
            same_side += int(bool(ss))
            im = int(t["idea_time"][11:13]) * 60 + int(t["idea_time"][14:16])
            lag += [im - h[1] for h in ss if h[1] is not None]
        out["families"][fam] = {"span": [lo, hi], "channel_ideas_in_span": len(span), "same_underlying_same_day": same_day,
                                "same_side": same_side, "share_same_side": round(same_side / len(span), 4) if span else None,
                                "idea_minus_our_entry_minutes": au.quartiles(lag),
                                "idea_after_our_entry_share": round(sum(1 for x in lag if x > 0) / len(lag), 4) if lag else None,
                                "our_symbol_days": len(rows)}
    return out


def _design(feats: list[np.ndarray]) -> np.ndarray:
    """One-hot design matrix (with an intercept) of categorical feature columns."""
    cols = [np.ones(len(feats[0]))]
    for f in feats:
        f = f.astype(str)
        cats = sorted(set(f))[1:]            # the first category is the reference
        cols += [(f == c).astype(float) for c in cats]
    return np.stack(cols, axis=1)


def r2_oos(y: np.ndarray, feats: list[np.ndarray], years: np.ndarray, first_test_year: int = 2022) -> dict:
    """Walk-forward out-of-sample R-squared of a linear model of ``y`` on one-hot features: for each test year from
    ``first_test_year`` the model is fitted on the earlier years only (a one-year embargo), and R2_oos = 1 - SSE(model) /
    SSE(training mean), pooled over the test years. Near 0 (or negative) = the features do not predict out of sample."""
    X = _design(feats)
    sse_m = sse_b = 0.0
    n_test = 0
    per_year = {}
    for yr in sorted({int(v) for v in years if v >= first_test_year}):
        tr, te = years < yr - 1, years == yr
        if tr.sum() < 500 or te.sum() < 100:
            continue
        beta, *_ = np.linalg.lstsq(X[tr], y[tr], rcond=None)
        e_m, e_b = y[te] - X[te] @ beta, y[te] - y[tr].mean()
        sse_m, sse_b, n_test = sse_m + float((e_m ** 2).sum()), sse_b + float((e_b ** 2).sum()), n_test + int(te.sum())
        per_year[yr] = round(1 - float((e_m ** 2).sum()) / float((e_b ** 2).sum()), 5)
    return {"r2_oos": round(1 - sse_m / sse_b, 5) if sse_b else None, "n_test": n_test, "by_test_year": per_year}


def r2_table(run: Run, rules=("A", "B", "C", "D", "E", "CT", "CR"), plans=("S25_CHAN_BOOK50_EOD", "S25_NOTARGET_EOD")) -> dict:
    """R-squared of the ex-ante features (hour, days to expiry, India VIX tercile, gap, side, instrument, expiry day) on the
    net R of each rule, walk-forward out of sample; and the in-sample R-squared of the day type (known only after the close:
    a hindsight label, shown to say how much of the result is the day's character, not a tradeable feature)."""
    years = np.array([date.fromordinal(int(s)).year for s in run.col["session"]])
    vix = run.col["vix_prev"].astype(float)
    t1, t2 = np.nanquantile(vix[run.insample], [1 / 3, 2 / 3])
    feats = [_bucket(after_open(run), [45, 75, 135, 255], list("abcde")),
             _bucket(run.col["dte"].astype(float), [2, 3, 5, 10, 20], list("abcdef")),
             _bucket(np.nan_to_num(vix, nan=-1), [0, t1, t2], list("uabc")),
             _bucket(np.nan_to_num(run.col["gap_pct"].astype(float)), [-1, -0.3, 0.3, 1], list("abcde")),
             run.col["side"].astype(object), run.col["is_index"].astype(bool).astype(object),
             run.col["expiry_today"].astype(bool).astype(object)]
    out = {"label": "walk-forward out-of-sample R-squared (train on years before the test year minus one); ex-ante features only; "
                    "day-type R-squared is in-sample and uses the whole day (hindsight)", "cells": {}}
    day = run.col["trend_day"].astype(bool).astype(object)
    for rule in rules:
        m = run.col["rule"] == rule
        for plan in plans:
            y = run.R[:, run.index_of[plan]]
            ok = m & np.isfinite(y)
            got = r2_oos(y[ok], [f[ok] for f in feats], years[ok])
            Xd = _design([day[ok]])
            beta, *_ = np.linalg.lstsq(Xd, y[ok], rcond=None)
            got["r2_day_type_in_sample"] = round(1 - float(((y[ok] - Xd @ beta) ** 2).sum()) / float(((y[ok] - y[ok].mean()) ** 2).sum()), 5)
            out["cells"][f"{rule}|{plan}"] = got
    return out


def index_focus(run: Run, plans=("S25_CHAN_BOOK50_EOD", "S25_NOTARGET_EOD", "S35_WIDE_NOBOOK_EOD", "S25_NOTARGET_H45")) -> dict:
    """The one slice the first pass left standing (index underlyings): every rule x reference plan, development and out of
    sample, by instrument and year, with the deflated Sharpe against all registered trials plus the slice looks. A follow-up
    look: counted, not a finding."""
    out = {"label": "index underlyings only (NIFTY, BANKNIFTY); an EXTRA LOOK after the first pass; DSR counts all 343 trials plus every "
                    "slice read", "cells": {}}
    idx = run.col["is_index"].astype(bool)
    cells = {}
    for rule in RULES:
        for name in ("NIFTY", "BANKNIFTY"):
            m = (run.col["rule"] == rule) & (run.col["underlying"] == name)
            for plan in plans:
                cells[(rule, name, plan)] = {"IS": run.cell(m & run.insample, plan), "OOS": run.cell(m & ~run.insample, plan)}
    var = cs.sharpe_variance([c["IS"] for c in cells.values()])
    looks = len(cells)
    for (rule, name, plan), c in cells.items():
        d = cs.dsr(c["IS"], 343, var, extra_looks=looks + 528)
        out["cells"][f"{rule}|{name}|{plan}"] = {"IS": cs.strip(c["IS"]), "OOS": cs.strip(c["OOS"]),
                                                 "dsr_IS": {k: d.get(k) for k in ("dsr", "grade", "trials")}, "grade": cs.grade(c["IS"], c["OOS"], d)}
    years = np.array([date.fromordinal(int(s)).year for s in run.col["session"]])
    byyear = {}
    for rule in ("A", "B", "D", "CR"):
        for yr in sorted(set(years)):
            m = (run.col["rule"] == rule) & idx & (years == yr)
            c = run.cell(m, "S25_NOTARGET_EOD", boot=False)
            byyear[f"{rule}|{yr}"] = {"trades": c.get("trades"), "mean_r": c.get("mean_r"), "win": c.get("win")}
    out["by_year_index_S25_NOTARGET_EOD"] = byyear
    out["looks"] = looks
    return out


def result_text(table: dict) -> str:
    """Every registered cell as one text line (development | out of sample | grade), per rule, best development mean R first."""
    def part(c: dict) -> str:
        if not c.get("trades"):
            return "no trades"
        b = c.get("boot_r") or {}
        return (f"n={c['trades']:>6} s={c['sessions']:>4} win={c['win']:.3f} R={c['mean_r']:+.3f} medR={c['median_r']:+.3f} "
                f"Rs/lot={c['mean_net']:>+8.0f} dd={c['max_dd']:>9.0f} ci=[{b.get('lo', float('nan')):+.3f},{b.get('hi', float('nan')):+.3f}]")
    lines = [table["label"], f"trials={table['trials']} V[SR]={table['sharpe_variance_IS']} minimum={table['min_trades']} trades and "
             f"{table['min_sessions']} sessions per window", ""]
    for rule in RULES:
        lines.append(f"== rule {rule}")
        rows = sorted(((k.split('|')[1], v) for k, v in table["cells"].items() if k.startswith(rule + "|")),
                      key=lambda kv: -(kv[1]["IS"].get("mean_r") if kv[1]["IS"].get("trades") else -9))
        for plan, v in rows:
            d = v["dsr_IS"]
            lines.append(f"{plan:<28} IS {part(v['IS'])} dsr={d.get('dsr')}\n{'':<28} OOS {part(v['OOS'])}  -> {v['grade']}")
        lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--audit", type=Path, required=True)
    ap.add_argument("--db", type=Path)
    ap.add_argument("--trades", type=Path)
    a = ap.parse_args(argv)
    from backtest.research.channel_study import load_audit
    audit = load_audit(a.audit)
    run = Run(a.run)
    w = lambda name, obj: (a.run / name).write_text(json.dumps(obj, indent=1, default=str), encoding="utf-8")
    table = rule_plan_table(run)
    table["ranked"] = {r: ranked(table, r) for r in RULES}
    w("10_rule_plan_table.json", table)
    (a.run / "20_result_table.txt").write_text(result_text(table), encoding="utf-8")
    w("11_underlying.json", underlying_table(run))
    w("12_plan_effects.json", plan_effects(run))
    w("13_conditions.json", slices(run))
    w("17_index_focus.json", index_focus(run))
    w("18_r_squared.json", r2_table(run))
    ideas_pkl = a.run / "ideas_results.pkl"
    ideas_results = pickle.load(open(ideas_pkl, "rb"))["results"] if ideas_pkl.is_file() else run.results
    w("14_channel_ideas.json", {"ideas": ideas_table(ideas_results, audit["trades"], audit["verified"]),
                                "replay": replay_table(ideas_results, audit["trades"])})
    checks = {"real_option": real_vs_model(run)}
    if a.db:
        checks["nse_daily"] = model_vs_nse_daily(run, a.db)
    w("15_model_checks.json", checks)
    w("16_overlay.json", overlay_table(ideas_results, audit["trades"], a.trades))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
