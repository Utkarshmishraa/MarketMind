"""T-3232 (owner 8 Nov 2026): "do we have HH and LL setup in backtest?" Higher highs / higher lows (swing or market structure) tested as a rule on F&O
stocks (day and 15-minute candles, pooled) and NIFTY 50 / NIFTY BANK (day, 15- and 5-minute), and the live checks' own value read from recorded cards.
RESEARCH ONLY, paper, not advice: no Kite, read-only on an after-close copy, nothing here changes a live rule. Development sessions only; the S2 holdout and
embargo are cut before any candle exists (``double_top_bottom_study.instrument_inputs``); nothing spends a holdout.

Everything is fixed in ``backtest/studies/t3232_swing_structure_preregistration.json`` (written before any run; its digest is the config version of every
recorded try). Source: Dow theory, StockCharts ChartSchool (retrieved 8 Nov 2026): an uptrend is rising peaks and rising troughs; a downtrend turns once a
higher low forms and the advance off it passes the previous reaction high.

The swing rule is the card's own (``ideas.ideas.confirmation._swing_structure``: a swing high above the bar on each side, the last two swing highs and lows of
the last 36 bars); ``swing_structure`` below is that rule over a whole series at once, checked bar by bar against the live function in the tests.

The research-rule registry (T-3231) can call two plain functions: ``swing_structure(high, low, k, lookback)`` (the per-bar state) and
``signals(series, reading, setup)`` (the entry signal bars, long on the series given; a short is the same call on ``Series.mirror()``).

    python -m backtest.tools.swing_structure_study run --data <after-close copy> --work <dir> --workers 4 --out <json> --txt <txt> [--record]
    python -m backtest.tools.swing_structure_study live --data <after-close copy> --from 2026-11-03 --to 2026-11-06 --out <json>
"""
from __future__ import annotations

import argparse
import json
import pickle
import sys
import zlib
from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from backtest.tools import double_top_bottom_study as dt
from backtest.tools import study_resources

TICKET = "T-3232"
STUDY = "backtest.tools.swing_structure_study"
FAMILY = "SWING_STRUCTURE"
PREREG_PATH = Path(__file__).resolve().parents[1] / "studies" / "t3232_swing_structure_preregistration.json"
LABEL = ("RESEARCH ONLY, paper, not advice. Development sessions only (no holdout read). UNDERLYING = points after the dated futures charges of config/costs.yaml. "
         "MODELLED = Black-Scholes option premium at the engine's modelled IV, an UPPER BOUND, never a recorded price. Universe: today's F&O stocks "
         "(survivorship in every stock figure). Every value is a PARAMETER UNDER TEST.")

INDEX_TFS, STOCK_TFS = ("day", 15, 5), ("day", 15)
SIDES = ((1, "long", "CE"), (-1, "short", "PE"))
SETUPS = ("continuation", "turn")
MIN_RISK_ATR = 0.2                    # a stop closer than this many ATRs of the timeframe is no trade
STRESS_PCT_SIDE = {0: 0.01, 1: 0.05}  # % of price a side on top of the charges (index, stock): UNMEASURED, stated
FALLBACK_NOTIONAL = 500_000.0         # rupees, a stock day with no dated lot (charges only)
MIN_T, SMALL_T = 3.0, 2.0
SEED = 3232
OUTCOMES = ("STOP", "SWING", "TIME")
COLS = ("session", "net_r", "stress_r", "ctrl_r", "outcome", "opt_pct", "opt_rs", "risk_atr")


@dataclass(frozen=True)
class Reading:
    k: int = 1
    lookback: int = 36
    stop_atr: float = 0.0
    exit: str = "swing"        # "swing": stop, next swing break or time; "time": stop or time
    hold: int = 20             # sessions, daily only


PRIMARY = Reading()
READINGS: dict[str, Reading] = {
    "primary": PRIMARY, "k2": replace(PRIMARY, k=2), "lookback24": replace(PRIMARY, lookback=24), "lookback60": replace(PRIMARY, lookback=60),
    "stop0.25atr": replace(PRIMARY, stop_atr=0.25), "exit_time": replace(PRIMARY, exit="time"),
    "hold10": replace(PRIMARY, hold=10), "hold40": replace(PRIMARY, hold=40),
}
DAILY_ONLY = ("hold10", "hold40")


def readings_for(tf) -> dict[str, Reading]:
    return {k: v for k, v in READINGS.items() if tf == "day" or k not in DAILY_ONLY}


# ------------------------------------------------------------------------------------------------- pure: the structure

