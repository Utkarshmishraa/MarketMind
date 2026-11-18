"""T-316: offline replay of industry-standard exit / selection / vehicle variants of the signal-engine trade.

``python -m collector.variants [--out docs/reviews/2026-10/16-variant-replay.md] [--data-dir D] [--symbols A B]``

STANDALONE REPORT, observe-only. It changes no engine value, no gate, no live path and is read by nothing live. Context:
the engine family loses about 0.55 R per trade after modelled costs (docs/reviews/2026-10/13-engine-validation.md); the
research note 16-edge-research.md lists what practitioners do about low win rate and cost drag. This harness tests ONLY
those textbook ideas, on the SAME cached sessions and the SAME signals (pre-filter OFF = the committed engine rules), with
the T-301 framework (costs.yaml, development vs held-out final sessions, Wilson / session-clustered bootstrap, Holm over
ALL variants compared).

FIXED UP FRONT in ``core/config/signal_variants.yaml`` (before any result was read, nothing tuned afterwards):
exits  fixed 1R (baseline), 2R, 3R, Chandelier trail (22 x 3 ATR on 5m), swing-fractal trail, half off at 1R then trail, time exit;
select relative volume >= 1.5 / 2.0, first 90 minutes, NIFTY 50 trend aligned, cost <= 0.25 R, one stack of three of them;
vehicle underlying (equity_intraday costs, no theta) versus the MODELLED option (descriptive, never real premiums).

Trade rules (all on closed 1m bars after the trigger 5m close, no look-ahead): entry at the trigger close; initial stop =
the engine's invalidation (R = |entry - stop|); a bar touching stop and target counts as the stop; a trailing stop moves only
on COMPLETED 5m bars and only in the favourable direction; stops fill at the stop price (no gap modelling, as in the engine
replay); open trades close at the last 1m close before the time exit. A partial exit is costed as two round trips (extra
entry order: slightly conservative).

``collector`` takes nothing from the replay lab or the orchestrator packages: cost and Black-Scholes helpers are the validation.py mirrors
(parity unit-tested in tests/test_variants.py).
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import sys
import time as _time
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Optional, Sequence

import option_charges

import yaml

from shared.contracts.money import rupees   # T-2979: the one server money formatter (was 'Rs' text here)

from . import bars as bars_mod
from . import scanner as scanner_mod
from .bars import to_ist
from .config import CORE_ROOT, load_config
from .replay_report import fingerprint, find_data_dir, run_symbol_variants, variant_configs, wilson
from .types import Bar
from .validation import (CONFIG_DIR, INDEX_NAMES, OptionModel, bootstrap_mean, bonferroni, chronological_split, calibration_sessions,
                         holm, intraday_cost, load_validation)
from .warmup import load_minute_history

def strict_split(sessions: Sequence[str], validation: dict, n_hold: int) -> tuple[list, list]:
    """T-346: strictly chronological split. Held-out = the LAST ``n_hold`` sessions that lie after every calibration session;
    development = every session before the first held-out session. No overlap; fewer held-out sessions if fewer exist."""
    ordered = sorted(set(sessions))
    cal = calibration_sessions(validation)
    last_cal = cal[-1] if cal else ""
    cand = [d for d in ordered if d > last_cal]
    hold = cand[-int(n_hold):] if int(n_hold) > 0 else []
    dev = [d for d in ordered if not hold or d < hold[0]]
    return dev, hold


MIN_VERDICT_N = 30                     # below this a held-out cell cannot support any verdict beyond "no edge"
DEFAULT_OUT = "docs/reviews/2026-10/16-variant-replay.md"
DEFAULT_CONFIG_PATH = CONFIG_DIR / "signal_variants.yaml"


def load_variants(path: Optional[Path] = None) -> dict:
    return yaml.safe_load(Path(path or DEFAULT_CONFIG_PATH).read_text(encoding="utf-8")) or {}


# --- indicators on 5m bars ---------------------------------------------------------------------------------------------------
def atr_wilder(bars5: Sequence[Bar], period: int) -> dict:
    """Wilder ATR keyed by the 5m bar's ``ts_open`` (IST). Absent until ``period`` true ranges exist (cross-day, gaps included)."""
    out: dict = {}
    prev_c: Optional[float] = None
    atr: Optional[float] = None
    trs: list[float] = []
    for b in sorted(bars5, key=lambda x: x.ts_open):
        tr = (b.h - b.l) if prev_c is None else max(b.h - b.l, abs(b.h - prev_c), abs(b.l - prev_c))
        prev_c = b.c
        if atr is None:
            trs.append(tr)
            if len(trs) == period:
                atr = sum(trs) / period
        else:
            atr = (atr * (period - 1) + tr) / period
        if atr is not None:
            out[to_ist(b.ts_open)] = atr
    return out


