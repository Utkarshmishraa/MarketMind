"""T-4331 RESEARCH, NOT CERTIFIED: the variants of the hand-levels study, their statistics, the comparison with random levels and the grade.
Pure: trades and counts in, report blocks out. Every number is a key of ``backtest/studies/t4331_hand_levels_preregistration.json``.

Comparison with random levels: for each variant the same rules, filters, costs and sessions run on ``random_seeds`` random level sets
(same count per rank per day, same band and spacing). The difference of the average net R (owner minus random) gets a 95 % range from a
bootstrap of SESSIONS (the owner's per-session sums and counts against the seeds' average per-session sums and counts, the same resampled
sessions for both) and a seed-rank p (the share of seeds with an average at least as good as the owner's). Grade: ``tier_of`` of
backtest.research_rules on (a) the own net R and (b) the edge over random; the shown grade is the lower. A label, never a gate."""
from __future__ import annotations

import math

import numpy as np

RULE_KINDS = {"FADE": ("FADE",), "RETEST": ("RETEST",), "BOTH": ("FADE", "RETEST"), "CTC2": ("CTC2",), "CTC3": ("CTC3",)}
SET_RANKS = {"YEAR": (4,), "MONTH": (3,), "WEEK": (2,), "DAY": (1,), "ALL": (4, 3, 2, 1), "MULTI": (4, 3, 2, 1)}   # MULTI: all ranks, conf >= 2
TIERS_LOW_TO_HIGH = ("NO EDGE", "SMALL EDGE", "PROVEN")
HAND = "HAND"   # the default source: the owner's marker, wicks, owner spacing, the default zone


def pass_key(source: str, zone_pct) -> str:
    """One run of the scan = one level source with one zone width (None = the default ATR zone)."""
    return source + ("" if zone_pct is None else f"|Z{zone_pct:g}%")


def variant_specs(cfg: dict) -> list[dict]:
    """Every pre-declared variant (each one a counted trial), in a fixed order. ``flt`` is the filter tuple read by hand_level_events.passes."""
    bars, out = [int(b) for b in cfg["window"]["bars"]], []

    def add(group, level_set, bar, rule, flt=None, label="", nl=False, source=HAND, zone=None):
        name = f"{level_set}|{bar}m|{rule}{'-NL' if nl else ''}{('|' + label) if label else ''}"
        out.append({"name": name, "group": group, "set": level_set, "bars": bar, "rule": rule, "kinds": RULE_KINDS[rule],
                    "ranks": SET_RANKS[level_set], "min_conf": 2 if level_set == "MULTI" else 1, "flt": flt, "label": label, "next_level": nl,
                    "source": source, "zone": zone, "pass": pass_key(source, zone)})

    for level_set in cfg["level_sets"]:
        for bar in bars:
            for rule in cfg["rules"]:
                add("base", level_set, bar, rule)
    for bar in bars:
        for rule in ("CTC2", "CTC3"):
            add("nl", "ALL", bar, rule, nl=True)
    st = cfg["filters"]["supertrend"]
    for bar in bars:
        for rule in cfg["filtered_rules"]:
            for period, mult in st["settings"]:
                for tf in st["timeframes"]:
                    for mode in st["modes"]:
                        add("st", "ALL", bar, rule, ("ST", int(period), float(mult), tf, mode), f"ST{int(period)},{float(mult):g}@{tf}:{mode}")
            for mode in cfg["filters"]["heikin_ashi"]["modes"]:
                add("ha", "ALL", bar, rule, ("HA", mode), f"HA:{mode}")
    for pct in cfg["zone_pcts"]:
        for bar in bars:
            for rule in cfg["rules"]:
                add("zone", "ALL", bar, rule, label=f"Z{pct:g}%", zone=float(pct))
    for source, group in (("BODY", "body"), ("TIGHT", "tight")):
        for bar in bars:
            for rule in cfg["rules"]:
                add(group, "ALL", bar, rule, label=f"SRC:{source}", source=source)
    for minutes in cfg["intra_sources"]:
        for rule in cfg["rules"]:
            add("intra", "ALL", 5, rule, label=f"SRC:I{minutes}", source=f"I{minutes}")
    return out


def naive_specs(cfg: dict) -> list[dict]:
    """The previous-day-high-and-low-only baseline: the base rules on that two-level set (counted as tries too)."""
    out = []
    for bar in cfg["window"]["bars"]:
        for rule in cfg["rules"]:
            out.append({"name": f"PDHL|{bar}m|{rule}", "group": "naive", "set": "ALL", "bars": int(bar), "rule": rule, "kinds": RULE_KINDS[rule],
                        "ranks": SET_RANKS["ALL"], "min_conf": 1, "flt": None, "label": "", "next_level": False, "source": "PDHL", "zone": None,
                        "pass": "PDHL"})
    return out


