"""T-3121: the EMA 9/20 cross on 5, 10, 15, 30, 45 and 60 minutes, breakout and breakdown: exactly when does it work?
RESEARCH ONLY, EXPLORATORY: nothing here changes a live rule, card or setting; no Kite; read-only on an after-close copy.

Two samples, never blended (pre-registered in backtest/studies/t3121_ema_cross_timeframes_preregistration.json):

* Layer A: the recorded ideas with real premiums (``backtest.tools.alert_filter_lab``, ``backtest.alert_filter``). The named
  group "the 91" is 15 minutes, within 1 candle, the cross alone. The sessions sit inside the calendar span of the S2 holdout;
  they are live recordings, not replay, so this is not a holdout read, but they have now been looked at.
* Layer B: the cross itself on the underlying's replay bars (``backtest.ema_cross_cuts``), development sessions only. The S2
  holdout and embargo (``index_study_common.development_windows``, the guard of the earlier EMA study) are cut BEFORE any
  candle or indicator is built, and ``development_bars`` refuses a bar past it. No modelled option premium. The stocks are
  today's F&O list: survivorship, labelled in the report.

    python -m backtest.tools.ema_cross_timeframes_study --register          (the trials, before any result is read)
    python -m backtest.tools.ema_cross_timeframes_study --data <copy> --layer a --work <dir>
    python -m backtest.tools.ema_cross_timeframes_study --data <copy> --layer b --work <dir>
    python -m backtest.tools.ema_cross_timeframes_study --report --work <dir> --out <json> --txt <txt> [--summary <txt>]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import date
from itertools import combinations
from math import ceil
from pathlib import Path

import numpy as np

from backtest import alert_filter as af
from backtest import alert_filter_report as rep
from backtest import ema_cross_cuts as ec
from backtest.tools.index_study_common import OOS_FROM, SELECTION_END, development_windows, plan_window
from shared.contracts.kite_names import INDEX_SPOT_NAMES

TICKET = "T-3121"
MODULE = "backtest.tools.ema_cross_timeframes_study"
PREREG = Path(__file__).resolve().parents[1] / "studies" / "t3121_ema_cross_timeframes_preregistration.json"
FAMILIES = {"EMA9/20": {1: "EMA_CROSS_TF_BREAKOUT", -1: "EMA_CROSS_TF_BREAKDOWN"},
            "DEMA10/20": {1: "DEMA_CROSS_TF_BREAKOUT", -1: "DEMA_CROSS_TF_BREAKDOWN"}}
AVERAGE_NAMES = tuple(ec.AVERAGES)
TRIAL_VERSION = "fce4db0b3f17"   # the pre-registration's digest when the trials were registered; its later addenda add rows only
INDEX_READINGS = {"cross alone": lambda tf, n, avg: cross_config(tf, n, False, avg),
                  "cross + Supertrend, volume rule off": lambda tf, n, avg: owner_config(tf, n, avg, "off"),
                  "cross + Supertrend + future's volume": lambda tf, n, avg: owner_config(tf, n, avg, "future")}
DIRECTIONS = {1: "breakout", -1: "breakdown"}
GROUPS = {0: "INDEX", 1: "STOCK"}
TIMEFRAMES = af.TIMEFRAMES
REPRESENTATIVE_STOCK = "RELIANCE"    # every stock option shares the monthly expiry calendar of the modelled calendar
SHORT_SESSION_BARS = 60              # fewer NIFTY 5-minute bars than this: a Muhurat-style session, left out
CONTROL_CANDLES = 500                # per symbol, timeframe and direction: evenly spaced candles walked as the benchmark
A_FROM, A_TO = "2026-10-15", "2026-11-06"
A_CUT_WITHIN = 3                     # Layer A's cuts use crosses within 3 candles: within 1 is too few
A_MIN_N, A_MIN_SESSIONS = 30, 4      # per half (validation.yaml reporting.min_n; 4 of each half's 8 sessions)
SINCE_BUCKETS = (("0", 0, 0), ("1-2", 1, 2), ("3-5", 3, 5), ("6-10", 6, 10), ("11-30", 11, 30))
EXTRA_CUTS = {"option spread at entry": ("<1 %", "1-2 %", "2 %+"), "option OI at the card, lots": ("<500", "500-2000", "2000+"),
              "IV level on the card": ("<30 %", "30-45 %", "45 %+")}
EXTRA_EDGES = {"option spread at entry": (1.0, 2.0), "option OI at the card, lots": (500.0, 2000.0),
               "IV level on the card": (30.0, 45.0)}
LABEL_A = "LAYER A: recorded ideas, REAL recorded premiums, paper candle-touch fills, 15 Oct - 6 Nov 2026, NIFTY up about 10 %. EXPLORATORY."
LABEL_B = ("LAYER B: the cross on underlying replay bars, development sessions only, no option premium, stocks = today's F&O list "
           "(survivorship). EXPLORATORY.")


def lower_priority() -> None:
    """The backtest rebuild shares this machine: run below normal."""
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00004000)
    else:
        os.nice(10)


def last_hour_bars(tf: int) -> int:
    """How many candles of ``tf`` make about the last hour, so timeframes compare over one clock window."""
    return ceil(60 / tf)


# ---------------------------------------------------------------------------------------------------- the trial register

def registered_variants() -> list[tuple[int, str, str, int]]:
    """(direction, layer, variant, comparisons in it): every family and combination, named before any result is read."""
    out = []
    pairs = len(list(combinations(ec.CONDITIONS, 2)))
    for tf in TIMEFRAMES:
        for d, name in DIRECTIONS.items():
            for group in GROUPS.values():
                out.append((d, "UNDERLYING_REPLAY", f"B|{group}|{tf}m|{name}|DEMA_VS_EMA", 1))
                for average in AVERAGE_NAMES:
                    head = f"B|{average}|{group}|{tf}m|{name}"
                    out += [(d, "UNDERLYING_REPLAY", f"{head}|CROSS_VS_CONTROL", 1), (d, "UNDERLYING_REPLAY", f"{head}|PULLBACK_VS_CROSS", 1)]
                    out += [(d, "UNDERLYING_REPLAY", f"{head}|CUT={cut}", len(levels)) for cut, levels in ec.CUT_LEVELS.items()]
                    out.append((d, "UNDERLYING_REPLAY", f"{head}|PAIRS", pairs))
            out.append((d, "REAL_OPTION", f"A|{tf}m|{name}|DEMA_VS_EMA", 1))
            for average in AVERAGE_NAMES:
                head = f"A|{average}|{tf}m|{name}"
                out += [(d, "REAL_OPTION", f"{head}|WITHIN={w}", 1) for w in (1, 2, 3, "LAST_HOUR")]
                out += [(d, "REAL_OPTION", f"{head}|WITHIN={w}|ST_BOTH", 1) for w in (1, "LAST_HOUR")]
                out.append((d, "REAL_OPTION", f"{head}|PULLBACK", 1))
                out += [(d, "REAL_OPTION", f"{head}|INDEX|{reading}", 1) for reading in ("CROSS", "VOLUME_OFF", "FUTURE_VOLUME")]
                out += [(d, "REAL_OPTION", f"{head}|CUT={cut}", len(levels)) for cut, levels in {**ec.CUT_LEVELS, **EXTRA_CUTS}.items()]
    return out


def comparison_count() -> dict:
    per_layer: Counter = Counter()
    rows: Counter = Counter()
    for _, layer, _, n in registered_variants():
        per_layer[layer] += n
        rows[layer] += 1
    return {"registered_rows": dict(rows), "comparisons": dict(per_layer), "total_comparisons": sum(per_layer.values())}


def register_rows(evaluated_at: str = "2026-11-06") -> list[dict]:
    """One row per family and layer, carrying its comparisons: the shared register's count raises the certification bar of every family
    (T-3123), so the 12,300 comparisons named by ``registered_variants`` are not one row each. They were committed row by row before any result
    was read (git history of the register, 6 Nov 2026)."""
    from backtest import trial_ledger
    totals: Counter = Counter()
    named: Counter = Counter()
    for d, layer, variant, n in registered_variants():
        average = next((a for a in AVERAGE_NAMES if f"|{a}|" in variant), AVERAGE_NAMES[1])   # DEMA_VS_EMA counts for DEMA
        totals[(FAMILIES[average][d], layer)] += n
        named[(FAMILIES[average][d], layer)] += 1
    rows = []
    for (family, layer), n in sorted(totals.items()):
        rows += [{**r, "exploratory": True, "comparisons": n, "named_rows": named[(family, layer)]} for r in trial_ledger.study_rows_for(
            TICKET, MODULE, [layer], evaluated_at, TRIAL_VERSION, family, [f"ALL COMPARISONS OF {family}"])]
    return rows


def register_trials(evaluated_at: str = "2026-11-06") -> int:
    from backtest import trial_ledger
    return trial_ledger.register(register_rows(evaluated_at))


# ---------------------------------------------------------------------------------------------------- the holdout guard

class HoldoutReadError(RuntimeError):
    """A bar of the S2 holdout or its embargo reached the study."""


def development_bars(bars: list, development: set[str], holdout_from: str | None) -> list:
    """Only development sessions, before any candle or indicator exists. Refuses a kept bar at or past the holdout."""
    kept = [b for b in bars if b.ts.date().isoformat() in development]
    if holdout_from and kept and max(b.ts.date().isoformat() for b in (kept[0], kept[-1])) >= holdout_from:
        raise HoldoutReadError(f"a bar at or past the holdout start {holdout_from} reached the study")
    return kept


def study_windows(nifty_bars: list) -> dict:
    """development_windows less the short special sessions (counted)."""
    per_day = Counter(b.ts.date().isoformat() for b in nifty_bars)
    windows = development_windows(sorted(per_day))
    short = {d for d in windows["development"] if per_day[d] < SHORT_SESSION_BARS}
    windows["development"] -= short
    windows["selection"] -= short
    windows["oos"] -= short
    windows["short_sessions_left_out"] = len(short)
    return windows


# ------------------------------------------------------------------------------------------------- day-level context

class DayTable:
    """Regime, previous VIX close and days to expiry per day; each is known before that day's first bar."""

    def __init__(self, ctx, regime, vix_bars: list) -> None:
        self.model, self.regime = ctx.model, regime
        self.vix_days = np.array([ec.to_day(b.session) for b in vix_bars], dtype=np.int64)
        self.vix = np.array([b.close for b in vix_bars], dtype=float)
        self._dte: dict[tuple[str, int], int] = {}
        self._reg: dict[int, int] = {}

    def dte(self, root: str, day: int) -> int:
        key = (root, day)
        hit = self._dte.get(key)
        if hit is None:
            from backtest.core import engine
            found = engine.modelled_expiries(root, ec.from_day(day), self.model)
            hit = self._dte[key] = (found[0] - ec.from_day(day)).days if found else -1
        return hit

    def regime_code(self, day: int) -> int:
        hit = self._reg.get(day)
        if hit is None:
            hit = self._reg[day] = ec.REGIME_CODES.get(self.regime(ec.from_day(day)), -1)
        return hit

    def vix_before(self, days: np.ndarray) -> np.ndarray:
        j = np.searchsorted(self.vix_days, days, "left") - 1
        return np.where(j >= 0, self.vix[np.maximum(j, 0)], np.nan)

    def columns(self, days: np.ndarray, root: str) -> dict[str, np.ndarray]:
        unique, inverse = np.unique(days, return_inverse=True)
        return {"regime": np.array([self.regime_code(int(d)) for d in unique], dtype=float)[inverse],
                "dte": np.array([self.dte(root, int(d)) for d in unique], dtype=float)[inverse],
                "vix": self.vix_before(days)}