class FiveMin:
    """Completed 5m bars of one symbol (by IST ``ts_open``) with their ATR series, for the trailing exits."""

    def __init__(self, bars_1m: Sequence[Bar], period: int):
        b5 = bars_mod.aggregate(list(bars_1m), "5m")
        self.bars = {to_ist(b.ts_open): b for b in b5}
        self.atr = atr_wilder(b5, period)
        self.period = period


def _closes_five_minute_bar(b: Bar) -> bool:
    """The 1m bar is the last minute of its 5m bucket (T-4121: on the collector's grid of its date, bars.tf_open,
    which reads the session owner; was a copied 09:15 minute count)."""
    t = to_ist(b.ts_open)
    return t == bars_mod.tf_open(t, "5m") + timedelta(minutes=4)


# --- the trade simulator (pure) ---------------------------------------------------------------------------------------------
def simulate(side: str, entry: float, stop: float, minutes: Sequence[Bar], spec: dict, five: Optional[FiveMin] = None) -> Optional[dict]:
    """One trade on the underlying. ``minutes``: CLOSED 1m bars after the trigger close and before the time exit, oldest first.

    -> {"legs": [(fraction, exit_price)], "gross_r", "exit_price" (first leg), "minutes" (to the last exit), "outcome"} or None
    for a degenerate R / no bars (excluded, as in the engine replay). Outcomes: TARGET, STOP, TRAIL (a raised stop was hit), TIME.
    """
    s = 1 if side == "CE" else -1
    r = abs(entry - stop)
    if r <= 0 or (s > 0 and stop > entry) or (s < 0 and stop < entry) or not minutes:
        return None
    kind = spec["kind"]
    start = to_ist(minutes[0].ts_open)
    cur = float(stop)
    best = float(entry)                                  # best price since entry (highest high long / lowest low short)
    partial_done, legs, post5 = False, [], []
    frac = float(spec.get("partial_fraction", 0.5))
    ptarget = entry + s * float(spec.get("partial_r", 1.0)) * r
    target = entry + s * float(spec.get("r", 0.0)) * r
    outcome, last = "TIME", minutes[-1]

    def elapsed(b: Bar) -> float:
        return (to_ist(b.ts_open) + timedelta(minutes=1) - start).total_seconds() / 60.0

    for b in minutes:
        stop_hit = (b.l <= cur) if s > 0 else (b.h >= cur)
        if kind == "target":
            hit = (b.h >= target) if s > 0 else (b.l <= target)
            if stop_hit:
                legs, outcome, last = [(1.0, cur)], "STOP", b
                break
            if hit:
                legs, outcome, last = [(1.0, target)], "TARGET", b
                break
            continue
        if kind == "time":
            if stop_hit:
                legs, outcome, last = [(1.0, cur)], "STOP", b
                break
            continue
        # trailing kinds
        if stop_hit:
            raised = (cur > stop) if s > 0 else (cur < stop)
            rest = 1.0 - (frac if partial_done else 0.0)
            legs = ([(frac, ptarget)] if partial_done else []) + [(rest, cur)]
            outcome, last = ("TRAIL" if raised else "STOP"), b
            break
        if kind == "partial_trail" and not partial_done:
            if (b.h >= ptarget) if s > 0 else (b.l <= ptarget):
                partial_done = True
                cur = max(cur, entry) if s > 0 else min(cur, entry)     # remainder: stop to break-even
                best = float(b.h) if s > 0 else float(b.l)
        best = max(best, b.h) if s > 0 else min(best, b.l)
        if _closes_five_minute_bar(b) and five is not None:
            ts5 = to_ist(b.ts_open) - timedelta(minutes=4)
            fb = five.bars.get(ts5)
            if kind in ("chandelier", "partial_trail") and (kind == "chandelier" or partial_done):
                a = five.atr.get(ts5)
                if a is not None:
                    cand = best - s * float(spec["atr_mult"]) * a
                    cur = max(cur, cand) if s > 0 else min(cur, cand)
            elif kind == "swing_trail" and fb is not None:
                post5.append(fb)
                k = int(spec.get("fractal_bars", 2))
                if len(post5) >= 2 * k + 1:
                    win = post5[-(2 * k + 1):]
                    mid = win[k]
                    others = win[:k] + win[k + 1:]
                    if s > 0 and all(mid.l < o.l for o in others):
                        cur = max(cur, mid.l)
                    elif s < 0 and all(mid.h > o.h for o in others):
                        cur = min(cur, mid.h)
    else:
        last = minutes[-1]
    if not legs:                                          # no exit before the time exit: mark to the last close
        rest = 1.0 - (frac if partial_done else 0.0)
        legs = ([(frac, ptarget)] if partial_done else []) + [(rest, last.c)]
        outcome = "TIME"
    gross = sum(f * s * (px - entry) / r for f, px in legs)
    return {"legs": [(float(f), float(px)) for f, px in legs], "gross_r": gross, "exit_price": float(legs[0][1]),
            "minutes": elapsed(last), "outcome": outcome, "r_price": r}