def pivots(x: np.ndarray, k: int) -> np.ndarray:
    """Indices j with x[j] strictly above every x of the k bars before and the k bars after (a swing high; a swing low: call with -low)."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 2 * k + 1:
        return np.zeros(0, dtype=np.int64)
    ok = np.ones(n - 2 * k, dtype=bool)
    mid = x[k:n - k]
    for d in range(1, k + 1):
        ok &= mid > x[k - d:n - k - d]
        ok &= mid > x[k + d:n - k + d]
    return np.nonzero(ok)[0].astype(np.int64) + k


def _last_two(p: np.ndarray, x: np.ndarray, first_ok: np.ndarray, last_ok: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per bar: the level of the last and the one-before-last pivot of ``p`` inside [first_ok, last_ok] (NaN when missing)."""
    n = len(first_ok)
    last, prev = np.full(n, np.nan), np.full(n, np.nan)
    if not len(p):
        return last, prev
    a = np.searchsorted(p, last_ok, "right") - 1
    has1 = a >= 0
    has1[has1] &= p[a[has1]] >= first_ok[has1]
    last[has1] = x[p[a[has1]]]
    has2 = has1 & (a >= 1)
    has2[has2] &= p[a[has2] - 1] >= first_ok[has2]
    prev[has2] = x[p[a[has2] - 1]]
    return last, prev


def swing_structure(high, low, k: int = 1, lookback: int = 36) -> dict[str, np.ndarray]:
    """The card's swing structure (confirmation._swing_structure) at every bar i, from bars 0..i only. ``state`` +1 UP (last swing high and last swing low
    above the ones before), -1 DOWN (neither above), 0 MIXED or unknown; ``known``: two swing highs and two swing lows in the last ``lookback`` bars;
    ``last_high`` / ``prev_high`` / ``last_low`` / ``prev_low``: their levels; ``latest_low``: the latest swing low known by i (no window: the trailing exit).
    A swing is known only k bars after it."""
    h, l = np.asarray(high, dtype=float), np.asarray(low, dtype=float)
    n = len(h)
    i = np.arange(n)
    first_ok = np.maximum(0, i - lookback + 1) + k
    last_ok = i - k
    ph, pl = pivots(h, k), pivots(-l, k)
    last_high, prev_high = _last_two(ph, h, first_ok, last_ok)
    last_low, prev_low = _last_two(pl, l, first_ok, last_ok)
    known = np.isfinite(prev_high) & np.isfinite(prev_low)
    with np.errstate(invalid="ignore"):
        hh, hl = last_high > prev_high, last_low > prev_low
    state = np.where(hh & hl, 1, np.where(~hh & ~hl, -1, 0)).astype(np.int8)
    state[~known] = 0
    latest_low, _ = _last_two(pl, l, np.zeros(n, dtype=np.int64), last_ok)
    return {"state": state, "known": known, "last_high": last_high, "prev_high": prev_high, "last_low": last_low, "prev_low": prev_low, "latest_low": latest_low}


def signals(s: dt.Series, r: Reading, setup: str, st: dict | None = None) -> np.ndarray:
    """Signal bars t (long on ``s``): the close crosses above the window's last swing high, and CONTINUATION: the structure is UP at t; TURN: the last
    decided structure before t was DOWN and the last swing low is above the one before (a higher low formed), the first such bar of each DOWN spell."""
    st = st if st is not None else swing_structure(s.h, s.l, r.k, r.lookback)
    c, lh = s.c, st["last_high"]
    n = len(c)
    if n < 2:
        return np.zeros(0, dtype=np.int64)
    with np.errstate(invalid="ignore"):
        cross = np.zeros(n, dtype=bool)
        cross[1:] = np.isfinite(lh[1:]) & (c[1:] > lh[1:]) & (c[:-1] <= lh[1:])
    if setup == "continuation":
        return np.nonzero(cross & st["known"] & (st["state"] == 1))[0].astype(np.int64)
    decided = np.where(st["known"], st["state"], 0)
    idx = np.where(decided != 0, np.arange(n), -1)
    np.maximum.accumulate(idx, out=idx)
    prior = np.zeros(n, dtype=np.int8)            # the last decided state strictly before t
    prior[1:] = np.where(idx[:-1] >= 0, decided[np.maximum(idx[:-1], 0)], 0)
    spell = np.cumsum(np.concatenate(([0], (prior[1:] != prior[:-1]).astype(np.int64))))
    with np.errstate(invalid="ignore"):
        cond = cross & (prior == -1) & (st["last_low"] > st["prev_low"])
    out, used = [], set()
    for t in np.nonzero(cond)[0]:
        if spell[t] not in used:
            used.add(spell[t])
            out.append(int(t))
    return np.array(out, dtype=np.int64)


