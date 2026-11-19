"""Path analysis of option BUYING exits on a pre-registered grid, train period then holdout. RESEARCH ONLY, SIMULATED.

Owner, 19 Nov 2026: "find what works and what does not" in option buying; the exit rule is one thing a buyer controls. This module walks the
stored trades' premium paths (the 5-minute bars a MODELLED trade was labelled on) under a fixed grid of exit rules and prices each exit with the
SAME cost model as the backtest (``outcomes.label_walked_exit``: dated charges plus the measured slippage table). The rule chosen on the
TRAIN sessions is then read ONCE on the HOLDOUT sessions, next to the baseline plan exit and every other rule of the grid, so the winner's curse is
visible: ``rank_correlation`` says whether a rule's train mean predicts its holdout mean at all.

Pre-registered (UNCALIBRATED project choices, fixed before any result was read; ``GRID`` below): fixed stop and target in R of the plan's initial
premium risk, with or without a time exit; a trailing stop after an activation level; a ladder (half out at a first target, the rest to breakeven
then a second target); breakeven after a trigger; exit on a signal reversal (the underlying closes beyond the plan's invalidation level against the
trade). Within one bar the stop is taken first (the house rule ``ambiguous_bar_rule`` stop_first); a bar opening through a stop fills at its open.
The signal-reversal rule needs the underlying, so it exists only for paths that carry it. Paths are a sample, never the whole family: the caller
says how it was drawn. No number here is a gate, a size or an alert.

Two legs of a ladder are costed as two single-lot round trips and averaged, so the fixed charges are paid twice (conservative, as managed_exit).
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Sequence

import numpy as np

from backtest.quant import resample

BASELINE = {"kind": "plan"}   # the stored plan: its own stop and T1 (about 1 R), held to the plan exit
HOLDOUT_FROM = "2024-08-29"   # the stored build's global calendar holdout (stats.json split)
MIN_TRAIN = 300               # a rule needs this many train trades to be chosen
PCT_LEVELS = (0.10, 0.25, 0.50, 1.00)   # +10 %, +25 %, +50 %, +100 % of the entry premium


def _grid() -> list[dict]:
    rules = []
    for s, t, m in itertools.product((0.5, 0.75, 1.0, 1.5), (0.5, 0.75, 1.0, 1.5, 2.0, 3.0, None), (6, 12, None)):
        rules.append({"kind": "fixed", "stop_r": s, "target_r": t, "max_bars": m})
    for a, d, m in itertools.product((0.5, 1.0, 1.5), (0.5, 1.0), (12, None)):
        rules.append({"kind": "trail", "stop_r": 1.0, "activate_r": a, "trail_r": d, "max_bars": m})
    for t1, t2 in itertools.product((0.5, 1.0), (1.5, 2.0, 3.0)):
        rules.append({"kind": "ladder", "stop_r": 1.0, "t1_r": t1, "t2_r": t2})
    for b, t in itertools.product((0.5, 1.0), (1.5, 2.0, 3.0, None)):
        rules.append({"kind": "breakeven", "stop_r": 1.0, "trigger_r": b, "target_r": t})
    for t in (None, 1.0, 2.0):
        rules.append({"kind": "reversal", "stop_r": 1.0, "target_r": t})
    return rules


GRID = _grid()


def rule_name(rule: dict) -> str:
    return rule["kind"] + ":" + ",".join(f"{k}={v}" for k, v in rule.items() if k != "kind")


@dataclass
class Path:
    """One trade's post-entry premium path. ``ts`` bar open times; bars are ``o, h, l, c`` arrays from the fill bar on."""
    ts: list
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    entry: float
    stop: float
    t1: float | None
    entry_at: datetime
    side: str
    session: str
    lot: int
    under_close: np.ndarray | None = None
    invalidation: float | None = None
    meta: dict = field(default_factory=dict)

    @property
    def r0(self) -> float:
        return self.entry - self.stop