def cost_legs(entry: float, r_price: float, side: str, legs: Sequence[tuple], block: dict, notional: float) -> tuple[float, float, int]:
    """(cost in R, cost in rupees, units): each leg is its own round trip on its share of ``floor(notional / entry)`` units."""
    units = max(1, int(notional // entry))
    total = 0.0
    shares = [int(round(units * f)) for f, _ in legs]
    if len(legs) > 1:
        shares[-1] = units - sum(shares[:-1])
        if min(shares) <= 0:
            shares = [units] + [0] * (len(legs) - 1)
    else:
        shares = [units]
    for q, (_f, px) in zip(shares, legs):
        if q > 0:
            total += intraday_cost(entry, px, q, "BUY" if side == "CE" else "SELL", block)
    return total / (units * r_price), total, units


# --- per-signal feature extraction -------------------------------------------------------------------------------------------
def build_signal_record(sig: dict, minutes: Sequence[Bar], exits: dict, five: Optional[FiveMin], block: dict, notional: float,
                        option: Optional[OptionModel] = None, symbol: str = "", prior_closes: Optional[Sequence[float]] = None) -> Optional[dict]:
    entry, side = float(sig["entry"]), sig["side"]
    rec = {"session": sig["session"], "symbol": sig["symbol"], "side": side, "close_ist": sig["close_ist"], "entry": entry,
           "rvol": None, "idx_chg": None, "cost0": None, "exits": {}}
    ok = False
    for name, spec in exits.items():
        t = simulate(side, entry, float(sig["invalidation"]), minutes, spec, five)
        if t is None:
            continue
        ok = True
        c_r, c_rs, units = cost_legs(entry, t["r_price"], side, t["legs"], block, notional)
        s = 1 if side == "CE" else -1
        opt = None
        if option is not None and prior_closes is not None and len(t["legs"]) == 1:
            try:
                opt = option.trade(symbol, date.fromisoformat(sig["session"]), prior_closes, datetime.fromisoformat(sig["close_ts"]), side,
                                   entry, t["exit_price"], t["minutes"])
            except Exception:                                  # a malformed row must not stop the report
                opt = None
        rec["exits"][name] = {"gross_r": t["gross_r"], "cost_r": c_r, "net_r": t["gross_r"] - c_r, "win": t["gross_r"] > 0,
                              "outcome": t["outcome"], "minutes": t["minutes"], "opt": opt,
                              "rupees": sum(f * s * (px - entry) for f, px in t["legs"]) * units - c_rs}
        rec["r_price"] = t["r_price"]
    if not ok:
        return None
    rec["cost0"] = cost_legs(entry, rec["r_price"], side, [(1.0, entry)], block, notional)[0]
    return rec


def selected(rec: dict, sel: dict, selection: dict) -> bool:
    """Fail closed: an unknown feature (no volume profile, no index data) means NOT selected."""
    kind = sel["kind"]
    if kind == "rvol_min":
        return rec["rvol"] is not None and rec["rvol"] >= float(sel["value"])
    if kind == "window_end":
        return rec["close_ist"] <= str(sel["value"])
    if kind == "index_aligned":
        return rec["idx_chg"] is not None and (rec["idx_chg"] > 0 if rec["side"] == "CE" else rec["idx_chg"] < 0)
    if kind == "cost_r_max":
        return rec["cost0"] is not None and rec["cost0"] <= float(sel["value"])
    if kind == "all_of":
        return all(selected(rec, selection[k], selection) for k in sel["of"])
    raise ValueError(f"unknown selection kind {kind!r}")


def variant_list(cfg: dict) -> list[tuple[str, str, str]]:
    """(label, selection or 'all', exit): exits on all signals, then every selection under each selection exit. Fixed by the YAML."""
    out = [(f"all @ {e}", "all", e) for e in cfg["exits"]]
    for s in cfg["selection"]:
        for e in cfg["selection_exits"]:
            out.append((f"{s} @ {e}", s, e))
    return out


# --- statistics -------------------------------------------------------------------------------------------------------------
def cell(recs: Sequence[dict], exit_name: str, key: str, samples: int, m: int, alpha: float, seed: int) -> dict:
    rows = [(r["session"], r["exits"][exit_name]) for r in recs if exit_name in r["exits"]]
    n = len(rows)
    if n == 0:
        return {"n": 0}
    wins = [x for _, x in rows if x["win"]]
    loss = [x for _, x in rows if not x["win"]]
    lo_w, hi_w = wilson(len(wins), n)
    nets = [(s, x["net_r"]) for s, x in rows]
    b95 = bootstrap_mean(nets, key, samples, seed)
    bb = bootstrap_mean(nets, key, samples, seed, level=1.0 - alpha / m)
    cost = sum(x["cost_r"] for _, x in rows) / n
    avg_w = sum(x["gross_r"] for x in wins) / len(wins) if wins else 0.0
    avg_l = sum(-x["gross_r"] for x in loss) / len(loss) if loss else 0.0
    be = (avg_l + cost) / (avg_w + avg_l) if (avg_w + avg_l) > 0 else None
    opts = [x["opt"]["net_pct"] for _, x in rows if x["opt"]]
    return {"n": n, "sessions": len({s for s, _ in rows}), "win": len(wins) / n, "wilson": (lo_w, hi_w), "avg_win": avg_w, "avg_loss": avg_l,
            "breakeven": be, "gross": sum(x["gross_r"] for _, x in rows) / n, "cost": cost, "net": sum(v for _, v in nets) / n,
            "ci": (b95["lo"], b95["hi"]), "ci_adj": (bb["lo"], bb["hi"]), "p": b95["p"],
            "opt_n": len(opts), "opt_net": sum(opts) / len(opts) if opts else None,
            "rupees": sum(x["rupees"] for _, x in rows) / n,
            "outcomes": {o: sum(1 for _, x in rows if x["outcome"] == o) for o in ("TARGET", "STOP", "TRAIL", "TIME")}}


def verdict(hold: dict, hold_holm: tuple) -> str:
    """'promising out-of-sample' needs held-out net R > 0, the Bonferroni-adjusted interval above zero AND Holm rejection."""
    if hold.get("n", 0) < MIN_VERDICT_N:
        return "no edge (n < 30: not testable)"
    if hold["net"] > 0 and hold["ci_adj"][0] > 0 and hold_holm[1]:
        return "promising out-of-sample"
    if hold["net"] < 0 and hold["ci"][1] < 0:
        return "negative"
    return "no edge"


# --- driver ------------------------------------------------------------------------------------------------------------------
def _by_day(bars: Sequence[Bar]) -> dict:
    out: dict = defaultdict(list)
    for b in sorted({to_ist(x.ts_open): x for x in bars if bars_mod.in_session(to_ist(x.ts_open))}.values(), key=lambda x: x.ts_open):
        out[to_ist(b.ts_open).date()].append(b)
    return out


class IndexTrend:
    """Change of an index since the previous session's last close, at any closed minute (no look-ahead)."""

    def __init__(self, bars: Sequence[Bar]):
        self.days = _by_day(bars)
        self.keys = {d: [to_ist(b.ts_open) for b in v] for d, v in self.days.items()}
        self.order = sorted(self.days)

    def change(self, close: datetime) -> Optional[float]:
        d = close.date()
        if d not in self.days:
            return None
        i = self.order.index(d)
        if i == 0:
            return None
        prev = self.days[self.order[i - 1]][-1].c
        j = bisect.bisect_right(self.keys[d], close - timedelta(minutes=1)) - 1     # last bar whose open + 1m <= close
        if j < 0 or prev <= 0:
            return None
        return self.days[d][j].c / prev - 1.0


def _parse_clock(s: str) -> time:
    h, m = str(s).split(":")
    return time(int(h), int(m))


def process_symbol(f: Path, bars: Sequence[Bar], cfgs: dict, vcfg: dict, block: dict, notional: float, option: Optional[OptionModel],
                   index: Optional[IndexTrend], scan_cfg) -> tuple[list[dict], set]:
    res = run_symbol_variants(f.stem, list(bars), {"off": cfgs["off"]}, None)["off"]
    if not res.signals:
        return [], set(res.warm_sessions)
    by_day = _by_day(bars)
    ts_day = {d: [to_ist(b.ts_open) for b in v] for d, v in by_day.items()}
    period = max(int(s.get("atr_period", 0)) for s in vcfg["exits"].values())
    five = FiveMin(bars, period)
    exit_t = _parse_clock(vcfg["time_exit"])
    daily_closes = {d: v[-1].c for d, v in by_day.items()}
    has_volume = any(b.v > 0 for b in bars)
    profiles: dict = {}
    out = []
    for sig in res.signals:
        close = datetime.fromisoformat(sig["close_ts"])
        day = close.date()
        lo = bisect.bisect_left(ts_day[day], close)
        hi = bisect.bisect_left(ts_day[day], close.replace(hour=exit_t.hour, minute=exit_t.minute, second=0, microsecond=0))
        minutes = by_day[day][lo:hi]
        prior = [c for k, c in sorted(daily_closes.items()) if k < day]
        rec = build_signal_record(sig, minutes, vcfg["exits"], five, block, notional, option, bars[0].symbol, prior)
        if rec is None:
            continue
        if has_volume:
            if day not in profiles:
                profiles[day] = scanner_mod.build_rvol_profile([b for d in by_day if d < day for b in by_day[d]], day,
                                                               scan_cfg.rvol_sessions, scan_cfg.rvol_min_sessions)
            closed = scanner_mod.closed_before(by_day[day], close)
            rec["rvol"] = scanner_mod.rvol_at(profiles[day], closed, close)
        rec["idx_chg"] = index.change(close) if index is not None else None
        out.append(rec)
    return out, set(res.warm_sessions)


def _pct(x: Optional[float], d: int = 1) -> str:
    return "n/a" if x is None else f"{100 * x:.{d}f}%"


def _num(x: Optional[float], d: int = 3) -> str:
    return "n/a" if x is None else f"{x:+.{d}f}"


def _table(head: Sequence[str], rows: Sequence[Sequence]) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
                     + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows])