def walk(s: dt.Series, e: int, last: int, stop: float, trail: np.ndarray | None) -> tuple[int, float, str]:
    """(exit bar, exit price, outcome), long from s.o[e]: the stop (an open beyond it fills at that open; touched intrabar at the stop), else a close
    under ``trail`` (the latest known swing low) exits at the next bar's open, else the close of ``last``."""
    for b in range(e, last + 1):
        if b > e and s.o[b] <= stop:
            return b, float(s.o[b]), "STOP"
        if s.l[b] <= stop:
            return b, float(stop), "STOP"
        if trail is not None and b < last and np.isfinite(trail[b]) and s.c[b] < trail[b]:
            return b + 1, float(s.o[b + 1]), "SWING"
    return last, float(s.c[last]), "TIME"


def plan(s: dt.Series, r: Reading, t: int, stop: float) -> tuple[int, int, str | None]:
    """(entry bar, last bar, why not traded) for a signal at bar t with this stop."""
    e = t + 1
    n = len(s.c)
    if e >= n or (s.intraday and (not s.entry_ok[t] or s.session[e] != s.session[t])):
        return e, -1, "late or next session"
    last = int(s.exit_last[e]) if s.intraday else e + r.hold - 1
    if last >= n or last < e:
        return e, -1, "runs past the data"
    a = s.atr[t]
    if not np.isfinite(stop) or not np.isfinite(a) or a <= 0:
        return e, -1, "no ATR yet"
    if s.o[e] <= stop:
        return e, -1, "gapped past the stop"
    if s.o[e] - stop < MIN_RISK_ATR * a:
        return e, -1, "stop under 0.2 ATR"
    return e, last, None


def trades(s: dt.Series, r: Reading, setup: str, st: dict | None = None) -> tuple[list[dict], dict]:
    """The trades of one reading and setup, one at a time, long on ``s``; and the signals not traded, counted."""
    st = st if st is not None else swing_structure(s.h, s.l, r.k, r.lookback)
    sig = signals(s, r, setup, st)
    trail = st["latest_low"] if r.exit == "swing" else None
    rows, busy = [], -1
    skipped: dict[str, int] = defaultdict(int)
    for t in sig:
        t = int(t)
        if t + 1 <= busy:
            skipped["already in a trade"] += 1
            continue
        stop = st["last_low"][t] - r.stop_atr * s.atr[t]
        e, last, why = plan(s, r, t, stop)
        if why:
            skipped[why] += 1
            continue
        xi, price, outcome = walk(s, e, last, float(stop), trail)
        busy = xi
        entry = float(s.o[e])
        rows.append({"signal": t, "entry_i": e, "exit_i": xi, "entry": entry, "exit": price, "stop": float(stop), "outcome": outcome,
                     "points": price - entry, "risk": entry - float(stop), "risk_atr": (entry - float(stop)) / float(s.atr[t]),
                     "session": int(s.session[e]), "exit_session": int(s.session[xi]), "exit_at_open": bool(outcome != "TIME" and price == s.o[xi] and xi > e),
                     "slot": int(s.slot[t])})
    return rows, {"signals": int(len(sig)), **skipped}


def control_pools(s: dt.Series) -> dict[int, np.ndarray]:
    """Per clock slot (0 on daily bars): the bars that may be a control signal."""
    ok = np.isfinite(s.atr) & (s.atr > 0)
    if s.intraday:
        ok &= s.entry_ok
    idx = np.nonzero(ok[:-1])[0] if len(ok) > 1 else np.zeros(0, dtype=np.int64)
    return {int(k): idx[s.slot[idx] == k] for k in np.unique(s.slot[idx])}


def control_trade(s: dt.Series, r: Reading, row: dict, pools: dict, trail: np.ndarray | None, rng: np.random.Generator, tries: int = 10) -> dict | None:
    """The same-time random control of one trade: a random bar of another session at the same clock slot, the same risk in ATR units, the same exits."""
    pool = pools.get(row["slot"])
    if pool is None or not len(pool):
        return None
    for _ in range(tries):
        t = int(pool[rng.integers(len(pool))])
        if s.session[t] == s.session[row["signal"]]:
            continue
        stop = float(s.o[t + 1] - row["risk_atr"] * s.atr[t])
        e, last, why = plan(s, r, t, stop)
        if why:
            continue
        xi, price, outcome = walk(s, e, last, stop, trail)
        return {"entry": float(s.o[e]), "points": price - float(s.o[e]), "risk": float(s.o[e]) - stop, "session": int(s.session[e])}
    return None


# ------------------------------------------------------------------------------------------------- costs