def from_capture(record: dict) -> Path | None:
    """A ``Path`` from one capture record ({"row", "bars": [[iso, o, h, l, c]], "under": [[o, h, l, c, v] | None], "contract"}) or None when
    the plan has no positive risk or no bar at or after the entry instant. The fill bar is the first bar starting at or after ``entry_at``."""
    row = record["row"]
    entry_at = datetime.fromisoformat(row["entry_at"])
    bars = [(datetime.fromisoformat(b[0]), b[1:]) for b in record["bars"]]
    start = next((i for i, (t, _) in enumerate(bars) if t >= entry_at), None)
    entry, stop = row.get("entry"), row.get("stop")
    if start is None or entry is None or stop is None or not entry > stop:
        return None
    ohlc = np.array([b[1] for b in bars[start:]], dtype=float)
    under = record.get("under") or []
    uc = None
    if under and all(u is not None for u in under[start:]):
        uc = np.array([u[3] for u in under[start:]], dtype=float)
    return Path([t for t, _ in bars[start:]], ohlc[:, 0], ohlc[:, 1], ohlc[:, 2], ohlc[:, 3], float(entry), float(stop), row.get("t1"),
                entry_at, row.get("side"), row["session"], int(row.get("lot_size") or record["contract"]["lot"]), uc,
                row.get("underlying_invalidation"), {"symbol": row.get("symbol"), "iv": row.get("iv"), "contract": record.get("contract"),
                                          "stored_net_r": (row["net_rupees"] / row["risk_rupees"] if row.get("net_rupees") is not None and row.get("risk_rupees") else None)})


# ── walkers: -> legs [(weight, exit_price, exit_index, reason)] ─────────────────────────────────────────────────

def _stop_fill(stop: float, o: float) -> float:
    return min(stop, o)


def _walk_single(p: Path, stop: float, target: float | None, max_bars: int | None, *, trail: tuple | None = None, be_trigger: float | None = None,
                 reversal: bool = False, start: int = 0, stop0: float | None = None) -> tuple[float, int, str]:
    """One leg from bar ``start``: (exit price, exit index, reason in STOP | TARGET | TIME | REVERSAL). ``trail`` = (activate price, distance)."""
    n = len(p.c)
    level = stop if stop0 is None else stop0
    hw = -math.inf
    moved = False
    for j in range(start, n):
        cur = level
        if trail is not None and hw >= trail[0]:
            cur = max(cur, hw - trail[1])
        if p.l[j] <= cur:
            return _stop_fill(cur, p.o[j]), j, "STOP"
        if target is not None and p.h[j] >= target:
            return target, j, "TARGET"
        hw = max(hw, p.h[j])
        if be_trigger is not None and not moved and p.h[j] >= be_trigger:
            level, moved = max(level, p.entry), True
        if reversal and p.under_close is not None and p.invalidation is not None:
            beyond = p.under_close[j] < p.invalidation if p.side == "CE" else p.under_close[j] > p.invalidation
            if beyond:
                return float(p.c[j]), j, "REVERSAL"
        if max_bars is not None and j - start + 1 >= max_bars:
            return float(p.c[j]), j, "TIME"
    return float(p.c[n - 1]), n - 1, "TIME"