def sensitivity_changes(cfg: dict) -> dict[str, dict]:
    """The neighbour readings: {reading label: config override}."""
    s = cfg["sensitivity"]
    out = {f"touch{x:g}": {"touch_scale": x} for x in s["touch_scale"]}
    out.update({f"target{x:g}R": {"target_r": x} for x in s["target_r"]})
    return out


def sensitivity_names(spec_name: str, cfg: dict) -> list[str]:
    return [f"{spec_name}~{label}" for label in sensitivity_changes(cfg)]


# ---------------------------------------------------------------------------------------------------------------------- statistics
def session_totals(trades: list[tuple], positions: dict[int, int], n_window: int) -> dict:
    """Per-session sums and counts (net R, gross R) over the window sessions, plus the run's totals; ``positions`` maps a session index to its
    place in the window (sessions outside it are dropped). Trade tuple: (k, i, d, entry, exit, risk, gross_r, net_r, reason, rank, kind, exit_i)."""
    s_net, s_gross, cnt = np.zeros(n_window), np.zeros(n_window), np.zeros(n_window)
    for tr in trades:
        p = positions.get(tr[0])
        if p is None:
            continue
        s_net[p] += tr[7]
        s_gross[p] += tr[6]
        cnt[p] += 1
    return {"net": s_net, "gross": s_gross, "n": cnt}


def profit_factor(values: list[float]) -> float | None:
    win = sum(v for v in values if v > 0)
    loss = -sum(v for v in values if v <= 0)
    return round(win / loss, 3) if loss > 0 else None


def max_drawdown(values: list[float]) -> float:
    peak = cum = dd = 0.0
    for v in values:
        cum += v
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    return round(dd, 3)


def trade_metrics(trades: list[tuple], positions: dict[int, int], n_window: int, half_at: int) -> dict:
    """Owner-side metrics of one variant: all, and the two halves; n, win rate, average R net and gross, profit factor, max drawdown (R), t."""
    from backtest.research.inference import newey_west
    kept = [t for t in trades if t[0] in positions]
    net = [t[7] for t in kept]

    def block(rows: list[tuple]) -> dict:
        if not rows:
            return {"n": 0}
        v = [t[7] for t in rows]
        per_day: dict[int, list[float]] = {}
        for t in rows:
            per_day.setdefault(t[0], []).append(t[7])
        daily = [sum(x) / len(x) for _, x in sorted(per_day.items())]
        nw = newey_west(daily)
        return {"n": len(v), "days": len(daily), "win_pct": round(100.0 * sum(1 for x in v if x > 0) / len(v), 2),
                "mean": round(sum(v) / len(v), 4), "gross_mean": round(sum(t[6] for t in rows) / len(rows), 4),
                "total_r": round(sum(v), 3), "pf": profit_factor(v), "max_dd_r": max_drawdown(v),
                "t": None if nw["t"] is None else round(nw["t"], 2), "se": None if nw["se"] is None else round(nw["se"], 5),
                "stop_pct": round(100.0 * sum(1 for t in rows if t[8] == "STOP") / len(rows), 1),
                "target_pct": round(100.0 * sum(1 for t in rows if t[8] == "TARGET") / len(rows), 1)}

    first = [t for t in kept if positions[t[0]] < half_at]
    second = [t for t in kept if positions[t[0]] >= half_at]
    out = {"all": block(kept), "first": block(first), "second": block(second)}
    if net:
        out["all"]["by_rank"] = {r: block([t for t in kept if t[9] == r]) for r in (4, 3, 2, 1) if any(t[9] == r for t in kept)}
    return out