def fee_points(px: dt.Prices, session: int, spot: float) -> float:
    """One futures round trip in points at ``spot`` (config/costs.yaml, the entry date's schedule, one dated lot; a stock day with no lot: FALLBACK_NOTIONAL)."""
    from backtest import ema_cross_cuts as ec
    from backtest.tools.tomorrow_watchlist_stretch_study import fee_pct
    di = px.day_index.get(session)
    lot = px.lot(di) if di is not None else None
    notional = spot * lot if lot else FALLBACK_NOTIONAL
    return fee_pct(px.costs, ec.from_day(session), notional) / 100 * spot


def cell_rows(s: dt.Series, r: Reading, setup: str, side: int, px: dt.Prices, group: int, price_option: bool, rng: np.random.Generator,
              st: dict | None = None) -> tuple[np.ndarray, dict]:
    """The trades of one cell as an array of COLS (prices on the side's series), each with its control and (primary) its modelled option."""
    st = st if st is not None else swing_structure(s.h, s.l, r.k, r.lookback)
    rows, skipped = trades(s, r, setup, st)
    trail = st["latest_low"] if r.exit == "swing" else None
    pools = control_pools(s) if rows else {}
    out = np.full((len(rows), len(COLS)), np.nan)
    stress = STRESS_PCT_SIDE[group] / 100
    for k, row in enumerate(rows):
        spot = abs(row["entry"])
        fee = fee_points(px, row["session"], spot)
        net = row["points"] - fee
        out[k, :4] = row["session"], net / row["risk"], (net - 2 * stress * spot) / row["risk"], np.nan
        out[k, 4] = OUTCOMES.index(row["outcome"])
        out[k, 7] = row["risk_atr"]
        ctl = control_trade(s, r, row, pools, trail, rng)
        if ctl is not None:
            out[k, 3] = (ctl["points"] - fee_points(px, ctl["session"], abs(ctl["entry"]))) / ctl["risk"]
        if price_option:
            got = dt.price_trade(row, s, px, side)
            out[k, 5], out[k, 6] = got["opt_pct"], got["opt_rs"]
    return out, skipped


# ------------------------------------------------------------------------------------------------- one instrument

def instrument_cells(block: dict, group: int, tfs: tuple, seed: int) -> dict:
    """Every cell of one instrument: {(tf, side word, setup, reading): (rows, skipped)}."""
    px, out = block["prices"], {}
    for tf in tfs:
        base = block["series"].get(tf)
        if base is None or len(base.c) < 100:
            continue
        for side, word, _ in SIDES:
            s = base if side == 1 else base.mirror()
            for rname, r in readings_for(tf).items():
                st = swing_structure(s.h, s.l, r.k, r.lookback)
                for setup in SETUPS:
                    rng = np.random.default_rng([seed, zlib.crc32(f"{tf}|{word}|{setup}|{rname}".encode())])
                    out[(str(tf), word, setup, rname)] = cell_rows(s, r, setup, side, px, group, rname == "primary", rng, st)
    return out


_CTX: dict = {}


def _init(data: str) -> None:
    from backtest.tools import ema_cross_timeframes_study as study
    from backtest.tools import owner_method_study as om
    from option_charges import load_costs
    import shared.session
    study.lower_priority()
    ctx, cache, windows, root = om.load_context(Path(data))
    _CTX.update(ctx=ctx, cache=cache, windows=windows, root=root, costs=load_costs(), schedule=shared.session.load())


def _job(job: tuple) -> str:
    """One instrument to ``target`` (a pickle of its cells)."""
    from backtest.tools.setup_search import wait_for_memory
    symbol, root_name, group, target, seed = job
    wait_for_memory()
    tfs = INDEX_TFS if group == 0 else STOCK_TFS
    block = dt.instrument_inputs(_CTX["ctx"], _CTX["cache"], _CTX["windows"], symbol, root_name, group, tfs, _CTX["costs"], _CTX["schedule"])
    cells = instrument_cells(block, group, tfs, seed) if block else {}
    payload = {"symbol": symbol, "group": group, "range": block["range"] if block else None, "cells": cells}
    tmp = Path(target).with_suffix(".tmp")
    tmp.write_bytes(pickle.dumps(payload))
    tmp.replace(target)
    return f"{symbol}: {sum(len(v[0]) for v in cells.values())} trades"


def run_cells(data: Path, work: Path, workers: int, symbols: list[str] | None = None) -> None:
    import multiprocessing as mp
    from backtest.core import file_name
    from backtest.tools import ema_cross_timeframes_study as study
    _init(str(data))
    target = work / "cells"
    target.mkdir(parents=True, exist_ok=True)
    names = study.universe(_CTX["cache"], _CTX["root"])
    keep = set(dt_index_names())
    jobs = [(s, r, g, str(target / f"{file_name(s)}.pkl"), SEED + k) for k, (s, r, g) in enumerate(names)
            if (g == 1 or s in keep) and (not symbols or s in symbols) and not (target / f"{file_name(s)}.pkl").exists()]
    w = _CTX["windows"]
    (work / "windows.json").write_text(json.dumps({"range": w["range"], "holdout_from": w["holdout_from"], "development": sorted(w["development"])}), encoding="utf-8")
    ctx = mp.get_context("fork" if sys.platform != "win32" else "spawn")
    workers = study_resources.announce(workers, data, work)   # T-3137: CPUs and free memory
    with ctx.Pool(workers, initializer=_init, initargs=(str(data),), maxtasksperchild=10) as pool:
        for line in pool.imap_unordered(_job, jobs):
            print(line, flush=True)