def walk(p: Path, rule: dict) -> list[tuple[float, float, int, str]] | None:
    """The legs of ``rule`` on path ``p`` (None when the rule cannot run on it: no underlying for a reversal)."""
    kind, r0, e = rule["kind"], p.r0, p.entry
    if kind == "plan":
        px, j, why = _walk_single(p, p.stop, p.t1, None)
        return [(1.0, px, j, why)]
    stop = e - rule["stop_r"] * r0
    if kind == "fixed":
        tgt = None if rule["target_r"] is None else e + rule["target_r"] * r0
        px, j, why = _walk_single(p, stop, tgt, rule["max_bars"])
        return [(1.0, px, j, why)]
    if kind == "trail":
        px, j, why = _walk_single(p, stop, None, rule["max_bars"], trail=(e + rule["activate_r"] * r0, rule["trail_r"] * r0))
        return [(1.0, px, j, why)]
    if kind == "breakeven":
        tgt = None if rule["target_r"] is None else e + rule["target_r"] * r0
        px, j, why = _walk_single(p, stop, tgt, None, be_trigger=e + rule["trigger_r"] * r0)
        return [(1.0, px, j, why)]
    if kind == "reversal":
        if p.under_close is None or p.invalidation is None:
            return None
        tgt = None if rule["target_r"] is None else e + rule["target_r"] * r0
        px, j, why = _walk_single(p, stop, tgt, None, reversal=True)
        return [(1.0, px, j, why)]
    if kind == "ladder":
        t1, t2 = e + rule["t1_r"] * r0, e + rule["t2_r"] * r0
        px, j, why = _walk_single(p, stop, t1, None)
        if why != "TARGET":   # stopped (or timed out) before the first target: both halves leave together
            return [(0.5, px, j, why), (0.5, px, j, why)]
        px2, j2, why2 = _walk_single(p, stop, t2, None, start=j + 1, stop0=e) if j + 1 < len(p.c) else (float(p.c[j]), j, "TIME")
        return [(0.5, px, j, "TARGET"), (0.5, px2, j2, why2)]
    raise ValueError(f"unknown rule kind {kind!r}")


CostFn = Callable[[Path, float, int, str], float]   # (path, exit price, exit index, reason) -> rupees of one lot's round-trip cost


def net_r(p: Path, rule: dict, cost: CostFn) -> float | None:
    """Net R of ``rule`` on ``p``: legs' (gross - cost) / (initial risk x lot), weighted."""
    legs = walk(p, rule)
    if legs is None:
        return None
    risk = p.r0 * p.lot
    total = 0.0
    for weight, price, j, why in legs:
        total += weight * ((price - p.entry) * p.lot - cost(p, price, j, why)) / risk
    return total


def walked_cost_fn(costs: dict, rules_extra: dict | None = None) -> CostFn:
    """The backtest's own cost of one exited lot: ``outcomes.label_walked_exit`` (dated charges + measured slippage table)."""
    from backtest import outcomes

    def cost(p: Path, price: float, j: int, why: str) -> float:
        label = outcomes.label_walked_exit(p.entry, p.stop, p.t1, price, "STOP" if why == "STOP" else why, p.ts[j], p.lot, p.entry_at,
                                           costs, {"symbol": p.meta.get("symbol"), **(rules_extra or {})}, lots=1)
        return float(label["cost_rupees"]) if label.get("cost_rupees") is not None else math.nan
    return cost


# ── the grid study ────────────────────────────────────────────────────────────────────────────────────────────────

def _boot_mean(values: np.ndarray, sessions: Sequence[str], reps: int, seed: int) -> tuple[float | None, float | None]:
    if len(values) < 3:
        return None, None
    means, _ = resample.cluster_means(values.tolist(), list(sessions), reps=reps, seed=seed)
    lo, hi = np.quantile(means, [0.025, 0.975]) if len(means) else (None, None)
    return (float(lo) if lo is not None else None), (float(hi) if hi is not None else None)


def _spearman(a: np.ndarray, b: np.ndarray) -> float | None:
    if len(a) < 5:
        return None
    ra, rb = np.argsort(np.argsort(a)), np.argsort(np.argsort(b))
    if ra.std() == 0 or rb.std() == 0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


def _pbo(rules: dict, sessions: np.ndarray) -> dict:
    """Probability of backtest overfitting (CSCV, ``strategy_lab.stats.pbo_cscv``) across the grid: per calendar month the rule's mean net R; how often
    the rule that is best in half of the months is at or below the median of the grid in the other half. Rules that cannot run on every path are left out."""
    from strategy_lab.stats import pbo_cscv
    months = np.array([str(s)[:7] for s in sessions])
    matrix = {}
    for name, (r, _) in rules.items():
        matrix[name] = {m: float(np.mean(r[months == m])) for m in sorted(set(months.tolist()))}
    return pbo_cscv(matrix, 8) if matrix else {"state": "UNAVAILABLE", "reason": "no rule runs on every path"}