def build_report(*, vcfg: dict, variants: Sequence[tuple], cells: dict, adj: dict, verdicts: dict, dev: Sequence[str], hold: Sequence[str],
                 calibration: Sequence[str], n_signals: int, n_stock: int, n_rvol: int, n_index: int, notional: float, costs_cfg: dict,
                 yaml_sha: str, costs_sha: str, vcfg_sha: str, data_dir: str, data_fp: str, args_line: str, elapsed_s: float,
                 samples: int, m: int) -> str:
    out: list[str] = []
    w = out.append
    eq = costs_cfg["equity_intraday"]
    w("# data collector variants: exits, selection, vehicle (T-316) - REPLAY, UNPROVEN, observe-only\n")
    w("> **Status: REPLAY data on about two months of one market regime. Not live recommendations. Nothing here is promoted, enabled "
      "or changed: the engine stays in observe mode and the backtest gate stays shadow. Every variant and parameter was fixed in "
      f"`core/config/signal_variants.yaml` (sha256 `{vcfg_sha}`) before any result was read; nothing was tuned. The option leg is "
      "MODELLED, never real premiums.**\n")
    promising = [v for v in variants if verdicts[v[0]] == "promising out-of-sample"]
    w("## 1. Verdict (computed from the data below)\n")
    if promising:
        w("Variants meeting the bar (held-out net R after costs > 0, Bonferroni-adjusted bootstrap interval above zero AND Holm "
          f"rejection over all {m} variants): " + ", ".join(f"`{v[0]}`" for v in promising) + ". They are hypotheses for a human to "
          "review; nothing is promoted automatically.\n")
    else:
        w(f"**None qualifies.** No variant has a held-out expectancy after costs that is positive with its interval above zero after the "
          f"multiple-testing adjustment over all {m} variants (Holm, Bonferroni). Nothing is promoted.\n")
    rows = []
    for lab, s, e in variants:
        d, h = cells[("dev", lab)], cells[("hold", lab)]
        rows.append([f"`{lab}`", verdicts[lab], d.get("n", 0), _num(d.get("net")), h.get("n", 0), _num(h.get("net")),
                     f"[{_num(h['ci'][0])}, {_num(h['ci'][1])}]" if h.get("n") else "n/a",
                     f"{adj[('hold', lab)][0]:.4f}" if ('hold', lab) in adj else "n/a"])
    w(_table(["Variant (selection @ exit)", "Verdict", "n dev", "Net R dev", "n held-out", "Net R held-out", "Held-out 95% CI",
              "Holm p (held-out)"], rows) + "\n")
    w("## 2. What was run (fixed up front)\n")
    w("- **Signals:** the committed `signal_engine.yaml` rules replayed by `collector.replay_report` with the pre-filter OFF "
      f"(the baseline family of T-301): {n_signals} measurable signals, of which {n_stock} on single stocks; relative volume is known "
      f"for {n_rvol} of them (indices carry no volume: not selected by the volume filters), NIFTY 50 trend is known for {n_index}.")
    w("- **Trade:** enter at the trigger 5m close; initial stop = engine invalidation (R = |entry - stop|); CE = long, PE = short on "
      "the underlying (cash/futures-like: no theta, equity intraday costs). Intra-bar ties = stop. Trailing stops move only on COMPLETED 5m "
      f"bars, only in the favourable direction; open trades close at the last 1m close before {vcfg['time_exit']} IST.")
    w("- **Exits:** " + "; ".join(f"`{k}` = {v}" for k, v in vcfg["exits"].items()) + ".")
    w("- **Selection:** " + "; ".join(f"`{k}` = {v}" for k, v in vcfg["selection"].items()) + f"; each is evaluated under `{'`, `'.join(vcfg['selection_exits'])}`. "
      "India VIX / volatility regime: " + ("not tested - no VIX series in the cached history (no proxy invented)." if vcfg.get("vix_regime") == "unavailable" else "see config."))
    w(f"- **Costs (underlying), `costs.yaml` `equity_intraday` as_of `{costs_cfg.get('as_of')}`, hash `{costs_sha}`:** brokerage "
      f"{eq['brokerage']['pct_per_order']}% per order capped at {rupees(eq['brokerage']['cap_rupees_per_order'])}, STT {eq['stt_sell_pct']}% sell, "
      f"exchange {eq['nse_txn_pct']}%, SEBI {rupees(eq['sebi_rupees_per_crore'])}/crore, stamp {eq['stamp_buy_pct']}% buy, GST {eq['gst_pct']}%, slippage "
      f"{eq['slippage_pct_per_side']}% per side (UNCALIBRATED; the equity tariff was recalled, not re-fetched). Units = floor({rupees(notional)} / entry); "
      "cost in R = cost / (units x R). A partial exit is costed as two round trips.")
    w(f"- **Split:** development {len(dev)} sessions ({dev[0] if dev else 'n/a'} to {dev[-1] if dev else 'n/a'}); held out {len(hold)} sessions "
      f"({hold[0] if hold else 'n/a'} to {hold[-1] if hold else 'n/a'}); calibration sessions {', '.join(calibration) or 'none'} can never be held out; held-out = the last N sessions strictly after every calibration and development session (T-346), so the ranges never overlap. "
      "The held-out period is evaluated once, here.")
    w(f"- **Statistics:** Wilson 95% for win rates; session-clustered bootstrap ({samples} resamples, seed {vcfg['bootstrap']['seed']}) for mean net R: 95% interval, "
      f"plus the Bonferroni-adjusted interval at level 1 - {vcfg['alpha']}/{m}. One-sided p ('net expectancy <= 0'), Holm over all {m} variants, separately for "
      "development and held-out. Signals of one session are correlated; intervals remain optimistic about independence.\n")
    w("## 3. Break-even arithmetic (why wider targets can help, and why they still need a real win rate)\n")
    w("With a win paying W (in R), a loss costing L (1 R at the stop) and a round-trip cost c (in R), break-even win rate p* = (L + c) / (W + L). "
      "For a fixed target T it is (1 + c) / (T + 1): it FALLS as T grows. At the measured c = 0.49 R (T-301):\n")
    rows = []
    for t in (1.0, 1.5, 2.0, 3.0):
        rows.append([f"{t:g}R", _pct(1 / (t + 1)), _pct((1 + 0.49) / (t + 1)), _pct((1 + 0.49) / (t + 1) - 1 / (t + 1))])
    w(_table(["Target T", "Break-even win rate, no cost", "Break-even with c = 0.49 R", "Cost penalty"], rows) + "\n")
    w("The catch: a wider target is also hit less often. Whether it pays depends on the observed win rate against the break-even rate in the tables below, "
      "not on the arithmetic alone. Cost R is per trade and does not shrink with the target; it shrinks only when R (the stop distance) is wider relative to "
      "price, which is what the `cost_to_risk` selection tests.\n")
    w("## 4. Results after costs (underlying, MODELLED costs)\n")
    head = ["Variant", "n", "Sessions", "Win rate [Wilson 95%]", "Avg win R", "Avg loss R", "Break-even win rate", "Gross R", "Cost R", "Net R",
            "Net R 95% CI", "Bonferroni CI", "Holm p", "Net Rs/trade"]
    for per, lab in (("dev", "Development"), ("hold", "HELD-OUT final period")):
        w(f"### {lab}\n")
        rows = []
        for v, s, e in variants:
            c = cells[(per, v)]
            if not c.get("n"):
                rows.append([f"`{v}`", 0] + ["n/a"] * (len(head) - 2))
                continue
            rows.append([f"`{v}`", c["n"], c["sessions"], f"{_pct(c['win'])} [{_pct(c['wilson'][0])} - {_pct(c['wilson'][1])}]", _num(c["avg_win"], 2),
                         _num(c["avg_loss"], 2).lstrip("+"), _pct(c["breakeven"]), _num(c["gross"]), f"{c['cost']:.3f}", _num(c["net"]),
                         f"[{_num(c['ci'][0])}, {_num(c['ci'][1])}]", f"[{_num(c['ci_adj'][0])}, {_num(c['ci_adj'][1])}]",
                         f"{adj[(per, v)][0]:.4f}", f"{c['rupees']:+.0f}"])
        w(_table(head, rows) + "\n")
    w("### Exit mix (held-out): how trades ended\n")
    rows = [[f"`{v}`"] + [cells[('hold', v)]["outcomes"][o] for o in ("TARGET", "STOP", "TRAIL", "TIME")] for v, _, _ in variants if cells[("hold", v)].get("n")]
    w(_table(["Variant", "TARGET", "STOP", "TRAIL", "TIME"], rows) + "\n")
    w("## 5. Vehicle: modelled option (descriptive, outside the multiple-testing family)\n")
    w("Black-Scholes at-the-money premium as in T-301 (`backtest.yaml` `engine.modelled`, IV = realised-vol proxy), bought at the trigger close and sold when the "
      "underlying reaches the variant's exit price; option costs without the flat per-lot brokerage. Misses IV change, skew and real spreads. "
      "Partial exits have no single option exit and are not modelled. Percent of premium, mean net per trade.\n")
    rows = []
    for v, s, e in variants:
        d, h = cells[("dev", v)], cells[("hold", v)]
        rows.append([f"`{v}`", d.get("opt_n", 0), f"{_num(d.get('opt_net'), 2)}%" if d.get("opt_net") is not None else "n/a", h.get("opt_n", 0),
                     f"{_num(h.get('opt_net'), 2)}%" if h.get("opt_net") is not None else "n/a"])
    w(_table(["Variant", "n dev", "Net % of premium dev", "n held-out", "Net % of premium held-out"], rows) + "\n")
    w("## 6. Limitations\n")
    for line in (
            "About two months of one regime; autocorrelated signals; a short held-out window with wide intervals: 'no edge' there means 'not shown', not 'disproved'.",
            "Equity costs use an uncalibrated slippage estimate and a recalled tariff; the option leg is modelled. Index rows would use the equity block as a proxy.",
            "No parameter was optimised; all values are textbook defaults fixed beforehand. A variant changed after this run is a new experiment and enlarges the family.",
            "Stops fill at the stop price (no gap/slippage beyond the cost model); trailing stops update on completed 5m bars only.",
            "Relative volume uses the engine's time-of-day profile (10 sessions, at least 5); symbols with fewer sessions or no volume are never selected.",
            "Replay results are comparison evidence, not verified broker executions."):
        w(f"- {line}")
    w("\n## 7. Reproducibility\n")
    w("```")
    w(args_line)
    w("```")
    w(f"- signal_engine.yaml sha256 `{yaml_sha}`; signal_variants.yaml `{vcfg_sha}`; costs.yaml `{costs_sha}`; data `{data_dir}` fingerprint `{data_fp}`; elapsed {elapsed_s:.0f}s.\n")
    w("**The engine stays observe-only. This report changes no engine value, no gate and no config; the lead and the user decide.**")
    return "\n".join(out).rstrip() + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--data-dir")
    ap.add_argument("--config")
    ap.add_argument("--variants-config")
    ap.add_argument("--symbols", nargs="*")
    ap.add_argument("--bootstrap-samples", type=int)
    args = ap.parse_args(argv)
    t0 = _time.monotonic()
    vpath = Path(args.variants_config or DEFAULT_CONFIG_PATH)
    vcfg = load_variants(vpath)
    cfg = load_config(args.config)
    cfgs = variant_configs(cfg)
    costs = option_charges.load_costs()   # the one costs.yaml reader
    block = costs["equity_intraday"]
    bt = yaml.safe_load((CONFIG_DIR / "backtest.yaml").read_text(encoding="utf-8"))
    notional = float(vcfg.get("sizing_notional_rupees") or bt["engine"]["equity"]["notional_rupees"])
    try:
        option: Optional[OptionModel] = OptionModel(bt, costs)
    except Exception:
        option = None
    data_dir = find_data_dir(args.data_dir)
    files = sorted(data_dir.glob("*.json"))
    index = None
    idx_file = data_dir / (str(vcfg["selection"]["index_trend"]["index"]).replace(" ", "_") + ".json")
    if idx_file.exists():
        ib = load_minute_history(idx_file, date(2100, 1, 1))
        index = IndexTrend(ib) if ib else None
    if args.symbols:
        want = {s.upper().replace(" ", "_") for s in args.symbols}
        files = [f for f in files if f.stem.upper() in want]
    if not files:
        raise SystemExit("no symbol files selected")
    recs: list[dict] = []
    warm: set = set()
    for f in files:
        bars = load_minute_history(f, date(2100, 1, 1))
        if not bars:
            continue
        r, wset = process_symbol(f, bars, cfgs, vcfg, block, notional, option, index, cfg.scanner)
        recs.extend(r)
        warm |= wset
    validation = load_validation()
    dev, hold = strict_split(sorted(warm), validation, int(vcfg.get("split", {}).get("heldout_sessions", 8)))
    variants = variant_list(vcfg)
    m = len(variants)
    S = int(args.bootstrap_samples or vcfg["bootstrap"]["samples"])
    seed, alpha = int(vcfg["bootstrap"]["seed"]), float(vcfg["alpha"])
    cells: dict = {}
    for per, ses in (("dev", set(dev)), ("hold", set(hold))):
        for lab, s, e in variants:
            use = [r for r in recs if r["session"] in ses and (s == "all" or selected(r, vcfg["selection"][s], vcfg["selection"]))]
            cells[(per, lab)] = cell(use, e, f"{per}|{lab}", S, m, alpha, seed)
    adj: dict = {}
    verdicts: dict = {}
    for per in ("dev", "hold"):
        pv = {lab: cells[(per, lab)].get("p") for lab, _, _ in variants}
        h = holm(pv, alpha)
        bon = bonferroni(pv, alpha)
        for lab in pv:
            if lab in h:
                adj[(per, lab)] = (h[lab][0], h[lab][1], bon[lab][0])
            else:
                adj[(per, lab)] = (1.0, False, 1.0)
    for lab, _, _ in variants:
        verdicts[lab] = verdict(cells[("hold", lab)], (adj[("hold", lab)][0], adj[("hold", lab)][1]))
    yaml_path = Path(args.config) if args.config else None
    from .config import DEFAULT_CONFIG
    ypath = yaml_path or Path(DEFAULT_CONFIG)
    cmd = ("python -m collector.variants --out " + args.out + (f" --data-dir \"{args.data_dir}\"" if args.data_dir else "")
           + (" --symbols " + " ".join(args.symbols) if args.symbols else ""))
    text = build_report(
        vcfg=vcfg, variants=variants, cells=cells, adj=adj, verdicts=verdicts, dev=dev, hold=hold, calibration=calibration_sessions(validation),
        n_signals=len(recs), n_stock=sum(1 for r in recs if r["symbol"].replace("_", " ") not in INDEX_NAMES), n_rvol=sum(1 for r in recs if r["rvol"] is not None),
        n_index=sum(1 for r in recs if r["idx_chg"] is not None), notional=notional, costs_cfg=costs,
        yaml_sha=hashlib.sha256(ypath.read_bytes()).hexdigest()[:16], costs_sha=costs["config_version"],
        vcfg_sha=hashlib.sha256(vpath.read_bytes()).hexdigest()[:16], data_dir=str(data_dir).replace("\\", "/"), data_fp=fingerprint(files),
        args_line="cd /mnt/d/Projects/MarketMind/core && /opt/marketmind/mia/.venv/bin/" + cmd, elapsed_s=_time.monotonic() - t0, samples=S, m=m)
    out = Path(args.out)
    if not out.is_absolute():
        out = CORE_ROOT.parent / out
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print(f"wrote {out} ({len(recs)} signals, {m} variants, {_time.monotonic() - t0:.0f}s)")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