def dt_index_names() -> list[str]:
    from backtest.tools import index_study_common as ix
    return list(ix.INSTRUMENTS)


# ------------------------------------------------------------------------------------------------- reading the cells

def welch(a: np.ndarray, b: np.ndarray) -> float | None:
    a, b = a[np.isfinite(a)], b[np.isfinite(b)]
    if len(a) < 3 or len(b) < 3:
        return None
    se = (a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b)) ** 0.5
    return float((a.mean() - b.mean()) / se) if se > 0 else None


def summarise(x: np.ndarray, half_cut: int, words: dict[int, str], years: float, signals: int) -> dict:
    from backtest import ema_cross_cuts as ec
    out = {"signals": signals, "trades": int(len(x)), "per_year": round(len(x) / max(years, 1e-9), 1)}
    if not len(x):
        return out
    g = x[:, 0].astype(np.int64)
    r = x[:, 1]
    mean, t = dt.cluster_t(r, g)
    first, second = g < half_cut, g >= half_cut
    ctrl, opt, rs = x[:, 3], x[:, 5], x[:, 6]
    out.update({
        "net_r": round(mean, 3), "t": None if t is None else round(t, 2), "stress_r": round(float(x[:, 2].mean()), 3),
        "win_pct": round(100 * float((r > 0).mean()), 1),
        "half1_r": round(float(r[first].mean()), 3) if first.any() else None, "half2_r": round(float(r[second].mean()), 3) if second.any() else None,
        "half_n": [int(first.sum()), int(second.sum())],
        "outcomes": {o: int((x[:, 4] == k).sum()) for k, o in enumerate(OUTCOMES)},
        "median_risk_atr": round(float(np.median(x[:, 7])), 2),
        "control_n": int(np.isfinite(ctrl).sum()), "control_r": round(float(np.nanmean(ctrl)), 3) if np.isfinite(ctrl).any() else None,
        "option_priced": int(np.isfinite(opt).sum()),
        "option_pct": round(float(np.nanmean(opt)), 1) if np.isfinite(opt).any() else None,
        "option_rs": round(float(np.nanmean(rs))) if np.isfinite(rs).any() else None,
        "option_win_pct": round(100 * float((opt[np.isfinite(opt)] > 0).mean()), 1) if np.isfinite(opt).any() else None,
    })
    out["vs_control"] = None if out["control_r"] is None else round(mean - out["control_r"], 3)
    wt = welch(r, ctrl)
    out["vs_control_t"] = None if wt is None else round(wt, 2)
    yrs: dict = defaultdict(list)
    mk: dict = defaultdict(list)
    for day, v in zip(g, r):
        yrs[ec.from_day(int(day)).year].append(v)
        mk[words.get(int(day), "unknown")].append(v)
    out["years"] = {int(y): {"n": len(v), "net_r": round(float(np.mean(v)), 3)} for y, v in sorted(yrs.items())}
    out["market"] = {w: {"n": len(v), "net_r": round(float(np.mean(v)), 3)} for w, v in sorted(mk.items())}
    return out


def tier(primary: dict, neighbours: dict[str, dict]) -> dict:
    """PROVEN / SMALL EDGE / NO EDGE (pre-registration ``bar``)."""
    m, t = primary.get("net_r") or 0, primary.get("t")
    halves = (primary.get("half1_r") or 0) > 0 and (primary.get("half2_r") or 0) > 0
    beats = primary.get("vs_control") is not None and primary["vs_control"] > 0
    pos = sum(1 for v in neighbours.values() if (v.get("net_r") or 0) > 0)
    checks = {"mean>0": m > 0, "t>=3": t is not None and t >= MIN_T, "t>=2": t is not None and t >= SMALL_T, "both halves > 0": halves,
              "stressed > 0": (primary.get("stress_r") or 0) > 0, "all neighbours > 0": bool(neighbours) and pos == len(neighbours),
              "most neighbours > 0": pos > len(neighbours) / 2, "beats control": beats}
    if all(checks[k] for k in ("mean>0", "t>=3", "both halves > 0", "stressed > 0", "all neighbours > 0", "beats control")):
        word = "PROVEN"
    elif all(checks[k] for k in ("mean>0", "t>=2", "both halves > 0", "most neighbours > 0", "beats control")):
        word = "SMALL EDGE"
    else:
        word = "NO EDGE"
    return {"tier": word, "checks": checks, "neighbours_positive": f"{pos}/{len(neighbours)}"}