def compare_random(owner: dict, rand_net: np.ndarray, rand_n: np.ndarray, half_at: int, boot_idx: np.ndarray) -> dict:
    """The owner's average net R against the random seeds: ``owner`` = session_totals(); ``rand_net`` / ``rand_n`` = seeds x sessions matrices."""
    o_net, o_n = owner["net"], owner["n"]
    seeds = rand_net.shape[0]
    n_w = o_net.shape[0]
    o_avg = float(o_net.sum() / o_n.sum()) if o_n.sum() else None
    seed_avg = np.where(rand_n.sum(axis=1) > 0, rand_net.sum(axis=1) / np.where(rand_n.sum(axis=1) == 0, np.nan, rand_n.sum(axis=1)), np.nan)
    r_net, r_n = rand_net.mean(axis=0), rand_n.mean(axis=0)
    r_avg = float(r_net.sum() / r_n.sum()) if r_n.sum() else None
    out = {"seeds": seeds, "owner_avg_r": None if o_avg is None else round(o_avg, 4), "random_avg_r": None if r_avg is None else round(r_avg, 4),
           "random_avg_r_p5_p95": None if np.all(np.isnan(seed_avg)) else [round(float(np.nanpercentile(seed_avg, 5)), 4), round(float(np.nanpercentile(seed_avg, 95)), 4)],
           "random_trades_mean": round(float(rand_n.sum(axis=1).mean()), 1), "owner_trades": int(o_n.sum())}
    if o_avg is None or r_avg is None:
        out.update(diff=None, diff_ci=None, t_diff=None, seed_rank_p=None)
        return out
    out["diff"] = round(o_avg - r_avg, 4)
    out["seed_rank_p"] = round((1 + int(np.sum(seed_avg[~np.isnan(seed_avg)] >= o_avg))) / (1 + int(np.sum(~np.isnan(seed_avg)))), 4)
    sn, sc = o_net[boot_idx].sum(axis=1), o_n[boot_idx].sum(axis=1)
    rn, rc = r_net[boot_idx].sum(axis=1), r_n[boot_idx].sum(axis=1)
    ok = (sc > 0) & (rc > 0)
    d = sn[ok] / sc[ok] - rn[ok] / rc[ok]
    out["diff_ci"] = [round(float(np.percentile(d, 2.5)), 4), round(float(np.percentile(d, 97.5)), 4)]
    sd = float(d.std(ddof=1)) if len(d) > 1 else 0.0
    out["t_diff"] = round((o_avg - r_avg) / sd, 2) if sd > 0 else None
    for name, idx in (("first", np.arange(0, half_at)), ("second", np.arange(half_at, n_w))):
        on, oc = o_net[idx].sum(), o_n[idx].sum()
        rn_, rc_ = r_net[idx].sum(), r_n[idx].sum()
        out[f"diff_{name}"] = None if oc == 0 or rc_ == 0 else round(float(on / oc - rn_ / rc_), 4)
        out[f"owner_{name}_avg_r"] = None if oc == 0 else round(float(on / oc), 4)
        out[f"random_{name}_avg_r"] = None if rc_ == 0 else round(float(rn_ / rc_), 4)
    return out


def grade(own: dict, neighbours: list[dict], q_own, cmp: dict, q_edge) -> dict:
    """The label of a variant: tier_of on the own net and on the edge over random; the lower of the two."""
    from backtest.research_rules import tier_of
    line = {"all": own["all"], "halves": {"first": own["first"], "second": own["second"]}}
    a = tier_of(line, neighbours, None, q_own, None)
    edge = {"all": {"n": own["all"].get("n"), "mean": cmp.get("diff"), "t": cmp.get("t_diff")},
            "halves": {"first": {"n": own["first"].get("n"), "mean": cmp.get("diff_first")},
                       "second": {"n": own["second"].get("n"), "mean": cmp.get("diff_second")}}}
    b = tier_of(edge, neighbours, None, q_edge, None)
    lower = min(a["tier"], b["tier"], key=lambda t: TIERS_LOW_TO_HIGH.index(t))
    return {"grade": lower, "own_net": a["tier"], "own_reasons": a["reasons"], "vs_random": b["tier"], "vs_random_reasons": b["reasons"]}


def p_of_t(t) -> float | None:
    return None if t is None else 0.5 * math.erfc(t / math.sqrt(2))


def event_counts(events: list[dict]) -> dict:
    """Counts of touches by rank and outcome, and of chop-then-confirm by rank, m, result and continuation, from scan_session events."""
    out: dict = {}
    for ev in events:
        for r in ((ev["rank"], 0) if ev.get("conf", 1) >= 2 else (ev["rank"],)):    # rank 0 = every level confirmed on two or more timeframes
            out[("touch", r)] = out.get(("touch", r), 0) + 1
            out[("outcome", r, ev["outcome"])] = out.get(("outcome", r, ev["outcome"]), 0) + 1
            for m, c in ev["ctc"].items():
                for key in (("ctc", r, m), ("ctc_result", r, m, c["result"]), ("ctc_cont", r, m, c["cont"])):
                    out[key] = out.get(key, 0) + 1
    return out


def merge_counts(parts: list[dict]) -> dict:
    out: dict = {}
    for p in parts:
        for k, v in p.items():
            out[k] = out.get(k, 0) + v
    return out