def grid_study(paths: Sequence[Path], cost: CostFn, *, rules: Sequence[dict] = GRID, holdout_from: str = HOLDOUT_FROM, reps: int = 300,
               seed: int = 20261119, min_train: int = MIN_TRAIN) -> dict:
    """Every rule of ``rules`` on every path, split at ``holdout_from``: the baseline, the train-best rule read once on the holdout, the
    distribution of all rules' holdout means and the train-vs-holdout rank correlation."""
    sessions = np.array([p.session for p in paths])
    train_mask = sessions < holdout_from
    table: dict[str, dict] = {}
    for rule in [BASELINE, *rules]:
        vals = [net_r(p, rule, cost) for p in paths]
        ok = np.array([v is not None and not math.isnan(v) for v in vals])
        arr = np.array([float(v) if o else math.nan for v, o in zip(vals, ok)])
        table[rule_name(rule)] = {"rule": rule, "r": arr, "ok": ok}
    out_rows = []
    for name, t in table.items():
        r, ok = t["r"], t["ok"]
        tr, ho = ok & train_mask, ok & ~train_mask
        h_lo, h_hi = _boot_mean(r[ho], sessions[ho], min(reps, 200), seed) if ho.sum() >= 30 else (None, None)
        out_rows.append({"name": name, "rule": t["rule"], "n_train": int(tr.sum()), "n_holdout": int(ho.sum()),
                         "holdout_ci_low": h_lo, "holdout_ci_high": h_hi,
                         "train_mean_r": float(np.mean(r[tr])) if tr.any() else None,
                         "holdout_mean_r": float(np.mean(r[ho])) if ho.any() else None,
                         "train_win_pct": float(100 * np.mean(r[tr] > 0)) if tr.any() else None,
                         "holdout_win_pct": float(100 * np.mean(r[ho] > 0)) if ho.any() else None})
    candidates = [r for r in out_rows if r["name"] != rule_name(BASELINE) and r["n_train"] >= min_train and r["train_mean_r"] is not None]
    best = max(candidates, key=lambda r: r["train_mean_r"]) if candidates else None
    out: dict = {"n_paths": len(paths), "n_train": int(train_mask.sum()), "n_holdout": int((~train_mask).sum()), "rules": len(rules),
                 "holdout_from": holdout_from, "rows": out_rows,
                 "label": "SIMULATED on a sample of MODELLED premium paths; UNCALIBRATED; the train-best rule is read once on the holdout"}

    def read(name: str) -> dict:
        t = table[name]
        ho = t["ok"] & ~train_mask
        lo, hi = _boot_mean(t["r"][ho], sessions[ho], reps, seed) if ho.any() else (None, None)
        return {"name": name, "n": int(ho.sum()), "holdout_mean_r": float(np.mean(t["r"][ho])) if ho.any() else None, "ci_low": lo, "ci_high": hi}
    out["baseline"] = read(rule_name(BASELINE))
    if best is not None:
        out["train_best"] = {**read(best["name"]), "train_mean_r": best["train_mean_r"], "n_train": best["n_train"]}
    pairs = np.array([(r["train_mean_r"], r["holdout_mean_r"]) for r in candidates if r["holdout_mean_r"] is not None], dtype=float)
    out["rank_correlation_train_vs_holdout"] = _spearman(pairs[:, 0], pairs[:, 1]) if len(pairs) else None
    out["pbo"] = _pbo({name: (t["r"], t["ok"]) for name, t in table.items() if name != rule_name(BASELINE) and t["ok"].all()}, sessions)
    out["rules_with_holdout_range_above_zero"] = [r["name"] for r in candidates if (r.get("holdout_ci_low") or -1) > 0]
    hm = [r["holdout_mean_r"] for r in candidates if r["holdout_mean_r"] is not None]
    out["holdout_mean_r_over_rules"] = ({"best": max(hm), "median": float(np.median(hm)), "worst": min(hm),
                                         "positive_rules": int(sum(1 for v in hm if v > 0)), "of": len(hm)} if hm else None)
    return out