def group_of(symbol: str, group: int) -> str:
    return symbol if group == 0 else "STOCKS"


def report(work: Path) -> dict:
    from backtest import ema_cross_cuts as ec
    from datetime import date
    windows = json.loads((work / "windows.json").read_text(encoding="utf-8"))
    dev = sorted(windows["development"])
    half_cut = ec.to_day(date.fromisoformat(dev[len(dev) // 2]))
    pooled: dict = defaultdict(list)
    signals: dict = defaultdict(int)
    skipped: dict = defaultdict(lambda: defaultdict(int))
    sessions: dict = defaultdict(set)
    ranges, names = {}, defaultdict(int)
    for p in sorted((work / "cells").glob("*.pkl")):
        x = pickle.loads(p.read_bytes())
        gname = group_of(x["symbol"], x["group"])
        if x["cells"]:
            names[gname] += 1
        if x["group"] == 0:
            ranges[gname] = x["range"]
        for key, (rows, skip) in x["cells"].items():
            ck = (gname, *key)
            pooled[ck].append(rows)
            signals[ck] += skip.get("signals", 0)
            for k, v in skip.items():
                if k != "signals":
                    skipped[ck][k] += v
            if len(rows):
                sessions[(gname, key[0])].update(rows[:, 0].astype(np.int64).tolist())
    words = nifty_words(work)
    out = {"ticket": TICKET, "label": LABEL, "prereg": PREREG_PATH.name, "config_version": config_version(),
           "development": {"range": windows["range"], "holdout_from": windows["holdout_from"]}, "instruments": dict(names), "ranges": ranges,
           "results": {}, "tiers": {}, "tries": 0}
    for ck, parts in sorted(pooled.items(), key=lambda kv: tuple(str(p) for p in kv[0])):
        rows = np.concatenate(parts) if parts else np.zeros((0, len(COLS)))
        gname, tf, side, setup, rname = ck
        years = len(sessions[(gname, tf)]) / 250 if sessions[(gname, tf)] else 1
        line = summarise(rows, half_cut, words, years, signals[ck])
        line["not_traded"] = dict(skipped[ck])
        out["results"].setdefault(f"{gname}|{tf}|{side}|{setup}", {})[rname] = line
        out["tries"] += 1
    for cell, lines in out["results"].items():
        out["tiers"][cell] = tier(lines.get("primary", {}), {k: v for k, v in lines.items() if k != "primary"})
    return out


def nifty_words(work: Path) -> dict[int, str]:
    """NIFTY 50's quarter words per session (market type, reporting only), as ``write_nifty_words`` stored them."""
    path = work / "nifty_words.json"
    return {int(k): v for k, v in json.loads(path.read_text(encoding="utf-8")).items()} if path.exists() else {}


def write_nifty_words(data: Path, work: Path) -> None:
    from backtest import ema_cross_cuts as ec
    from backtest.tools import owner_method_study as om
    _, cache, windows, _ = om.load_context(data)
    daily = [b for b in cache.daily("NIFTY 50") if b.session.isoformat() < windows["holdout_from"]]
    days = [b.session for b in daily]
    words = om.quarter_words(np.array([b.close for b in daily], dtype=float), days)
    (work / "nifty_words.json").write_text(json.dumps({str(ec.to_day(d)): str(w) for d, w in zip(days, words)}), encoding="utf-8")


def config_version() -> str:
    from backtest.core.holdout_once import digest
    return digest(PREREG_PATH)


def trial_names() -> list[str]:
    out = []
    for gname, tfs in (("NIFTY 50", INDEX_TFS), ("NIFTY BANK", INDEX_TFS), ("STOCKS", STOCK_TFS)):
        for tf in tfs:
            out += [f"{gname}|{tf}|{word}|{setup}|{r}" for _, word, _ in SIDES for setup in SETUPS for r in readings_for(tf)]
    return out


def record(rep: dict, evaluated_at: str) -> int:
    from backtest import trial_ledger
    names = trial_names()
    rows = trial_ledger.study_rows_for(TICKET, STUDY, ["UNDERLYING_FUTURES", "MODELLED_OPTION"], evaluated_at, rep["config_version"], FAMILY, names)
    added = trial_ledger.register(rows)
    small = [k for k, v in rep["tiers"].items() if v["tier"] != "NO EDGE"]
    trial_ledger.append_jsonl(Path(trial_ledger.__file__).resolve().parent / "research_searches.jsonl", [{
        "combinations_tried": len(names), "config_version": rep["config_version"], "evaluated_at": evaluated_at, "exploratory": False,
        "note": (f"swing structure (higher highs / higher lows, Dow theory, the card's own swing rule), pre-registered; continuation and turn, long and short; "
                 f"NIFTY 50 / NIFTY BANK day, 15-, 5-minute, F&O stocks day and 15-minute pooled; futures net R, random same-clock control, modelled option; "
                 f"development only; PROVEN or SMALL EDGE: {', '.join(small) or 'none'}; any family or tilt promoted later carries this total; on top of the earlier totals"),
        "study": STUDY, "ticket": TICKET}])
    return added


# ------------------------------------------------------------------------------------------------- part 3: the live checks' own value (recorded cards)

def first_entry_facts(ideas_db: Path) -> dict[str, dict]:
    """Per idea: the swing_structure vote and text of its first entry event's confirmation block, and its first market_now alignment and label."""
    from backtest.tools.alert_filter_lab import _ro
    conn = _ro(ideas_db)
    out: dict[str, dict] = {}
    try:
        for r in conn.execute("select idea_id, type, at, detail_json from idea_events where type in ('IDEA','ACTIVATED','NEW_IDEA') order by at"):
            try:
                d = json.loads(r["detail_json"] or "{}")
            except ValueError:
                continue
            f = out.setdefault(r["idea_id"], {})
            c = d.get("confirmation")
            if isinstance(c, dict) and "swing" not in f:
                sw = (((c.get("groups") or {}).get("price_structure") or {}).get("indicators") or {}).get("swing_structure") or {}
                f["swing"] = sw.get("vote")
                f["swing_text"] = sw.get("text")
            m = d.get("market_now")
            if isinstance(m, dict) and "market" not in f:
                f["market"] = m.get("alignment")
                f["structure_against"] = m.get("alignment") == "AGAINST" and "broke its 5-min swing" in (m.get("label") or "")
    finally:
        conn.close()
    return out


def realised_r(ideas_db: Path) -> dict[str, float]:
    """The live outcome tracker's realised R per idea (gross, closed rows only)."""
    from backtest.tools.alert_filter_lab import _ro
    conn = _ro(ideas_db)
    try:
        return {r["idea_id"]: float(r["realised_r"]) for r in conn.execute("select idea_id, realised_r from idea_outcomes where closed = 1 and realised_r is not null")}
    finally:
        conn.close()


def compare(groups: dict[str, list[tuple[str, float]]], a: str, b: str) -> dict:
    x = np.array([v for _, v in groups.get(a, [])], dtype=float)
    y = np.array([v for _, v in groups.get(b, [])], dtype=float)
    t = welch(x, y)
    return {"a": a, "b": b, "n_a": int(len(x)), "n_b": int(len(y)), "mean_a": round(float(x.mean()), 3) if len(x) else None,
            "mean_b": round(float(y.mean()), 3) if len(y) else None, "sessions_a": len({s for s, _ in groups.get(a, [])}),
            "sessions_b": len({s for s, _ in groups.get(b, [])}), "welch_t": None if t is None else round(t, 2),
            "by_session": {side: {s: [len(v), round(float(np.mean(v)), 3)] for s, v in sorted(_by_session(groups.get(side, [])).items())} for side in (a, b)}}


def _by_session(pairs: list[tuple[str, float]]) -> dict[str, list[float]]:
    out: dict[str, list[float]] = defaultdict(list)
    for s, v in pairs:
        out[s].append(v)
    return out


def live_value(rows: list[dict], facts: dict[str, dict], tracker: dict[str, float]) -> dict:
    """With vs mixed / against (swing vote) and held by NIFTY's structure vs the rest, on both outcome samples, never mixed."""
    out = {}
    for sample in ("ledger", "tracker"):
        swing, market = defaultdict(list), defaultdict(list)
        for r in rows:
            v = (r.get("recorded") or {}).get("net_r") if sample == "ledger" else tracker.get(r["id"])
            if v is None:
                continue
            f = facts.get(r["id"], {})
            if f.get("swing") is not None:
                word = {1: "with", 0: "mixed", -1: "against"}[f["swing"]]
                swing[word].append((r["session"], v))
                if f["swing"] != 1:
                    swing["mixed or against"].append((r["session"], v))
            if "market" in f:
                market["held by structure" if f["structure_against"] else "rest"].append((r["session"], v))
                market[f["market"] or "UNKNOWN"].append((r["session"], v))
        out[sample] = {"swing_with_vs_mixed_or_against": compare(swing, "with", "mixed or against"), "swing_with_vs_against": compare(swing, "with", "against"),
                       "swing_counts": {k: len(v) for k, v in swing.items()},
                       "held_by_structure_vs_rest": compare(market, "held by structure", "rest"), "market_counts": {k: len(v) for k, v in market.items()},
                       "with_vs_against_market": compare(market, "WITH", "AGAINST")}
    return out


def run_live(data: Path, date_from: str, date_to: str) -> dict:
    from backtest.tools import alert_filter_lab as lab
    paths = lab.paths_of(data)
    rows = lab.load_ideas(data, date_from, date_to)
    out = live_value(rows, first_entry_facts(paths.ideas_db), realised_r(paths.ideas_db))
    out["span"] = [date_from, date_to]
    out["ideas"] = len(rows)
    out["note"] = ("ledger = paper ledger net R re-costed on one basis (recorded premiums); tracker = the live outcome tracker's realised R (gross). "
                   "Few sessions: a first look, no tier claimed.")
    return out


# ------------------------------------------------------------------------------------------------- the text

def _f(x, fmt="{:+.3f}") -> str:
    return "-" if x is None else fmt.format(x)


def line_text(name: str, x: dict) -> str:
    if not x.get("trades"):
        return f"  {name:<12} signals {x.get('signals', 0):>7}  trades      0"
    return (f"  {name:<12} signals {x['signals']:>7}  trades {x['trades']:>6} ({x['per_year']:>7}/yr)  net R {_f(x['net_r'])} (t {_f(x['t'], '{:+.2f}')})  "
            f"win {x['win_pct']:>5.1f} %  halves {_f(x['half1_r'])} / {_f(x['half2_r'])}  stressed {_f(x['stress_r'])}  "
            f"control {_f(x['control_r'])} (diff {_f(x['vs_control'])}, t {_f(x['vs_control_t'], '{:+.2f}')})  "
            f"option {_f(x['option_pct'], '{:+.1f}')} % ({_f(x['option_rs'], '{:+,.0f}')} Rs a lot, {x['option_priced']} priced)")


def text_of(rep: dict) -> str:
    out = [f"{TICKET}: swing structure (higher highs / higher lows) as a rule. {LABEL}",
           f"Pre-registration {rep['prereg']} (digest {rep['config_version']}); development {rep['development']['range']}, holdout from "
           f"{rep['development']['holdout_from']} not read. Instruments {rep['instruments']}. Tries: {rep['tries']}.", ""]
    for cell, v in rep["tiers"].items():
        p = rep["results"][cell].get("primary", {})
        out.append(f"{cell:<40} {v['tier']:<10} net R {_f(p.get('net_r'))} t {_f(p.get('t'), '{:+.2f}')} trades {p.get('trades', 0)} "
                   f"vs control {_f(p.get('vs_control'))} neighbours positive {v['neighbours_positive']}")
    out.append("")
    for cell, lines in rep["results"].items():
        v = rep["tiers"][cell]
        out.append(f"-- {cell}: {v['tier']} {v['checks']}")
        for rname, x in lines.items():
            out.append(line_text(rname, x))
        p = lines.get("primary", {})
        if p.get("trades"):
            out.append("     by year (n, net R): " + ", ".join(f"{y} {w['n']} {w['net_r']:+.2f}" for y, w in p["years"].items()))
            out.append("     by NIFTY quarter type (n, net R): " + ", ".join(f"{w} {q['n']} {q['net_r']:+.2f}" for w, q in p["market"].items()))
            out.append(f"     outcomes {p['outcomes']}, median risk {p['median_risk_atr']} ATR, not traded {p['not_traded']}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry; the functions carry the logic
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("run")
    a.add_argument("--data", type=Path, required=True)
    a.add_argument("--work", type=Path, required=True)
    a.add_argument("--workers", type=int, default=4)
    a.add_argument("--symbols", nargs="*")
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--txt", type=Path, required=True)
    a.add_argument("--record", action="store_true")
    a.add_argument("--evaluated-at", default=None)
    b = sub.add_parser("live")
    b.add_argument("--data", type=Path, required=True)
    b.add_argument("--from", dest="date_from", required=True)
    b.add_argument("--to", dest="date_to", required=True)
    b.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.cmd == "live":
        args.out.write_text(json.dumps(run_live(args.data, args.date_from, args.date_to), indent=1, default=str), encoding="utf-8")
        return 0
    args.work.mkdir(parents=True, exist_ok=True)
    run_cells(args.data, args.work, args.workers, args.symbols)
    write_nifty_words(args.data, args.work)
    rep = report(args.work)
    args.out.write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
    args.txt.write_text(text_of(rep), encoding="utf-8")
    if args.record:
        from shared.contracts.session_date import ist_today
        print(f"registered {record(rep, args.evaluated_at or ist_today().isoformat())} trial rows")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