# ---------------------------------------------------------------------------------------------------------- Layer B

FEATURE_COLUMNS = ("mins", "weekday", "nifty", "gap", "age", "first", "dist", "rvol", "vwap", "adx", "adx_slope", "st7", "st10",
                   "daily", "rsi", "macd", "squeeze", "rs", "orb", "htf", "multi", "regime", "dte", "vix")
RESULT_COLUMNS = ("r", "hit1", "hit2", "stopped", "mfe", "mae", "feod", *(f"f{h}" for h in ec.HORIZON_BARS))
EVENT_ONLY_COLUMNS = ("whip", "lead")     # outcomes of a cross's neighbours; never conditions


def symbol_events(bars: list, nifty: ec.Reference, table: DayTable, root: str, exit_minute: int) -> tuple[dict, dict]:
    """(events, control) of one symbol, development bars only: per average and timeframe, crosses and first pullbacks with
    what was known at the signal and what the underlying then did; control = evenly spaced candles walked both ways."""
    base, facts = ec.build_base(bars), ec.build_days(bars)
    frames = {tf: ec.build_frame(bars, tf) for tf in TIMEFRAMES}
    events: dict[str, list] = defaultdict(list)
    control: dict[str, list] = defaultdict(list)
    views = {avg: {tf: ec.with_average(frames[tf], avg) for tf in TIMEFRAMES} for avg in AVERAGE_NAMES}
    both = {avg: {tf: ec.crosses(views[avg][tf]) for tf in TIMEFRAMES} for avg in AVERAGE_NAMES}
    for code, avg in enumerate(AVERAGE_NAMES):
        others = {tf: ec.cross_times(views[avg][tf], *both[avg][tf]) for tf in TIMEFRAMES}
        rival = AVERAGE_NAMES[1 - code]
        for tf in TIMEFRAMES:
            fr = views[avg][tf]
            up, down = both[avg][tf]
            every = np.sort(np.concatenate((up, down)))
            back, back_dirs = ec.pullbacks(fr, up, down)
            idx = np.concatenate((up, down, back)).astype(np.int64)
            dirs = np.concatenate((np.ones(len(up)), -np.ones(len(down)), back_dirs)).astype(np.int64)
            kind = np.concatenate((np.full(len(up) + len(down), ec.KIND_CROSS), np.full(len(back), ec.KIND_PULLBACK)))
            in_session = ec.clock(fr.close_at[idx]) <= exit_minute - ec.BASE_MINUTES
            idx, dirs, kind = idx[in_session], dirs[in_session], kind[in_session]
            if not len(idx):
                continue
            done = ec.walk(base, fr.close_at[idx], fr.day[idx], fr.atr[idx], dirs, tf, exit_minute)
            good = done["valid"]
            idx, dirs, kind = idx[good], dirs[good], kind[good]
            known = ec.features(frames, tf, idx, dirs, facts, nifty, others, every, view=fr)
            known.update(table.columns(fr.day[idx], root))
            for name in FEATURE_COLUMNS:
                events[name].append(np.asarray(known[name], dtype=np.float32))
            for name in RESULT_COLUMNS:
                events[name].append(done[name][good].astype(np.float32))
            rival_up, rival_down = both[rival][tf]
            lead = np.full(len(idx), np.nan)
            lead[dirs > 0] = ec.nearest_lead(idx[dirs > 0], rival_up)
            lead[dirs < 0] = ec.nearest_lead(idx[dirs < 0], rival_down)
            events["lead"].append(lead.astype(np.float32))
            events["whip"].append(ec.whipsawed(idx, every).astype(np.float32))
            events["atr_pct"].append((fr.atr[idx] / done["entry"][good] * 100).astype(np.float32))
            events["day"].append(fr.day[idx].astype(np.int32))
            events["tf"].append(np.full(len(idx), tf, dtype=np.int8))
            events["dir"].append(dirs.astype(np.int8))
            events["kind"].append(kind.astype(np.int8))
            events["avg"].append(np.full(len(idx), code, dtype=np.int8))
    for tf in TIMEFRAMES:
        fr = frames[tf]
        clock_all = ec.clock(fr.close_at)
        allowed = np.nonzero(clock_all <= exit_minute - ec.BASE_MINUTES)[0]
        some = allowed[:: max(1, len(allowed) // CONTROL_CANDLES)]
        for side in (1, -1):
            sides = np.full(len(some), side, dtype=np.int64)
            done = ec.walk(base, fr.close_at[some], fr.day[some], fr.atr[some], sides, tf, exit_minute)
            good = done["valid"]
            for name in ("r", "hit1", "hit2", "stopped", "mfe", "mae", "feod"):
                control[name].append(done[name][good].astype(np.float32))
            control["atr_pct"].append((fr.atr[some][good] / done["entry"][good] * 100).astype(np.float32))
            control["day"].append(fr.day[some][good].astype(np.int32))
            control["tf"].append(np.full(int(good.sum()), tf, dtype=np.int8))
            control["dir"].append(sides[good].astype(np.int8))
    return ({k: np.concatenate(v) for k, v in events.items()}, {k: np.concatenate(v) for k, v in control.items()})


def universe(cache, root: Path) -> list[tuple[str, str, int]]:
    """(cache symbol, option root, group): the indexes held, then today's F&O stocks held (survivorship: labelled)."""
    held = {p.name for p in (Path(root) / "backtest" / "5minute").iterdir()}
    from backtest.core import file_name
    out = [(spot, name, 0) for name, spot in INDEX_SPOT_NAMES.items() if file_name(spot) in held]
    roots = set(INDEX_SPOT_NAMES)
    out += [(name, name, 1) for name in sorted(cache.contracts()) if name not in roots and file_name(name) in held]
    return out


def shard_of(names: list, shard: str | None) -> list:
    """``k/n``: every n-th symbol from the k-th, so n processes split the work by symbol. None: all of them."""
    if not shard:
        return names
    k, n = (int(p) for p in shard.split("/"))
    return names[k::n]


def run_layer_b(work: Path, limit: int | None = None, shard: str | None = None) -> dict:
    """Events of every symbol to ``work/b/<symbol>.npz`` (a killed run resumes). Outcomes are not summarised here. With
    ``shard`` one process does its share and writes no meta; a last call with no shard finds the files and writes it."""
    from backtest.core import data_root, engine, file_name, load_config
    from backtest.core.data import Cache
    config = load_config()
    root = data_root(config)
    cache = Cache(root, config)
    ctx = engine.Context(config, cache)
    table = DayTable(ctx, engine.regime_labeller(ctx), cache.daily(config["fetch"]["vix_symbol"]))
    nifty_all = cache.bars("5minute", INDEX_SPOT_NAMES["NIFTY"])
    windows = study_windows(nifty_all)
    development, holdout_from = windows["development"], windows["holdout_from"]
    nifty = ec.Reference(development_bars(nifty_all, development, holdout_from))
    exit_minute = sum(int(p) * m for p, m in zip(plan_window("")[2].split(":"), (60, 1)))
    target = work / "b"
    target.mkdir(parents=True, exist_ok=True)
    names = universe(cache, root)[:limit]
    meta = {"windows": {"range": windows["range"], "holdout_from": holdout_from, "embargo": windows["embargo"],
                        "development": len(development), "selection": len(windows["selection"]), "later": len(windows["oos"]),
                        "short_sessions_left_out": windows["short_sessions_left_out"]},
            "exit_minute": exit_minute, "symbols": [], "no_bars": []}
    for k, (symbol, opt_root, group) in enumerate(shard_of(names, shard)):
        path = target / f"{file_name(symbol)}.npz"
        if not path.exists():
            bars = development_bars(cache.bars("5minute", symbol), development, holdout_from)
            if len(bars) < 2000:
                meta["no_bars"].append(symbol)
                continue
            events, control = symbol_events(bars, nifty, table, opt_root if group == 0 else REPRESENTATIVE_STOCK, exit_minute)
            np.savez(path, **{f"e_{n}": v for n, v in events.items()}, **{f"c_{n}": v for n, v in control.items()},
                     last_day=np.array(max(int(events["day"].max()), int(control["day"].max()))))
            print(f"{k + 1}/{len(names)} {symbol}", flush=True)
        meta["symbols"].append({"symbol": symbol, "group": group, "file": path.name})
    if not shard:
        (work / "b_meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return meta


def load_events(work: Path) -> tuple[dict, dict, dict]:
    meta = json.loads((work / "b_meta.json").read_text(encoding="utf-8"))
    events: dict[str, list] = defaultdict(list)
    control: dict[str, list] = defaultdict(list)
    for sid, s in enumerate(meta["symbols"]):
        with np.load(work / "b" / s["file"]) as held:
            for name in held.files:
                if name.startswith("e_"):
                    events[name[2:]].append(held[name])
                elif name.startswith("c_"):
                    control[name[2:]].append(held[name])
            events["group"].append(np.full(len(held["e_day"]), s["group"], dtype=np.int8))
            control["group"].append(np.full(len(held["c_day"]), s["group"], dtype=np.int8))
            events["sym"].append(np.full(len(held["e_day"]), sid, dtype=np.int16))
    return {k: np.concatenate(v) for k, v in events.items()}, {k: np.concatenate(v) for k, v in control.items()}, meta


def _round(line: dict, places: int = 3) -> dict:
    """Rounded for the report; a p-value keeps its digits, the correction ranks on them."""
    return {k: round(v, places) if isinstance(v, float) and k != "p" else v for k, v in line.items()}


def _share(values: np.ndarray) -> float | None:
    return round(float(values.mean()) * 100, 1) if len(values) else None


def headline(ev: dict, mask: np.ndarray, y: np.ndarray) -> dict:
    """One window of one cell: the counts and every forward measure."""
    if not mask.any():
        return {"n": 0, "sessions": 0}
    line = ec.Cell(y[mask], ev["day"][mask]).mean()
    ci = ec.session_bootstrap(y[mask], ev["day"][mask])
    line.update(ci95=[round(ci[0], 3), round(ci[1], 3)] if ci else None, gross=round(float(ev["r"][mask].mean()), 3),
                t1_pct=_share(ev["hit1"][mask]), t2_pct=_share(ev["hit2"][mask]), stop_pct=_share(ev["stopped"][mask]),
                mfe=round(float(ev["mfe"][mask].mean()), 2), mae=round(float(ev["mae"][mask].mean()), 2),
                feod=round(float(ev["feod"][mask].mean()), 3), atr_pct=round(float(ev["atr_pct"][mask].mean()), 3))
    for h in ec.HORIZON_BARS:
        if f"f{h}" in ev:
            line[f"f{h}"] = round(float(np.nanmean(ev[f"f{h}"][mask])), 3)
    return _round(line)


class Tests:
    """Every comparison of the corrected family, in the order made."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def add(self, **row) -> None:
        self.rows.append(row)


def evaluate_cell(tests: Tests, cell_name: dict, y: np.ndarray, day: np.ndarray, codes: dict, universe_mask: np.ndarray,
                  all_signals: np.ndarray, early: np.ndarray, late: np.ndarray, conditions: bool = True) -> None:
    """Each cut level against the rest of its cell, then each pair of conditions, in the earlier and later window. ``cell_name``
    carries the average, so an EMA row and a DEMA row are separate comparisons in the one correction."""
    cells = {name: ec.Cell(y[w], day[w]) for name, w in (("early", early), ("late", late))}
    positions = {"early": early, "late": late}

    def compare(kind: str, cut: str, level: str, yes: np.ndarray, no: np.ndarray) -> None:
        out = {n: _round(cells[n].lift(yes[positions[n]], no[positions[n]]), 4) for n in cells}
        tests.add(**cell_name, kind=kind, cut=cut, level=level, early=out["early"], late=out["late"])

    for cut, labels in ec.CUT_LEVELS.items():
        code = codes[cut]
        scope = all_signals if cut == "time of day" else universe_mask
        for i, label in enumerate(labels):
            compare("single", cut, label, scope & (code == i), scope & (code >= 0) & (code != i))
    if conditions:
        masks = {name: ec.condition_mask(codes, name) for name in ec.CONDITIONS}
        for a, b in combinations(ec.CONDITIONS, 2):
            both = masks[a][0] & masks[b][0]
            known = masks[a][1] & masks[b][1]
            compare("pair", a, b, universe_mask & both, universe_mask & known & ~both)


def apply_correction(rows: list[dict], q: float, min_n: int, min_sessions: int) -> dict:
    """Benjamini-Hochberg over every earlier-window comparison (a test too small to judge counts, as p = 1), then over the
    later-window results of the survivors; each row gets its verdict."""
    from backtest.core.certify import bh_adjusted
    early_p = {i: (r["early"].get("p") if ec.enough(r["early"], min_n, min_sessions) else None) for i, r in enumerate(rows)}
    early_q = bh_adjusted(early_p)
    survivors = [i for i, r in enumerate(rows) if early_q[i] <= q and (r["early"].get("diff") or 0) > 0]
    late_p = {i: (rows[i]["late"].get("p") if ec.enough(rows[i]["late"], min_n, min_sessions) else None) for i in survivors}
    late_q = bh_adjusted(late_p) if late_p else {}
    for i, r in enumerate(rows):
        r["early_q"], r["late_q"] = early_q[i], late_q.get(i)
        r["verdict"] = ec.judge(r["early"], r["late"], early_q[i], late_q.get(i), q, min_n, min_sessions)
    return {"comparisons": len(rows), "survived_earlier": len(survivors), "tested_later": len(late_p),
            "verdicts": dict(Counter(r["verdict"] for r in rows))}


def side_by_side(ev: dict, y: np.ndarray, cross: dict[str, np.ndarray], window: np.ndarray) -> dict:
    """EMA against DEMA in one cell and window: their counts, whipsaws, net R and stops, the overlap, and who crossed first."""
    out: dict = {}
    for avg in AVERAGE_NAMES:
        m = cross[avg] & window
        h = headline(ev, m, y)
        matched, alone = m & np.isfinite(ev["lead"]), m & ~np.isfinite(ev["lead"])
        h.update(whip_pct=_share(ev["whip"][m]), same_signal_pct=_share(np.isfinite(ev["lead"][m])),
                 matched=headline(ev, matched, y), alone=headline(ev, alone, y))
        out[avg] = h
    m = cross["DEMA10/20"] & window & np.isfinite(ev["lead"])
    # on a DEMA row, lead > 0 means the EMA crossed first; so DEMA earlier = -lead
    out["dema_bars_earlier_median"] = float(np.median(-ev["lead"][m])) if m.any() else None
    out["dema_bars_earlier_mean"] = round(float(np.mean(-ev["lead"][m])), 2) if m.any() else None
    out["dema_first_pct"] = _share(ev["lead"][m] < 0) if m.any() else None
    out["same_candle_pct"] = _share(ev["lead"][m] == 0) if m.any() else None
    return out


def analyse_b(ev: dict, control: dict, q: float, min_n: int, min_sessions: int) -> dict:
    """Headlines, regimes, control and pullback comparisons, every cut and pair, EMA and DEMA, corrected together."""
    y = ec.net_r(ev["r"], ev["atr_pct"])
    y_control = ec.net_r(control["r"], control["atr_pct"])
    codes = ec.cuts(ev)
    end_early = ec.to_day(date.fromisoformat(SELECTION_END))
    early_all, late_all = ev["day"] <= end_early, ev["day"] > end_early
    plan = ev["mins"] <= 315
    tests = Tests()
    cells: dict = {}
    pairs: dict = {}
    cut_table: dict = {}
    for group, group_name in GROUPS.items():
        in_group = ev["group"] == group
        for tf in TIMEFRAMES:
            in_tf = in_group & (ev["tf"] == tf)
            control_tf = (control["group"] == group) & (control["tf"] == tf)
            for d, name in DIRECTIONS.items():
                sig = in_tf & (ev["dir"] == d)
                c_mask = control_tf & (control["dir"] == d)
                cross_of: dict[str, np.ndarray] = {}
                for code, avg in enumerate(AVERAGE_NAMES):
                    mine = sig & (ev["avg"] == code)
                    cross, back = mine & (ev["kind"] == ec.KIND_CROSS), mine & (ev["kind"] == ec.KIND_PULLBACK)
                    cross_of[avg] = cross & plan
                    label = {"average": avg, "group": group_name, "tf": tf, "direction": name}
                    entry: dict = {}
                    for w_name, w in (("earlier", early_all), ("later", late_all)):
                        ctrl_w = control["day"] <= end_early if w_name == "earlier" else control["day"] > end_early
                        entry[w_name] = {"cross": headline(ev, cross & w & plan, y), "pullback": headline(ev, back & w & plan, y),
                                         "control": headline(control, c_mask & ctrl_w, y_control),
                                         "st_both": headline(ev, cross & w & plan & (ev["st7"] > 0) & (ev["st10"] > 0), y)}
                        entry[w_name]["regime"] = {reg: headline(ev, cross & w & plan & (ev["regime"] == rc), y) for reg, rc in ec.REGIME_CODES.items()}
                        years = ev["day"][cross & w & plan] // 365.25 + 1970
                        entry[w_name]["years"] = {str(int(year)): round(float(y[cross & w & plan][years == year].mean()), 3) for year in np.unique(years)}
                    cells[f"{avg}|{group_name}|{tf}|{name}"] = {**label, **entry}
                    keep = np.nonzero(cross)[0]
                    if not len(keep):
                        continue
                    sub_codes = {k: v[keep] for k, v in codes.items()}
                    evaluate_cell(tests, label, y[keep], ev["day"][keep], sub_codes, plan[keep], np.ones(len(keep), dtype=bool),
                                  early_all[keep], late_all[keep])
                    yc = np.concatenate((y[cross & plan], y_control[c_mask]))
                    dc = np.concatenate((ev["day"][cross & plan], control["day"][c_mask]))
                    is_cross = np.concatenate((np.ones(int((cross & plan).sum()), dtype=bool), np.zeros(int(c_mask.sum()), dtype=bool)))
                    _compare_pair(tests, label, "cross vs control", yc, dc, is_cross, end_early)
                    pool = (cross | back) & plan
                    _compare_pair(tests, label, "pullback vs cross", y[pool], ev["day"][pool], ev["kind"][pool] == ec.KIND_PULLBACK, end_early)
                pool = cross_of["EMA9/20"] | cross_of["DEMA10/20"]
                _compare_pair(tests, {"average": "DEMA10/20", "group": group_name, "tf": tf, "direction": name}, "DEMA vs EMA",
                              y[pool], ev["day"][pool], ev["avg"][pool] == 1, end_early)
                pairs[f"{group_name}|{tf}|{name}"] = {"earlier": side_by_side(ev, y, cross_of, early_all), "later": side_by_side(ev, y, cross_of, late_all)}
    correction = apply_correction(tests.rows, q, min_n, min_sessions)
    for r in tests.rows:
        if r["kind"] == "single":
            cut_table.setdefault(f"{r['average']}|{r['group']}|{r['direction']}", {}).setdefault(r["cut"], {}).setdefault(r["level"], {})[r["tf"]] = {
                "e": r["early"].get("mean"), "l": r["late"].get("mean"), "en": r["early"].get("n"), "ln": r["late"].get("n"), "v": r["verdict"]}
    held = [r for r in tests.rows if r["verdict"] in (ec.HOLDS, ec.HOLDS_AND_PAYS)]
    firmness = _firmness(ev, y, codes, held, end_early, plan)
    return {"cells": cells, "side_by_side": pairs, "correction": correction, "firmness": firmness, "cut_table": cut_table, "held": held,
            "cannot_tell": Counter(r["kind"] for r in tests.rows if r["verdict"] == ec.CANNOT_TELL),
            "pullback_vs_cross": [r for r in tests.rows if r["kind"] == "pullback vs cross"],
            "cross_vs_control": [r for r in tests.rows if r["kind"] == "cross vs control"],
            "dema_vs_ema": [r for r in tests.rows if r["kind"] == "DEMA vs EMA"],
            "top_lifts": _closest(tests.rows)}


def _firmness(ev: dict, y: np.ndarray, codes: dict, held: list[dict], end_early: int, plan: np.ndarray) -> dict:
    """A check on what held, added after the first reading (so it can only remove claims): the yardstick takes more R from a
    small ATR, so a condition that picks wide-ATR moments looks better after costs with no better move. ``gross_better``: the
    condition also beats the rest before costs in both windows. ``net_firm``: gross_better, and its net R is above zero with
    the session-clustered 95 % interval in both windows."""
    cells: dict[tuple, dict] = {}
    code_of = {avg: i for i, avg in enumerate(AVERAGE_NAMES)}
    group_of = {name: g for g, name in GROUPS.items()}
    dir_of = {name: d for d, name in DIRECTIONS.items()}
    early_all = ev["day"] <= end_early
    for r in held:
        if r["kind"] not in ("single", "pair"):
            continue
        key = (r["average"], r["group"], r["tf"], r["direction"])
        if key not in cells:
            cells[key] = {"keep": np.nonzero((ev["avg"] == code_of[key[0]]) & (ev["group"] == group_of[key[1]]) & (ev["tf"] == key[2])
                                             & (ev["dir"] == dir_of[key[3]]) & (ev["kind"] == ec.KIND_CROSS))[0]}
        keep = cells[key]["keep"]
        sub = {k: v[keep] for k, v in codes.items()} if r["cut"] in codes or r["kind"] == "pair" else {}
        scope = plan[keep]
        if r["kind"] == "single":
            labels = ec.CUT_LEVELS[r["cut"]]
            i = labels.index(r["level"])
            if r["cut"] == "time of day":
                scope = np.ones(len(keep), dtype=bool)
            yes, no = scope & (sub[r["cut"]] == i), scope & (sub[r["cut"]] >= 0) & (sub[r["cut"]] != i)
        else:
            a, a_known = ec.condition_mask(sub, r["cut"])
            b, b_known = ec.condition_mask(sub, r["level"])
            yes, no = scope & a & b, scope & a_known & b_known & ~(a & b)
        early = early_all[keep]
        gross, lows = [], []
        for w in (early, ~early):
            g = ec.Cell(ev["r"][keep][w], ev["day"][keep][w]).lift(yes[w], no[w])
            gross.append(g.get("diff"))
            m = ec.Cell(y[keep][w], ev["day"][keep][w]).mean(yes[w])
            lows.append(m["mean"] - 1.96 * m["se"] if m.get("n") else None)
        r["gross_diff"] = [None if g is None else round(g, 4) for g in gross]
        r["net_low95"] = [None if v is None else round(v, 4) for v in lows]
        r["gross_better"] = all(g is not None and g > 0 for g in gross)
        r["net_firm"] = r["gross_better"] and all(v is not None and v > 0 for v in lows)
    judged = [r for r in held if "gross_better" in r]
    return {"held_conditions": len(judged), "cost_only": sum(not r["gross_better"] for r in judged),
            "gross_better": sum(r["gross_better"] for r in judged), "net_firm": sum(r["net_firm"] for r in judged)}


NAMED_INDEXES = {"NIFTY": INDEX_SPOT_NAMES["NIFTY"], "BANKNIFTY": INDEX_SPOT_NAMES["BANKNIFTY"]}
SETUP_RULES = {"cross alone": "no volume rule, stock or index",
               "owner's setup": "cross + both Supertrends; stocks volume >= 1.5 x usual; indexes volume rule off (owner)"}


def win_table_b(ev: dict, meta: dict, end_early: int) -> dict:
    """Index against stock, each index named: a re-cut of the events, descriptive, no new test. The win rate is on net R."""
    y = ec.net_r(ev["r"], ev["atr_pct"])
    ids = {s["symbol"]: i for i, s in enumerate(meta["symbols"])}
    base = (ev["kind"] == ec.KIND_CROSS) & (ev["mins"] <= 315)
    who = {"INDEX": ev["group"] == 0, "STOCK": ev["group"] == 1}
    who.update({name: ev["sym"] == ids[spot] for name, spot in NAMED_INDEXES.items() if spot in ids})
    both_st = (ev["st7"] > 0) & (ev["st10"] > 0)
    readings = {"cross alone": np.ones(len(y), dtype=bool),
                "owner's setup": both_st & ((ev["group"] == 0) | (ev["rvol"] >= af.DEFAULT_CONFIG["volume"]["min_ratio"]))}
    out = {}
    for code, avg in enumerate(AVERAGE_NAMES):
        for tf in TIMEFRAMES:
            for d, name in DIRECTIONS.items():
                cell = base & (ev["avg"] == code) & (ev["tf"] == tf) & (ev["dir"] == d)
                for reading, keep in readings.items():
                    for label, mask in who.items():
                        m = cell & keep & mask
                        line = ec.win_line(y[m], ev["day"][m])
                        early = m & (ev["day"] <= end_early)
                        late = m & (ev["day"] > end_early)
                        line["earlier"] = {"n": int(early.sum()), "net_r": round(float(y[early].mean()), 3) if early.any() else None,
                                           "win_pct": round(float((y[early] > 0).mean()) * 100, 1) if early.any() else None}
                        line["later"] = {"n": int(late.sum()), "net_r": round(float(y[late].mean()), 3) if late.any() else None,
                                         "win_pct": round(float((y[late] > 0).mean()) * 100, 1) if late.any() else None}
                        out[f"{avg}|{reading}|{tf}|{name}|{label}"] = line
    return out


def run_layer_a_wins(data: Path, work: Path) -> dict:
    """Layer A's index against stock table (``work/a_wins.json``): recorded net R, cross alone and the owner's setup."""
    from backtest.tools import alert_filter_lab as lab
    sessions = lab.idea_sessions(Path(data), A_FROM, A_TO)
    bars = lab.RecordedBars(Path(data), sessions)
    rows = lab.load_ideas(Path(data), A_FROM, A_TO, bars)
    nifty_bars = bars.underlying("NIFTY")
    who = {"INDEX options": lambda r: r["kind"] == "OPTION" and r["is_index"],
           "NIFTY options": lambda r: r["kind"] == "OPTION" and r["symbol"] == "NIFTY",
           "BANKNIFTY options": lambda r: r["kind"] == "OPTION" and r["symbol"] == "BANKNIFTY",
           "STOCK options": lambda r: r["kind"] == "OPTION" and not r["is_index"],
           "STOCK cash": lambda r: r["kind"] == "EQUITY"}
    out: dict = {}
    for average in AVERAGE_NAMES:
        for tf in TIMEFRAMES:
            memo = {}                 # one timeframe's candles at a time: the evaluator keeps them per idea time
            for within_name, n in (("within 1", 1), ("last hour", last_hour_bars(tf))):
                for reading, config in (("cross alone", cross_config(tf, n, False, average)), ("owner's setup", owner_config(tf, n, average, "off"))):
                    done = [r for r in lab.evaluate_rows(rows, bars.underlying, config, nifty_bars, memo) if r["verdict"] == af.QUALIFIES]
                    for d, name in DIRECTIONS.items():
                        for label, test in who.items():
                            picked = [r for r in side_rows(done, d) if test(r)]
                            priced = [r for r in picked if r["recorded"]]
                            y = np.array([r["recorded"]["net_r"] for r in priced], dtype=float)
                            day = np.array([ec.to_day(date.fromisoformat(r["session"])) for r in priced], dtype=np.int64)
                            out[f"{average}|{reading}|{within_name}|{tf}|{name}|{label}"] = {
                                "qualify": len(picked), **ec.win_line(y, day), "rs_total": round(sum(r["recorded"]["net_rs"] for r in priced))}
    (work / "a_wins.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    return out


def _win_cells(g: dict) -> str:
    ci, net = g.get("win_ci"), g.get("net_ci")
    return (f"{g.get('n', 0):>8}{(g.get('win_pct') if g.get('win_pct') is not None else 0):>7.1f}"
            + f"{(f'[{ci[0]:.0f},{ci[1]:.0f}]' if ci else '-'):>10}{_r(g.get('avg_win')):>8}{_r(g.get('avg_loss')):>8}{_r(g.get('net_r')):>8}{_ci(net):>16}")


WIN_HEAD = f"{'trades':>8}{'win %':>7}{'win CI':>10}{'avg win':>8}{'avg loss':>8}{'net R':>8}{'net R CI':>16}"


def text_wins_b(wins: dict) -> list[str]:
    lines = ["INDEX AGAINST STOCK, LAYER B (underlying, net of the yardstick, development sessions; interval over whole sessions; win = net R above zero)",
             *[f"  {k}: {v}" for k, v in SETUP_RULES.items()]]
    for avg in AVERAGE_NAMES:
        for reading in SETUP_RULES:
            lines += [f"{avg}, {reading}", f"{'':34}{WIN_HEAD}{'earlier n/win/net':>24}{'later n/win/net':>24}"]
            for tf in TIMEFRAMES:
                for name in DIRECTIONS.values():
                    for label in ("INDEX", "NIFTY", "BANKNIFTY", "STOCK"):
                        g = wins.get(f"{avg}|{reading}|{tf}|{name}|{label}")
                        if not g:
                            continue
                        e, l = g["earlier"], g["later"]
                        lines.append(f"{f'{tf}m {name} {label}':34}{_win_cells(g)}"
                                     f"{e['n']:>10}/{(e['win_pct'] or 0):>5.1f}/{_r(e['net_r']):>6} {l['n']:>10}/{(l['win_pct'] or 0):>5.1f}/{_r(l['net_r']):>6}")
            lines.append("")
    return lines


def text_wins_a(wins: dict) -> list[str]:
    lines = ["INDEX AGAINST STOCK, LAYER A (recorded net R after costs, 15 Oct - 6 Nov; NIFTY up about 10 %; win = net R above zero)",
             *[f"  {k}: {v}" for k, v in SETUP_RULES.items()]]
    for avg in AVERAGE_NAMES:
        for reading in SETUP_RULES:
            for within_name in ("within 1", "last hour"):
                lines += [f"{avg}, {reading}, cross {within_name}", f"{'':36}{'qualify':>8}{WIN_HEAD}{'Rs total':>11}"]
                for tf in TIMEFRAMES:
                    for name in DIRECTIONS.values():
                        for label in ("INDEX options", "NIFTY options", "BANKNIFTY options", "STOCK options", "STOCK cash"):
                            g = wins[f"{avg}|{reading}|{within_name}|{tf}|{name}|{label}"]
                            lines.append(f"{f'{tf}m {name} {label}':36}{g['qualify']:>8}{_win_cells(g)}{g['rs_total']:>+11d}")
                lines.append("")
    return lines


def _closest(rows: list[dict], count: int = 40) -> list[dict]:
    """The strongest conditions that failed the bar, so the report can show how near they came."""
    usable = [r for r in rows if r["verdict"] == ec.NOT_HELD and r["kind"] in ("single", "pair") and (r["early"].get("diff") or 0) > 0
              and (r["late"].get("diff") or 0) > 0 and r["early"].get("mean", 0) > 0 and r["late"].get("mean", 0) > 0]
    return sorted(usable, key=lambda r: -(min(r["early"]["diff"], r["late"]["diff"])))[:count]


def _compare_pair(tests: Tests, label: dict, kind: str, y: np.ndarray, day: np.ndarray, is_first: np.ndarray, end_early: int) -> None:
    out = {}
    for name, w in (("early", day <= end_early), ("late", day > end_early)):
        out[name] = _round(ec.Cell(y[w], day[w]).lift(is_first[w], ~is_first[w]), 4) if w.any() else {"n": 0, "sessions": 0}
    tests.add(**label, kind=kind, cut=kind, level="", early=out["early"], late=out["late"])


def _config_minimums() -> tuple[float, int, int]:
    from backtest.splits import load_validation
    v = load_validation()
    return float(v["backtest_gate"]["fdr_q"]), int(v["minimum_sample"]["development_trades"]), int(v["minimum_sample"]["sessions"])


# ---------------------------------------------------------------------------------------------------------- Layer A

def cross_config(tf: int, within: int, with_supertrend: bool = False, average: str = "EMA9/20") -> dict:
    """The cross alone, or with both Supertrends on the idea's side, read at the engine's floor (the owner's rule)."""
    return {"timeframe_minutes": tf, "ema": {"cross_within_bars": within, **ec.AVERAGES[average]}, "volume": {"enabled": False},
            "supertrend": {"require_green": with_supertrend}}


def owner_config(tf: int, within: int, average: str, index_volume: str) -> dict:
    """The owner's setup: cross, volume at the default ratio, both Supertrends on the idea's side, on the engine's floor."""
    return {"timeframe_minutes": tf, "ema": {"cross_within_bars": within, **ec.AVERAGES[average]},
            "volume": {"index_volume": index_volume}}


def side_rows(rows: list[dict], d: int, kind: str | None = None) -> list[dict]:
    return [r for r in rows if r["direction"] == d and (kind is None or r["kind"] == kind)]


def stress_rupees(rows: list[dict], key: str) -> int | None:
    values = [r[key]["st_r"] * r["risk"] * r["lot"] for r in rows if r.get(key) and r[key].get("st_r") is not None]
    return round(sum(values)) if values else None


def group_full(rows: list[dict], key: str = "recorded") -> dict:
    """The review's line plus rupees after stress, and without the best day and the best idea."""
    line = rep.group_line(rows, key)
    priced = [r for r in rows if r.get(key)]
    line["stress_rs"] = stress_rupees(rows, key)
    if priced:
        day: dict[str, float] = defaultdict(float)
        for r in priced:
            day[r["session"]] += r[key]["net_r"]
        best_day = max(day, key=day.get)
        best = max(priced, key=lambda r: r[key]["net_r"])
        without_day = rep.group_line([r for r in priced if r["session"] != best_day], key)
        without_idea = rep.group_line([r for r in priced if r is not best], key)
        pick = ("priced", "sessions", "mean_r", "ci95", "rs_total")
        line["without_best_day"] = {"day": best_day, **{k: without_day.get(k) for k in pick}}
        line["without_best_idea"] = {"idea": best.get("label"), **{k: without_idea.get(k) for k in pick}}
    return line


class SymbolFrames:
    """One symbol's frames and helpers, per average, built once."""

    def __init__(self, bars: list) -> None:
        self.bars = bars
        self.facts = ec.build_days(bars)
        self.frames = {tf: ec.build_frame(bars, tf) for tf in TIMEFRAMES}
        self.views = {avg: {tf: ec.with_average(self.frames[tf], avg) for tf in TIMEFRAMES} for avg in AVERAGE_NAMES}
        self.pairs = {avg: {tf: ec.crosses(self.views[avg][tf]) for tf in TIMEFRAMES} for avg in AVERAGE_NAMES}
        self.others = {avg: {tf: ec.cross_times(self.views[avg][tf], *self.pairs[avg][tf]) for tf in TIMEFRAMES} for avg in AVERAGE_NAMES}
        self.every = {avg: {tf: np.sort(np.concatenate(self.pairs[avg][tf])) for tf in TIMEFRAMES} for avg in AVERAGE_NAMES}
        self.back = {avg: {tf: ec.pullbacks(self.views[avg][tf], *self.pairs[avg][tf]) for tf in TIMEFRAMES} for avg in AVERAGE_NAMES}


def last_closed(fr: ec.Frame, at_minutes: int) -> int:
    """Index of the last candle closed by ``at_minutes``; -1 when none. Later candles are never looked at."""
    return int(np.searchsorted(fr.close_at, at_minutes, "right")) - 1


def idea_features(sf: SymbolFrames, average: str, tf: int, candle: int, d: int, nifty: ec.Reference, table: DayTable, dte: float) -> dict[str, float]:
    idx, dirs = np.array([candle]), np.array([d])
    known = ec.features(sf.frames, tf, idx, dirs, sf.facts, nifty, sf.others[average], sf.every[average][tf], view=sf.views[average][tf])
    columns = table.columns(sf.frames[tf].day[idx], REPRESENTATIVE_STOCK)
    columns["dte"] = np.array([dte])
    return {k: float(v[0]) for k, v in {**known, **columns}.items()}


def run_layer_a(data: Path, work: Path) -> dict:
    """Layer A's whole result (written to ``work/a.json``): the EMA at the top level, DEMA under ``dema``, one correction."""
    from backtest.core import data_root, engine, load_config
    from backtest.core.data import Cache
    from backtest.tools import alert_filter_lab as lab
    config = load_config()
    cache = Cache(data_root(config), config)
    ctx = engine.Context(config, cache)
    table = DayTable(ctx, engine.regime_labeller(ctx), cache.daily(config["fetch"]["vix_symbol"]))
    sessions = lab.idea_sessions(Path(data), A_FROM, A_TO)
    bars = lab.RecordedBars(Path(data), sessions)
    rows = lab.load_ideas(Path(data), A_FROM, A_TO, bars)
    known = lab.card_facts(Path(data), A_FROM, A_TO)
    memo: dict = {}
    nifty_bars = bars.underlying("NIFTY")
    nifty = ec.Reference(nifty_bars)
    frames: dict[str, SymbolFrames | None] = {}

    def frames_of(symbol: str) -> SymbolFrames | None:
        if symbol not in frames:
            held = bars.underlying(symbol)
            frames[symbol] = SymbolFrames(held) if len(held) > 200 else None
        return frames[symbol]

    by_average: dict[str, dict] = {}
    all_states: dict[str, dict] = {}
    tests = Tests()
    for average in AVERAGE_NAMES:
        states: dict[int, dict[str, dict]] = {}
        for tf in TIMEFRAMES:
            states[tf] = {}
            memo = {}                 # one timeframe's candles at a time: the evaluator keeps them per idea time
            for r in lab.evaluate_rows(rows, bars.underlying, cross_config(tf, 1, False, average), nifty_bars, memo):
                cross = next((c for c in r["conditions"] if c["key"] == "ema_cross"), None)
                value = (cross or {}).get("value") or {}
                aligned = bool(value.get("aligned"))     # never from the rounded values: a fresh cross can round to no gap
                states[tf][r["id"]] = {"state": (cross or {}).get("state", af.NO_DATA), "aligned": aligned,
                                       "since": value.get("candles_since_cross") if aligned else None, "at": r["evaluated_at"]}
            for r in lab.evaluate_rows(rows, bars.underlying, cross_config(tf, 20, True, average), nifty_bars, memo):
                states[tf][r["id"]]["st_both"] = not any(key.startswith("supertrend") for key in (*r["failed"], *r["no_data"]))

        def within(row: dict, tf: int, n: int, st=states) -> bool:
            s = st[tf][row["id"]]
            return s["aligned"] and s["since"] is not None and s["since"] < n

        result = _layer_a_tables(rows, states, within, sessions)
        result["pullback"] = _layer_a_pullback(rows, average, frames_of)
        result["frame_disagreed_with_evaluator"] = _layer_a_cuts(tests, rows, average, states, within, frames_of, nifty, table, known, sessions)
        by_average[average] = result
        all_states[average] = states
    half = len(sessions) // 2
    correction = apply_correction(tests.rows, _config_minimums()[0], A_MIN_N, A_MIN_SESSIONS)
    out = by_average["EMA9/20"]
    out["dema"] = by_average["DEMA10/20"]
    out["bars_source_by_idea"] = lab.source_counts(rows, bars)
    out["side_by_side"] = _layer_a_side_by_side(rows, all_states)
    out["cuts"] = {"correction": correction, "min_n_per_half": A_MIN_N, "min_sessions_per_half": A_MIN_SESSIONS, "half_split": sessions[half],
                   "held": [r for r in tests.rows if r["verdict"] in (ec.HOLDS, ec.HOLDS_AND_PAYS)],
                   "judged": [r for r in tests.rows if r["verdict"] != ec.CANNOT_TELL]}
    (work / "a.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    return out


def run_layer_a_index(data: Path, work: Path) -> dict:
    """The index ideas under the three readings of the volume rule, per average, timeframe and direction (``work/a_index.json``)."""
    from backtest.tools import alert_filter_lab as lab
    sessions = lab.idea_sessions(Path(data), A_FROM, A_TO)
    bars = lab.RecordedBars(Path(data), sessions)
    rows = [r for r in lab.load_ideas(Path(data), A_FROM, A_TO, bars) if r["is_index"]]
    nifty_bars, memo = bars.underlying("NIFTY"), {}
    out: dict = {"label": "Index ideas. Future volume = NEAR_MONTH_FUTURE_AS_RECORDED; a partial day counts as no volume.",
                 "ideas": len(rows), "options": sum(r["kind"] == "OPTION" for r in rows),
                 "priced": sum(bool(r["recorded"]) and r["kind"] == "OPTION" for r in rows),
                 "priced_all": group_full([r for r in rows if r["kind"] == "OPTION"]), "tables": {}}
    for average in AVERAGE_NAMES:
        for tf in TIMEFRAMES:
            for within_name, n in (("within 1", 1), ("within 3", 3), ("last hour", last_hour_bars(tf))):
                for reading, make in INDEX_READINGS.items():
                    done = lab.evaluate_rows(rows, bars.underlying, make(tf, n, average), nifty_bars, memo)
                    for d, name in DIRECTIONS.items():
                        mine = side_rows(done, d, "OPTION")
                        picked = [r for r in mine if r["verdict"] == af.QUALIFIES]
                        out["tables"][f"{average}|{tf}|{within_name}|{reading}|{name}"] = {
                            "ideas": len(mine), "qualify": len(picked), "no_data": sum(r["verdict"] == af.UNKNOWN for r in mine),
                            "options": group_full(picked)}
    (work / "a_index.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    return out


def text_a_index(x: dict) -> list[str]:
    lines = ["INDEX IDEAS (the volume rule, owner 6 Nov)", x["label"], f"{x['ideas']} index ideas, {x['options']} option ideas, {x['priced']} priced",
             a_line("all index", x["priced_all"]), ""]
    for key, t in x["tables"].items():
        average, tf, within_name, reading, name = key.split("|")
        if within_name == "within 3" and tf != "15":
            continue
        lines.append(f"{average} {tf}m {within_name} {name}, {reading}: qualify {t['qualify']} of {t['ideas']}, no data {t['no_data']}")
        if t["options"].get("priced"):
            lines.append(a_line("  priced", t["options"]))
    return lines


def _layer_a_side_by_side(rows: list[dict], states: dict) -> dict:
    """Per timeframe and direction, option ideas crossing within 1 candle and in the last hour: EMA, DEMA, both, each alone, and
    how many candles earlier the DEMA crossed where both have a recent cross."""
    options = [r for r in rows if r["kind"] == "OPTION"]
    ema, dem = states["EMA9/20"], states["DEMA10/20"]

    def hit(st, r, tf, n):
        s = st[tf][r["id"]]
        return s["aligned"] and s["since"] is not None and s["since"] < n

    out: dict = {}
    for tf in TIMEFRAMES:
        for reading, n in (("within 1", 1), ("last hour", last_hour_bars(tf))):
            for d, name in DIRECTIONS.items():
                mine = side_rows(options, d)
                a = {r["id"] for r in mine if hit(ema, r, tf, n)}
                b = {r["id"] for r in mine if hit(dem, r, tf, n)}
                gaps = [dem[tf][r["id"]]["since"] - ema[tf][r["id"]]["since"] for r in mine
                        if dem[tf][r["id"]]["since"] is not None and ema[tf][r["id"]]["since"] is not None]
                out[f"{tf}|{reading}|{name}"] = {
                    "ema": group_full([r for r in mine if r["id"] in a]), "dema": group_full([r for r in mine if r["id"] in b]),
                    "both": group_full([r for r in mine if r["id"] in a & b]),
                    "ema_only": group_full([r for r in mine if r["id"] in a - b]), "dema_only": group_full([r for r in mine if r["id"] in b - a]),
                    "dema_bars_earlier_median": float(np.median(gaps)) if gaps else None, "aligned_both": len(gaps)}
    return out


def _layer_a_tables(rows: list[dict], states: dict, within, sessions: list[str]) -> dict:
    options = [r for r in rows if r["kind"] == "OPTION"]
    stocks = [r for r in rows if r["kind"] == "EQUITY"]
    out = {"label": LABEL_A, "sessions": sessions,
           "counts": {"ideas": len(rows), "options": len(options), "stocks": len(stocks),
                      "options_priced": sum(bool(r["recorded"]) for r in options),
                      "stock_priced": sum(bool(r["recorded"]) for r in stocks),
                      "no_bars": sum(states[15][r["id"]]["state"] == af.NO_DATA for r in rows)},
           "the_91": {}, "timeframes": {}}
    named = [r for r in rows if within(r, 15, 1)]
    out["the_91"] = {"count": len(named), "by_side": dict(Counter(r["side"] for r in named)),
                     "options": group_full([r for r in named if r["kind"] == "OPTION"]),
                     "options_todays": group_full([r for r in named if r["kind"] == "OPTION"], "todays"),
                     "CE": group_full([r for r in named if r["side"] == "CE"]), "PE": group_full([r for r in named if r["side"] == "PE"]),
                     "stock_buy": group_full([r for r in named if r["side"] == "STOCK_BUY"]),
                     "stock_sell": group_full([r for r in named if r["side"] == "STOCK_SELL"]),
                     "random_pick": rep.random_pick_benchmark([r for r in named if r["kind"] == "OPTION"], options, "recorded"),
                     "ideas": [{"session": r["session"], "idea": r["label"], "side": r["side"],
                                "net_r": (r["recorded"] or {}).get("net_r"), "net_rs": (r["recorded"] or {}).get("net_rs"),
                                "hits": (r["recorded"] or {}).get("hits")} for r in sorted(named, key=lambda r: r["session"])]}
    for tf in TIMEFRAMES:
        block = {}
        for reading, n in (("within 1", 1), ("within 2", 2), ("within 3", 3), ("last hour", last_hour_bars(tf))):
            picked = [r for r in rows if within(r, tf, n)]
            lines = {}
            for d, name in DIRECTIONS.items():
                both = side_rows(picked, d)
                opts = side_rows(picked, d, "OPTION")
                st_opts = [r for r in opts if states[tf][r["id"]]["st_both"]]
                lines[name] = {"qualify": len(both), "options": group_full(opts), "options_todays": group_full(opts, "todays"),
                               "options_st_both": group_full(st_opts), "qualify_st_both": sum(states[tf][r["id"]]["st_both"] for r in both),
                               "stocks": group_full(side_rows(picked, d, "EQUITY")),
                               "random_pick": rep.random_pick_benchmark(opts, options, "recorded")}
            block[reading] = {"bars": n, **lines}
        out["timeframes"][str(tf)] = block
    out["overlap"] = _overlap(rows, options, within)
    out["since_cross"] = _since_cross(options, states)
    return out


def _overlap(rows: list[dict], options: list[dict], within) -> dict:
    """How many timeframes crossed for one idea, and does more than one do better?"""
    out: dict = {"pairs_within_1": {}, "by_count": {}}
    for a, b in combinations(TIMEFRAMES, 2):
        out["pairs_within_1"][f"{a}+{b}"] = sum(within(r, a, 1) and within(r, b, 1) for r in rows)
    for reading, reach in (("within 1 candle", lambda tf: 1), ("in the last hour", last_hour_bars)):
        block = {}
        for r in options:
            r["_k"] = sum(within(r, tf, reach(tf)) for tf in TIMEFRAMES)
        for label, test in (("none", lambda k: k == 0), ("one timeframe", lambda k: k == 1), ("two", lambda k: k == 2), ("three or more", lambda k: k >= 3)):
            for d, name in DIRECTIONS.items():
                block[f"{label}|{name}"] = group_full([r for r in side_rows(options, d) if test(r["_k"])])
        out["by_count"][reading] = block
    for r in options:
        r.pop("_k", None)
    return out


def _since_cross(options: list[dict], states: dict) -> dict:
    """The review saw winners that crossed long before: option ideas by candles since the cross, per timeframe."""
    out = {}
    for tf in TIMEFRAMES:
        block: dict = {}
        for d, name in DIRECTIONS.items():
            mine = side_rows(options, d)
            for label, low, high in SINCE_BUCKETS:
                block[f"{label} candles|{name}"] = group_full([r for r in mine if states[tf][r["id"]]["since"] is not None and low <= states[tf][r["id"]]["since"] <= high])
            block[f"aligned, older than 30|{name}"] = group_full([r for r in mine if states[tf][r["id"]]["aligned"] and states[tf][r["id"]]["since"] is None])
            block[f"against|{name}"] = group_full([r for r in mine if states[tf][r["id"]]["state"] != af.NO_DATA and not states[tf][r["id"]]["aligned"]])
        out[str(tf)] = block
    return out


def _at_minutes(row: dict) -> int | None:
    at = row["entry_at"] or row["card_at"]
    return None if at is None else int(at.timestamp()) // 60


def _layer_a_pullback(rows: list[dict], average: str, frames_of) -> dict:
    """Ideas whose last 3 closed candles hold the first pullback to the fast line after a cross, the Layer B definition."""
    out = {}
    for tf in TIMEFRAMES:
        picked = []
        for r in rows:
            at, sf = _at_minutes(r), frames_of(r["symbol"])
            if at is None or sf is None:
                continue
            i = last_closed(sf.frames[tf], at)
            back, sides = sf.back[average][tf]
            pos = np.searchsorted(back, i, "right")
            recent = back[max(pos - 3, 0):pos]
            recent_sides = sides[max(pos - 3, 0):pos]
            if any(i - b < 3 and s == r["direction"] for b, s in zip(recent, recent_sides)):
                picked.append(r)
        out[str(tf)] = {name: {"qualify": len(side_rows(picked, d)), "options": group_full(side_rows(picked, d, "OPTION"))}
                        for d, name in DIRECTIONS.items()}
    return out


def _layer_a_cuts(tests: Tests, rows, average: str, states, within, frames_of, nifty, table, known, sessions) -> int:
    """Crosses within A_CUT_WITHIN candles, per timeframe and direction, earlier half of the sessions against the later. Adds
    to ``tests``; returns how many crosses the frames did not see (must stay 0)."""
    half = len(sessions) // 2
    early_days = set(sessions[:half])
    disagreed = 0
    for tf in TIMEFRAMES:
        for d, name in DIRECTIONS.items():
            label = {"average": average, "group": "OPTION", "tf": tf, "direction": name, "kind": "single"}
            picked = [r for r in side_rows(rows, d, "OPTION") if r["recorded"] and within(r, tf, A_CUT_WITHIN)]
            built = []
            for r in picked:
                sf = frames_of(r["symbol"])
                if sf is None:
                    continue
                candle = last_closed(sf.frames[tf], _at_minutes(r)) - states[tf][r["id"]]["since"]
                if candle not in sf.every[average][tf]:     # the frame must see the cross the evaluator saw
                    disagreed += 1
                    continue
                expiry = known["expiry"].get(r["id"])
                dte = (date.fromisoformat(expiry) - date.fromisoformat(r["session"])).days if expiry else -1
                built.append((r, idea_features(sf, average, tf, candle, d, nifty, table, float(dte))))
            if not built:
                for cut, labels in {**ec.CUT_LEVELS, **EXTRA_CUTS}.items():
                    for level in labels:
                        tests.add(**label, cut=cut, level=level, early={"n": 0, "sessions": 0}, late={"n": 0, "sessions": 0})
                continue
            ev = {k: np.array([f[k] for _, f in built], dtype=float) for k in FEATURE_COLUMNS}
            codes = ec.cuts(ev)
            for cut, edges in EXTRA_EDGES.items():
                values = {"option spread at entry": [r["spread_pct"] for r, _ in built],
                          "option OI at the card, lots": [known["oi"].get(r["id"]) for r, _ in built],
                          "IV level on the card": [known["iv"].get(r["id"]) for r, _ in built]}[cut]
                raw = np.array([np.nan if v is None else v for v in values], dtype=float)
                code = np.digitize(raw, edges).astype(np.int8)
                code[np.isnan(raw)] = -1
                codes[cut] = code
            y = np.array([r["recorded"]["net_r"] for r, _ in built])
            day = np.array([ec.to_day(date.fromisoformat(r["session"])) for r, _ in built])
            early = np.array([r["session"] in early_days for r, _ in built])
            for cut, labels in {**ec.CUT_LEVELS, **EXTRA_CUTS}.items():
                for i, level in enumerate(labels):
                    yes, no = codes[cut] == i, (codes[cut] >= 0) & (codes[cut] != i)
                    out = {}
                    for part, w in (("early", early), ("late", ~early)):
                        out[part] = _round(ec.Cell(y[w], day[w]).lift(yes[w], no[w]), 4) if w.any() else {"n": 0, "sessions": 0}
                    tests.add(**label, cut=cut, level=level, early=out["early"], late=out["late"])
    return disagreed


# -------------------------------------------------------------------------------------------------------- the report

def _r(v, places: int = 3) -> str:
    return "-" if v is None else f"{v:+.{places}f}"


def _ci(ci) -> str:
    return f"[{ci[0]:+.2f},{ci[1]:+.2f}]" if ci else "-"


A_HEAD = (f"{'':14}{'ideas':>6}{'priced':>7}{'ses':>4}{'T1':>4}{'T2':>4}{'T3':>4}{'stop':>5}{'meanR':>8}{'95% CI (sessions)':>18}"
          f"{'Rs total':>10}{'stressR':>8}{'stressRs':>10}{'ex-bestday':>11}{'ex-bestidea':>12}")


def a_line(name: str, g: dict, qualify: int | None = None) -> str:
    if not g.get("priced"):
        return f"{name[:13]:14}{(qualify if qualify is not None else g.get('ideas', 0)):>6}{0:>7}"
    return (f"{name[:13]:14}{(qualify if qualify is not None else g['ideas']):>6}{g['priced']:>7}{g['sessions']:>4}{g['t1']:>4}{g['t2']:>4}{g['t3']:>4}"
            f"{g['stopped']:>5}{_r(g['mean_r']):>8}{_ci(g.get('ci95')):>18}{g['rs_total']:>+10d}{_r(g.get('stress_r')):>8}"
            f"{(g.get('stress_rs') if g.get('stress_rs') is not None else 0):>+10d}{_r(g['without_best_day'].get('mean_r')):>11}{_r(g['without_best_idea'].get('mean_r')):>12}")


def text_a(a: dict) -> list[str]:
    lines = [LABEL_A, f"Counts: {a['counts']}", f"Bars source per idea: {a['bars_source_by_idea']}", ""]
    for average, block in (("EMA 9/20", a), ("DEMA 10/20", a["dema"])):
        lines += ["#" * 20 + f" {average} " + "#" * 20]
        named = block["the_91"]
        title = "THE NAMED GROUP (the 91)" if average == "EMA 9/20" else "The same reading with DEMA"
        lines += [f"{title}: 15 minutes, within 1 candle, the cross alone: {named['count']} ideas {named['by_side']}", A_HEAD,
                  a_line("options", named["options"]), a_line("options today", named["options_todays"]), a_line("CE", named["CE"]), a_line("PE", named["PE"]),
                  a_line("stock buy", named["stock_buy"]), a_line("stock sell", named["stock_sell"]),
                  f"Against random picks, same session and side: {named['random_pick']}", ""]
        for reading in ("within 1", "within 2", "within 3", "last hour"):
            lines += [f"OPTION IDEAS, CROSS {reading.upper()} (ideas = stock + option qualifying; priced = options with a real result)", A_HEAD]
            for tf in TIMEFRAMES:
                b = block["timeframes"][str(tf)][reading]
                for name in DIRECTIONS.values():
                    lines.append(a_line(f"{tf}m {name}", b[name]["options"], b[name]["qualify"]))
            lines.append("")
        lines += ["SUPERTREND RULE: option ideas with no Supertrend, then with both 7,3 and 10,3 on the idea's side, read on 15 minutes for a 5 or 10 minute cross", A_HEAD]
        for reading in ("within 1", "last hour"):
            for tf in TIMEFRAMES:
                b = block["timeframes"][str(tf)][reading]
                for name in DIRECTIONS.values():
                    lines.append(a_line(f"{tf}m {name[5:]} {reading[:1]}", b[name]["options"], b[name]["qualify"]))
                    lines.append(a_line(f"{tf}m {name[5:]} ST", b[name]["options_st_both"], b[name]["qualify_st_both"]))
        lines += ["", "STOCK (cash) IDEAS, CROSS WITHIN 1", A_HEAD]
        for tf in TIMEFRAMES:
            for name in DIRECTIONS.values():
                lines.append(a_line(f"{tf}m {name}", block["timeframes"][str(tf)]["within 1"][name]["stocks"]))
        lines += ["", "OVERLAP: ideas crossing on both of two timeframes, within 1 candle", "  " + ", ".join(f"{k} {v}" for k, v in block["overlap"]["pairs_within_1"].items())]
        for reading, part in block["overlap"]["by_count"].items():
            lines += [f"Options by how many timeframes crossed {reading}", A_HEAD]
            lines += [a_line(k.replace("|", " ")[:13], g) for k, g in part.items()]
        lines += ["", "CANDLES SINCE THE CROSS, all option ideas (the review saw winners with old crosses)", A_HEAD]
        for tf in (15, 60, 5):
            for k, g in block["since_cross"][str(tf)].items():
                lines.append(a_line(f"{tf}m {k}".replace("candles|", "").replace("|", " "), g))
        lines += ["", "PULLBACK: first touch of the fast line after the cross, in the last 3 closed candles", A_HEAD]
        for tf in TIMEFRAMES:
            for name in DIRECTIONS.values():
                b = block["pullback"][str(tf)][name]
                lines.append(a_line(f"{tf}m {name}", b["options"], b["qualify"]))
        lines.append("")
    lines += ["EMA 9/20 AGAINST DEMA 10/20, option ideas: each alone, both, only one; DEMA earlier = median candles the DEMA crossed before the EMA, where both have a cross in 30 candles", A_HEAD]
    for key, s in a["side_by_side"].items():
        tf, reading, name = key.split("|")
        lines.append(f"{tf}m {name}, {reading}: DEMA earlier {s['dema_bars_earlier_median']} candles (over {s['aligned_both']} ideas)")
        for part in ("ema", "dema", "both", "ema_only", "dema_only"):
            lines.append(a_line(part, s[part]))
    c = a["cuts"]
    lines += ["", f"WHEN IT WORKS, LAYER A: crosses within {A_CUT_WITHIN} candles, earlier sessions (to before {c['half_split']}) against later; needs "
              f"{c['min_n_per_half']} priced and {c['min_sessions_per_half']} sessions in each half: {c['correction']}"]
    lines += [f"  {r['average']} {r['tf']}m {r['direction']} {r['cut']} = {r['level']}: earlier {_r(r['early'].get('mean'))} (n {r['early'].get('n')}), later {_r(r['late'].get('mean'))} (n {r['late'].get('n')}), {r['verdict']}, q {r['early_q']}"
              for r in c["judged"]]
    return lines


B_HEAD = (f"{'':17}{'n':>8}{'ses':>6}{'netR':>7}{'95% CI (sessions)':>18}{'gross':>7}{'ctrl':>7}{'T2%':>6}{'T1%':>6}{'stop%':>6}{'MFE':>6}{'MAE':>6}"
          f"{'+1bar':>7}{'+3bar':>7}{'+6bar':>7}{'EOD':>7}{'ATR%':>6}")


def b_line(name: str, h: dict, control: dict | None = None) -> str:
    if not h.get("n"):
        return f"{name[:16]:17}{0:>8}"
    return (f"{name[:16]:17}{h['n']:>8}{h['sessions']:>6}{_r(h['mean']):>7}{_ci(h.get('ci95')):>18}{_r(h['gross']):>7}{_r((control or {}).get('mean')):>7}"
            f"{h['t2_pct']:>6.1f}{h['t1_pct']:>6.1f}{h['stop_pct']:>6.1f}{h['mfe']:>6.2f}{h['mae']:>6.2f}{_r(h.get('f1')):>7}{_r(h.get('f3')):>7}{_r(h.get('f6')):>7}{_r(h['feod']):>7}{h['atr_pct']:>6.2f}")


def _rows_of(b: dict, average: str, group: str, window: str, part: str) -> list[str]:
    out = []
    for tf in TIMEFRAMES:
        for name in DIRECTIONS.values():
            c = b["cells"][f"{average}|{group}|{tf}|{name}"][window]
            out.append(b_line(f"{tf}m {name}", c[part], c["control"]))
    return out


def text_b(b: dict, meta: dict) -> list[str]:
    win = meta["windows"]
    lines = [LABEL_B, f"Development {win['range']}, {win['development']} sessions ({win['selection']} earlier to {SELECTION_END}, {win['later']} later from {OOS_FROM}); "
             f"holdout from {win['holdout_from']} and embargo {win['embargo']} never read; {win['short_sessions_left_out']} short special sessions left out. "
             f"Symbols {len(meta['symbols'])}; left out for too few bars: {meta['no_bars']}", ""]
    for average in AVERAGE_NAMES:
        for group in GROUPS.values():
            for window in ("earlier", "later"):
                lines += [f"{average}, {group}, {window}: the cross, entry next bar, stop 1 ATR, target 2 ATR, flat by the plan exit. netR after the {ec.COST_PCT_OF_SPOT} % of spot yardstick. ctrl = evenly spaced candles walked the same way.", B_HEAD]
                lines += _rows_of(b, average, group, window, "cross") + [""]
        lines.append(f"PULLBACK, {average}: first touch of the fast line after the cross (within 20 candles), entry next bar, same walk")
        for group in GROUPS.values():
            for window in ("earlier", "later"):
                lines += [f"{group}, {window}", B_HEAD] + _rows_of(b, average, group, window, "pullback") + [""]
        lines.append(f"SUPERTREND RULE, {average}: the cross with no Supertrend (first line) and with both 7,3 and 10,3 with it (ST), read on 15 minutes for 5 and 10, its own candle from 15 up")
        for group in GROUPS.values():
            for window in ("earlier", "later"):
                lines += [f"{group}, {window}", B_HEAD]
                for tf in TIMEFRAMES:
                    for name in DIRECTIONS.values():
                        c = b["cells"][f"{average}|{group}|{tf}|{name}"][window]
                        lines.append(b_line(f"{tf}m {name}", c["cross"], c["control"]))
                        lines.append(b_line(f"{tf}m {name[5:]} ST", c["st_both"], c["control"]))
                lines.append("")
        lines.append(f"BY REGIME, {average} (NIFTY daily trend at the previous close): target before stop %, netR, n")
        for group in GROUPS.values():
            lines.append(f"{group:25}" + "".join(f"{reg + ' earlier':>24}{reg + ' later':>24}" for reg in ec.REGIME_CODES))
            for tf in TIMEFRAMES:
                for name in DIRECTIONS.values():
                    cell = b["cells"][f"{average}|{group}|{tf}|{name}"]
                    parts = []
                    for reg in ec.REGIME_CODES:
                        for window in ("earlier", "later"):
                            h = cell[window]["regime"][reg]
                            parts.append(f"{h.get('t2_pct', 0) or 0:>7.1f}%{_r(h.get('mean')):>8}{h.get('n', 0):>8}")
                    lines.append(f"{f'{tf}m {name}':25}" + "".join(parts))
        lines.append("")
    lines += ["EMA 9/20 AGAINST DEMA 10/20: signals, net R, stops, whipsaws (next cross within 5 candles), overlap (a cross of the other within 6 candles), who crossed first"]
    head = (f"{'':22}{'n E':>8}{'n D':>8}{'netR E':>8}{'netR D':>8}{'stop E':>8}{'stop D':>8}{'whip E':>8}{'whip D':>8}{'same E%':>8}{'same D%':>8}"
            f"{'D early':>8}{'D 1st%':>8}{'same%':>7}{'E alone':>9}{'D alone':>9}")
    for group in GROUPS.values():
        for window in ("earlier", "later"):
            lines += [f"{group}, {window}", head]
            for tf in TIMEFRAMES:
                for name in DIRECTIONS.values():
                    s = b["side_by_side"][f"{group}|{tf}|{name}"][window]
                    e, d = s["EMA9/20"], s["DEMA10/20"]
                    lines.append(f"{f'{tf}m {name}':22}{e.get('n', 0):>8}{d.get('n', 0):>8}{_r(e.get('mean')):>8}{_r(d.get('mean')):>8}{e.get('stop_pct', 0) or 0:>8.1f}{d.get('stop_pct', 0) or 0:>8.1f}"
                                 f"{e.get('whip_pct') or 0:>8.1f}{d.get('whip_pct') or 0:>8.1f}{e.get('same_signal_pct') or 0:>8.1f}{d.get('same_signal_pct') or 0:>8.1f}"
                                 f"{_r(s['dema_bars_earlier_mean'], 2):>8}{s['dema_first_pct'] or 0:>8.1f}{s['same_candle_pct'] or 0:>7.1f}{_r(e['alone'].get('mean')):>9}{_r(d['alone'].get('mean')):>9}")
            lines.append("")
    lines += ["DEMA AGAINST EMA, corrected:"]
    lines += [f"  {r['group']} {r['tf']}m {r['direction']}: DEMA {_r(r['early'].get('mean'))} vs EMA {_r(r['early'].get('other_mean'))} earlier, {_r(r['late'].get('mean'))} vs {_r(r['late'].get('other_mean'))} later: {r['verdict']}" for r in b["dema_vs_ema"]]
    lines += ["", f"CORRECTION: Benjamini-Hochberg q {b['q']} over every earlier-window comparison, EMA and DEMA together, then over the later-window results of the survivors. Minimum {b['min_n']} events and {b['min_sessions']} sessions in each window, else CANNOT TELL.",
              f"  {b['correction']}", "", "CONDITIONS THAT HELD IN BOTH WINDOWS"]
    held = sorted(b["held"], key=lambda r: (r["average"], r["group"], r["direction"], r["tf"], r["kind"], r["cut"]))
    line = "  {average} {group} {tf}m {direction} [{kind}] {cut} {level}: earlier {e} vs {eo} (n {en}), later {l} vs {lo} (n {ln}), q {q1}/{q2}{v}"

    def show(r, verdict=True):
        return line.format(average=r["average"], group=r["group"], tf=r["tf"], direction=r["direction"], kind=r["kind"], cut=r["cut"], level=r["level"],
                           e=_r(r["early"].get("mean")), eo=_r(r["early"].get("other_mean")), en=r["early"].get("n"), l=_r(r["late"].get("mean")),
                           lo=_r(r["late"].get("other_mean")), ln=r["late"].get("n"), q1=r["early_q"], q2=r["late_q"], v=f": {r['verdict']}" if verdict else "")
    lines.append(f"  After the check before costs and the interval: {b['firmness']}")
    lines.append("  Net R above zero with the interval, in both windows, and better before costs:")
    lines += [show(r) for r in held if r.get("net_firm")] or ["  none"]
    lines.append("  Above zero after the yardstick and better before costs, interval not clear of zero:")
    lines += [show(r) + f", net low {r['net_low95']}" for r in held if r.get("gross_better") and not r.get("net_firm") and r["verdict"] == ec.HOLDS_AND_PAYS] or ["  none"]
    lines.append("  Better before costs but still below zero after them (single conditions; pairs are in the JSON):")
    lines += [show(r) + f", before costs {r['gross_diff']}" for r in held if r.get("gross_better") and r["verdict"] == ec.HOLDS and r["kind"] == "single"] or ["  none"]
    lines.append("  Better only after costs, because it picks wide-ATR moments (single conditions; pairs are in the JSON):")
    lines += [show(r) + f", before costs {r['gross_diff']}" for r in held if "gross_better" in r and not r["gross_better"] and r["kind"] == "single"] or ["  none"]
    lines.append("  The other comparisons that held:")
    lines += [show(r) for r in held if "gross_better" not in r] or ["  none"]
    lines += ["", "STRONGEST THAT FELL SHORT (better in both windows and above zero after the yardstick, but failed the correction)"]
    lines += [show(r, False) for r in b["top_lifts"]] or ["  none"]
    lines += ["", "CROSS AGAINST THE CONTROL, corrected"]
    lines += [show(r) for r in b["cross_vs_control"]]
    lines += ["", "PULLBACK AGAINST THE CROSS, corrected"]
    lines += [show(r) for r in b["pullback_vs_cross"]]
    lines += ["", "EVERY CUT: net R of the level, earlier/later, per timeframe"]
    for key, table in b["cut_table"].items():
        lines += ["", key, f"{'':52}" + "".join(f"{f'{tf}m':>14}" for tf in TIMEFRAMES)]
        for cut, levels in table.items():
            for level, per in levels.items():
                row = f"{(cut + ': ' + level)[:51]:52}"
                for tf in TIMEFRAMES:
                    p = per.get(tf) or {}
                    row += f"{_r(p.get('e'), 2):>7}/{_r(p.get('l'), 2):<6}"
                lines.append(row)
    return lines


def write_report(work: Path, out: Path, txt: Path, summary: Path | None) -> None:
    from backtest.core.holdout_once import digest
    q, min_n, min_sessions = _config_minimums()
    a = json.loads((work / "a.json").read_text(encoding="utf-8")) if (work / "a.json").exists() else None
    b = None
    meta = None
    if (work / "b_meta.json").exists():
        ev, control, meta = load_events(work)
        b = analyse_b(ev, control, q, min_n, min_sessions)
        b.update(q=q, min_n=min_n, min_sessions=min_sessions, meta=meta, events=int(len(ev["day"])), control_events=int(len(control["day"])))
        b["wins"] = win_table_b(ev, meta, ec.to_day(date.fromisoformat(SELECTION_END)))
        b["last_session_read"] = ec.from_day(int(max(ev["day"].max(), control["day"].max()))).isoformat()
    result = {"ticket": TICKET, "prereg_digest": digest(PREREG), "counted": comparison_count(), "holdout_spent": False, "layer_a": a, "layer_b": b}
    out.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    lines = [summary.read_text(encoding="utf-8").rstrip()] if summary and summary.exists() else []
    lines += ["", "=" * 40 + " LAYER A TABLES " + "=" * 40]
    lines += text_a(a) if a else ["Layer A not run"]
    wins_file = work / "a_wins.json"
    if wins_file.exists():
        result["layer_a_wins"] = json.loads(wins_file.read_text(encoding="utf-8"))
        lines += [""] + text_wins_a(result["layer_a_wins"])
    index_file = work / "a_index.json"
    if index_file.exists():
        index_ideas = json.loads(index_file.read_text(encoding="utf-8"))
        result["layer_a_index"] = index_ideas
        lines += [""] + text_a_index(index_ideas)
        out.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    lines += ["", "=" * 40 + " LAYER B TABLES " + "=" * 40]
    lines += (text_wins_b(b["wins"]) + text_b(b, meta)) if b else ["Layer B not run"]
    lines += ["", f"Registered: {result['counted']}; holdout spent: none; last session read in Layer B: {(b or {}).get('last_session_read')}"]
    txt.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--data", type=Path)
    parser.add_argument("--layer", choices=("a", "a-index", "a-wins", "b"))
    parser.add_argument("--work", type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--shard", help="k/n: this process's share of the symbols (Layer B)")
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--txt", type=Path)
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args(argv)
    if args.register:
        print(f"registered {register_trials()} rows; {comparison_count()}")
        return 0
    if not args.shard:
        lower_priority()
    if args.report:
        write_report(args.work, args.out, args.txt, args.summary)
        print(f"wrote {args.out}")
        return 0
    os.environ["MIA_BACKTEST_DATA_DIR"] = str(args.data / "replay-data" / "data")
    args.work.mkdir(parents=True, exist_ok=True)
    if args.layer == "a":
        run_layer_a(args.data, args.work)
    elif args.layer == "a-wins":
        run_layer_a_wins(args.data, args.work)
    elif args.layer == "a-index":
        run_layer_a_index(args.data, args.work)
    else:
        run_layer_b(args.work, args.limit, args.shard)
    print("done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