def theta_drag_r(p: Path, exit_index: int, rate: float, expiry_close_hour: float = 15.5) -> float | None:
    """Time decay a held premium pays, in R: how much the contract loses between the fill and the exit bar's close with the underlying and the
    volatility frozen at the entry values (Black-Scholes on the trade's own strike, expiry and session IV): (bs(S0, T_exit) - bs(S0, T_entry)) / r0.
    Negative = decay. None without the underlying, the IV or the contract. Uses the entry bar's open as S0; the expiry is taken at the day's
    15:30 close (an approximation of the contract's own instant)."""
    from shared.contracts.option_facts import bs_price
    c = (p.meta or {}).get("contract") or {}
    iv = (p.meta or {}).get("iv")
    if p.under_close is None or not iv or not c.get("strike") or not c.get("expiry"):
        return None
    from datetime import timedelta as _td
    y, m, d = (int(x) for x in str(c["expiry"])[:10].split("-"))
    expiry = datetime(y, m, d, tzinfo=p.ts[0].tzinfo) + _td(hours=expiry_close_hour)
    s0 = float(p.under_close[0])   # the fill bar's own close: the nearest stored spot to the entry
    years = lambda t: max((expiry - t).total_seconds() / (365 * 86400), 1e-6)
    t0, t1 = p.ts[0], p.ts[exit_index] + _td(minutes=5)
    side = c.get("type") or ("CE" if p.side == "CE" else "PE")
    return (bs_price(s0, float(c["strike"]), years(t1), float(iv), rate, side) - bs_price(s0, float(c["strike"]), years(t0), float(iv), rate, side)) / p.r0


def baseline_check(paths: Sequence[Path], cost: CostFn, tolerance: float = 0.05) -> dict:
    """How faithfully the walker reproduces the stored result: the plan exit's net R from the path against the trade's own stored net R (the
    engine's label on the same bars and the same cost model). A reconstruction that does not match its own source is not evidence."""
    diffs = []
    for p in paths:
        stored, mine = p.meta.get("stored_net_r"), net_r(p, BASELINE, cost)
        if stored is not None and mine is not None and not math.isnan(mine):
            diffs.append(mine - stored)
    if not diffs:
        return {"n": 0}
    d = np.array(diffs)
    return {"n": len(d), "mean_difference_r": float(d.mean()), "mean_abs_difference_r": float(np.abs(d).mean()), "share_within_tolerance": float((np.abs(d) <= tolerance).mean()),
            "tolerance_r": tolerance}


# ── excursion and hold-time descriptions (no rule) ─────────────────────────────────────────────────────────────────

def excursions(paths: Sequence[Path], levels: Sequence[float] = PCT_LEVELS) -> dict:
    """How often the premium reaches +X % of the entry at some bar after the fill, and how often it does so BEFORE the plan stop is touched, plus
    the share that never rises above entry, and the minutes held to the first of stop / plan T1 / end of path."""
    n = len(paths)
    out: dict = {"n": n, "levels": {}}
    if not n:
        return out
    max_up = np.array([(p.h.max() - p.entry) / p.entry for p in paths])
    for x in levels:
        any_time = float(np.mean(max_up >= x))
        before_stop = 0
        for p in paths:
            hit = np.flatnonzero(p.h >= p.entry * (1 + x))
            stopped = np.flatnonzero(p.l <= p.stop)
            before_stop += bool(len(hit) and (not len(stopped) or hit[0] < stopped[0]))
        out["levels"][f"+{int(x * 100)}%"] = {"any_time": round(any_time, 4), "before_plan_stop": round(before_stop / n, 4)}
    out["never_above_entry_pct"] = round(float(100 * np.mean(max_up <= 0)), 2)
    minutes = []
    for p in paths:
        _, j, _ = _walk_single(p, p.stop, p.t1, None)
        minutes.append((p.ts[j] - p.entry_at).total_seconds() / 60.0 + 5.0)
    q = np.quantile(minutes, [0.1, 0.25, 0.5, 0.75, 0.9])
    out["minutes_held_plan"] = {"p10": round(q[0]), "p25": round(q[1]), "median": round(q[2]), "p75": round(q[3]), "p90": round(q[4])}
    return out
