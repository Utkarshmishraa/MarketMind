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
import re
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
FAMILIES = {1: "EMA_CROSS_TF_BREAKOUT", -1: "EMA_CROSS_TF_BREAKDOWN"}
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
                head = f"B|{group}|{tf}m|{name}"
                out += [(d, "UNDERLYING_REPLAY", f"{head}|CROSS_VS_CONTROL", 1), (d, "UNDERLYING_REPLAY", f"{head}|PULLBACK_VS_CROSS", 1)]
                out += [(d, "UNDERLYING_REPLAY", f"{head}|CUT={cut}", len(levels)) for cut, levels in ec.CUT_LEVELS.items()]
                out.append((d, "UNDERLYING_REPLAY", f"{head}|PAIRS", pairs))
            head = f"A|{tf}m|{name}"
            out += [(d, "REAL_OPTION", f"{head}|WITHIN={w}", 1) for w in (1, 2, 3, "LAST_HOUR")]
            out.append((d, "REAL_OPTION", f"{head}|PULLBACK", 1))
            out += [(d, "REAL_OPTION", f"{head}|CUT={cut}", len(levels)) for cut, levels in {**ec.CUT_LEVELS, **EXTRA_CUTS}.items()]
    return out


def comparison_count() -> dict:
    per_layer: Counter = Counter()
    rows: Counter = Counter()
    for _, layer, _, n in registered_variants():
        per_layer[layer] += n
        rows[layer] += 1
    return {"registered_rows": dict(rows), "comparisons": dict(per_layer), "total_comparisons": sum(per_layer.values())}


def register_trials(evaluated_at: str = "2026-11-06") -> int:
    from backtest import trial_ledger
    from backtest.core.holdout_once import digest
    version = digest(PREREG)[:12]
    rows = []
    for d, layer, variant, n in registered_variants():
        rows += [{**r, "exploratory": True, "comparisons": n} for r in trial_ledger.study_rows_for(
            TICKET, MODULE, [layer], evaluated_at, version, FAMILIES[d], [variant])]
    return trial_ledger.register(rows)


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


def symbol_events(bars: list, nifty: ec.Reference, table: DayTable, root: str, exit_minute: int) -> tuple[dict, dict]:
    """(events, control) of one symbol, development bars only: per-timeframe crosses and first pullbacks with what was known
    at the signal and what the underlying then did; control = evenly spaced candles walked both ways."""
    base, facts = ec.build_base(bars), ec.build_days(bars)
    frames = {tf: ec.build_frame(bars, tf) for tf in TIMEFRAMES}
    both = {tf: ec.crosses(frames[tf]) for tf in TIMEFRAMES}
    others = {tf: ec.cross_times(frames[tf], *both[tf]) for tf in TIMEFRAMES}
    events: dict[str, list] = defaultdict(list)
    control: dict[str, list] = defaultdict(list)
    for tf in TIMEFRAMES:
        fr = frames[tf]
        up, down = both[tf]
        every = np.sort(np.concatenate((up, down)))
        back, back_dirs = ec.pullbacks(fr, up, down)
        idx = np.concatenate((up, down, back)).astype(np.int64)
        dirs = np.concatenate((np.ones(len(up)), -np.ones(len(down)), back_dirs)).astype(np.int64)
        kind = np.concatenate((np.full(len(up) + len(down), ec.KIND_CROSS), np.full(len(back), ec.KIND_PULLBACK)))
        close_clock = ec.clock(fr.close_at[idx])
        in_session = close_clock <= exit_minute - ec.BASE_MINUTES
        idx, dirs, kind = idx[in_session], dirs[in_session], kind[in_session]
        if len(idx):
            done = ec.walk(base, fr.close_at[idx], fr.day[idx], fr.atr[idx], dirs, tf, exit_minute)
            good = done["valid"]
            idx, dirs, kind = idx[good], dirs[good], kind[good]
            known = ec.features(fr, idx, dirs, facts, nifty, frames[60], others, every)
            known.update(table.columns(fr.day[idx], root))
            for name in FEATURE_COLUMNS:
                events[name].append(np.asarray(known[name], dtype=np.float32))
            for name in RESULT_COLUMNS:
                events[name].append(done[name][good].astype(np.float32))
            events["atr_pct"].append((fr.atr[idx] / done["entry"][good] * 100).astype(np.float32))
            events["day"].append(fr.day[idx].astype(np.int32))
            events["tf"].append(np.full(len(idx), tf, dtype=np.int8))
            events["dir"].append(dirs.astype(np.int8))
            events["kind"].append(kind.astype(np.int8))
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


def run_layer_b(work: Path, limit: int | None = None) -> dict:
    """Events of every symbol to ``work/b/<symbol>.npz`` (a killed run resumes). Outcomes are not summarised here."""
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
    exit_minute = sum(int(p) * m for p, m in zip(plan_window("09:20")[2].split(":"), (60, 1)))
    target = work / "b"
    target.mkdir(parents=True, exist_ok=True)
    names = universe(cache, root)[:limit]
    meta = {"windows": {"range": windows["range"], "holdout_from": holdout_from, "embargo": windows["embargo"],
                        "development": len(development), "selection": len(windows["selection"]), "later": len(windows["oos"]),
                        "short_sessions_left_out": windows["short_sessions_left_out"]},
            "exit_minute": exit_minute, "symbols": [], "no_bars": []}
    for k, (symbol, opt_root, group) in enumerate(names):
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
    """Each cut level against the rest of its cell, then each pair of conditions, in the earlier and later window."""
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


def analyse_b(ev: dict, control: dict, q: float, min_n: int, min_sessions: int) -> dict:
    """Headlines, regimes, control and pullback comparisons, every cut and pair, corrected together."""
    y = ec.net_r(ev["r"], ev["atr_pct"])
    y_control = ec.net_r(control["r"], control["atr_pct"])
    codes = ec.cuts(ev)
    end_early = ec.to_day(date.fromisoformat(SELECTION_END))
    early_all, late_all = ev["day"] <= end_early, ev["day"] > end_early
    tests = Tests()
    cells: dict = {}
    cut_table: dict = {}
    for group, group_name in GROUPS.items():
        in_group = ev["group"] == group
        for tf in TIMEFRAMES:
            in_tf = in_group & (ev["tf"] == tf)
            control_tf = (control["group"] == group) & (control["tf"] == tf)
            for d, name in DIRECTIONS.items():
                sig = in_tf & (ev["dir"] == d)
                cross, back = sig & (ev["kind"] == ec.KIND_CROSS), sig & (ev["kind"] == ec.KIND_PULLBACK)
                plan = ev["mins"] <= 315
                c_mask = control_tf & (control["dir"] == d)
                label = {"group": group_name, "tf": tf, "direction": name}
                entry: dict = {}
                for w_name, w in (("earlier", early_all), ("later", late_all)):
                    ctrl_w = control["day"] <= end_early if w_name == "earlier" else control["day"] > end_early
                    entry[w_name] = {"cross": headline(ev, cross & w & plan, y), "pullback": headline(ev, back & w & plan, y),
                                     "control": headline(control, c_mask & ctrl_w, y_control)}
                    entry[w_name]["regime"] = {
                        reg: headline(ev, cross & w & plan & (ev["regime"] == code), y) for reg, code in ec.REGIME_CODES.items()}
                    years = ev["day"][cross & w & plan] // 365.25 + 1970
                    per_year = {}
                    for year in np.unique(years):
                        pick = years == year
                        per_year[str(int(year))] = round(float(y[cross & w & plan][pick].mean()), 3)
                    entry[w_name]["years"] = per_year
                cells[f"{group_name}|{tf}|{name}"] = {**label, **entry}
                # the signals of this cell in both windows, as one array view
                keep = np.nonzero(cross)[0]
                if not len(keep):
                    continue
                sub_codes = {k: v[keep] for k, v in codes.items()}
                evaluate_cell(tests, label, y[keep], ev["day"][keep], sub_codes, plan[keep], np.ones(len(keep), dtype=bool),
                              early_all[keep], late_all[keep])
                # the cross against its control, and the pullback against the cross
                yc = np.concatenate((y[cross & plan], y_control[c_mask]))
                dc = np.concatenate((ev["day"][cross & plan], control["day"][c_mask]))
                is_cross = np.concatenate((np.ones(int((cross & plan).sum()), dtype=bool), np.zeros(int(c_mask.sum()), dtype=bool)))
                _compare_pair(tests, label, "cross vs control", yc, dc, is_cross, end_early)
                yp = y[(cross | back) & plan]
                dp = ev["day"][(cross | back) & plan]
                _compare_pair(tests, label, "pullback vs cross", yp, dp, ev["kind"][(cross | back) & plan] == ec.KIND_PULLBACK, end_early)
    correction = apply_correction(tests.rows, q, min_n, min_sessions)
    for r in tests.rows:
        if r["kind"] == "single":
            cut_table.setdefault(f"{r['group']}|{r['direction']}", {}).setdefault(r["cut"], {}).setdefault(r["level"], {})[r["tf"]] = {
                "e": r["early"].get("mean"), "l": r["late"].get("mean"), "en": r["early"].get("n"), "ln": r["late"].get("n"), "v": r["verdict"]}
    held = [r for r in tests.rows if r["verdict"] in (ec.HOLDS, ec.HOLDS_AND_PAYS)]
    return {"cells": cells, "correction": correction, "cut_table": cut_table, "held": held,
            "cannot_tell": Counter(r["kind"] for r in tests.rows if r["verdict"] == ec.CANNOT_TELL),
            "pullback_vs_cross": [r for r in tests.rows if r["kind"] == "pullback vs cross"],
            "cross_vs_control": [r for r in tests.rows if r["kind"] == "cross vs control"],
            "top_lifts": _closest(tests.rows)}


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

def cross_config(tf: int, within: int) -> dict:
    return {"timeframe_minutes": tf, "ema": {"cross_within_bars": within}, "volume": {"enabled": False},
            "supertrend": {"require_green": False}}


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


def real_expiries(root: Path) -> dict[str, str]:
    from backtest.tools.alert_filter_lab import _ro
    main = _ro(Path(root) / "orchestrator-state" / "data" / "orchestrator.sqlite3")
    try:
        out = {}
        iv = {}
        oi = {}
        for r in main.execute("select idea_id,payload_json from ideas where opened_session between ? and ?", (A_FROM, A_TO)):
            p = json.loads(r["payload_json"])
            expiry = (p.get("contract") or {}).get("expiry")
            if expiry:
                out[r["idea_id"]] = expiry
            found = re.search(r"\bIV (\d+(?:\.\d+)?)%", " ".join(p.get("reasons") or []))
            if found:
                iv[r["idea_id"]] = float(found.group(1))
        for r in main.execute("select idea_id,oi_lots from idea_card_verdicts order by recorded_at"):
            if r["oi_lots"] is not None:
                oi[r["idea_id"]] = float(r["oi_lots"])
        return {"expiry": out, "iv": iv, "oi": oi}
    finally:
        main.close()


class SymbolFrames:
    """One symbol's frames and helpers, built once."""

    def __init__(self, bars: list) -> None:
        self.bars = bars
        self.facts = ec.build_days(bars)
        self.frames = {tf: ec.build_frame(bars, tf) for tf in TIMEFRAMES}
        self.pairs = {tf: ec.crosses(self.frames[tf]) for tf in TIMEFRAMES}
        self.others = {tf: ec.cross_times(self.frames[tf], *self.pairs[tf]) for tf in TIMEFRAMES}
        self.every = {tf: np.sort(np.concatenate(self.pairs[tf])) for tf in TIMEFRAMES}
        self.back = {tf: ec.pullbacks(self.frames[tf], *self.pairs[tf]) for tf in TIMEFRAMES}


def last_closed(fr: ec.Frame, at_minutes: int) -> int:
    """Index of the last candle closed by ``at_minutes``; -1 when none. Later candles are never looked at."""
    return int(np.searchsorted(fr.close_at, at_minutes, "right")) - 1


def idea_features(sf: SymbolFrames, tf: int, candle: int, d: int, nifty: ec.Reference, table: DayTable, dte: float) -> dict[str, float]:
    idx, dirs = np.array([candle]), np.array([d])
    known = ec.features(sf.frames[tf], idx, dirs, sf.facts, nifty, sf.frames[60], sf.others, sf.every[tf])
    columns = table.columns(sf.frames[tf].day[idx], REPRESENTATIVE_STOCK)
    columns["dte"] = np.array([dte])
    return {k: float(v[0]) for k, v in {**known, **columns}.items()}


def run_layer_a(data: Path, work: Path) -> dict:
    """Layer A's whole result (written to ``work/a.json``)."""
    from backtest.core import data_root, engine, load_config
    from backtest.core.data import Cache
    from backtest.tools import alert_filter_lab as lab
    config = load_config()
    cache = Cache(data_root(config), config)
    ctx = engine.Context(config, cache)
    table = DayTable(ctx, engine.regime_labeller(ctx), cache.daily(config["fetch"]["vix_symbol"]))
    main = lab._ro(Path(data) / "orchestrator-state" / "data" / "orchestrator.sqlite3")
    sessions = [r[0] for r in main.execute("select distinct opened_session from ideas where opened_session between ? and ? order by 1", (A_FROM, A_TO))]
    main.close()
    bars = lab.RecordedBars(Path(data), sessions)
    rows = lab.load_ideas(Path(data), A_FROM, A_TO, bars)
    known = real_expiries(Path(data))
    memo: dict = {}
    nifty_bars = bars.underlying("NIFTY")
    nifty = ec.Reference(nifty_bars)
    states: dict[int, dict[str, dict]] = {}
    for tf in TIMEFRAMES:
        states[tf] = {}
        for r in lab.evaluate_rows(rows, bars.underlying, cross_config(tf, 1), nifty_bars, memo):
            cross = next((c for c in r["conditions"] if c["key"] == "ema_cross"), None)
            value = (cross or {}).get("value") or {}
            aligned = bool(value) and r["direction"] * (value["fast"] - value["slow"]) > 0
            states[tf][r["id"]] = {"state": (cross or {}).get("state", af.NO_DATA), "aligned": aligned,
                                   "since": value.get("candles_since_cross") if aligned else None, "at": r["evaluated_at"]}
    frames: dict[str, SymbolFrames] = {}

    def frames_of(symbol: str) -> SymbolFrames | None:
        if symbol not in frames:
            held = bars.underlying(symbol)
            frames[symbol] = SymbolFrames(held) if len(held) > 200 else None
        return frames[symbol]

    def within(row: dict, tf: int, n: int) -> bool:
        s = states[tf][row["id"]]
        return s["aligned"] and s["since"] is not None and s["since"] < n

    result = _layer_a_tables(rows, states, within, sessions)
    result["bars_source_by_idea"] = lab.source_counts(rows, bars)
    result["pullback"] = _layer_a_pullback(rows, states, frames_of)
    result["cuts"] = _layer_a_cuts(rows, states, within, frames_of, nifty, table, known, sessions)
    (work / "a.json").write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    return result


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
                lines[name] = {"qualify": len(both), "options": group_full(opts), "options_todays": group_full(opts, "todays"),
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


def _layer_a_pullback(rows: list[dict], states: dict, frames_of) -> dict:
    """Ideas whose last 3 closed candles hold the first pullback to the fast EMA after a cross, the Layer B definition."""
    out = {}
    for tf in TIMEFRAMES:
        picked = []
        for r in rows:
            at, sf = _at_minutes(r), frames_of(r["symbol"]) if r["kind"] in ("OPTION", "EQUITY") else None
            if at is None or sf is None:
                continue
            fr = sf.frames[tf]
            i = last_closed(fr, at)
            back, sides = sf.back[tf]
            pos = np.searchsorted(back, i, "right")
            recent = back[max(pos - 3, 0):pos]
            recent_sides = sides[max(pos - 3, 0):pos]
            if any(i - b < 3 and s == r["direction"] for b, s in zip(recent, recent_sides)):
                picked.append(r)
        out[str(tf)] = {name: {"qualify": len(side_rows(picked, d)), "options": group_full(side_rows(picked, d, "OPTION"))}
                        for d, name in DIRECTIONS.items()}
    return out


def _layer_a_cuts(rows, states, within, frames_of, nifty, table, known, sessions) -> dict:
    """Crosses within A_CUT_WITHIN candles, per timeframe and direction, earlier half of the sessions against the later."""
    half = len(sessions) // 2
    early_days, tests = set(sessions[:half]), Tests()
    disagreed = 0
    for tf in TIMEFRAMES:
        for d, name in DIRECTIONS.items():
            picked = [r for r in side_rows(rows, d, "OPTION") if r["recorded"] and within(r, tf, A_CUT_WITHIN)]
            built = []
            for r in picked:
                sf = frames_of(r["symbol"])
                if sf is None:
                    continue
                fr = sf.frames[tf]
                candle = last_closed(fr, _at_minutes(r)) - states[tf][r["id"]]["since"]
                if candle not in sf.every[tf]:     # the frame must see the cross the evaluator saw
                    disagreed += 1
                    continue
                expiry = known["expiry"].get(r["id"])
                dte = (date.fromisoformat(expiry) - date.fromisoformat(r["session"])).days if expiry else -1
                built.append((r, idea_features(sf, tf, candle, d, nifty, table, float(dte))))
            if not built:
                for cut, labels in {**ec.CUT_LEVELS, **EXTRA_CUTS}.items():
                    for label in labels:
                        tests.add(group="OPTION", tf=tf, direction=name, kind="single", cut=cut, level=label,
                                  early={"n": 0, "sessions": 0}, late={"n": 0, "sessions": 0})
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
                for i, label in enumerate(labels):
                    yes, no = codes[cut] == i, (codes[cut] >= 0) & (codes[cut] != i)
                    out = {}
                    for part, w in (("early", early), ("late", ~early)):
                        out[part] = _round(ec.Cell(y[w], day[w]).lift(yes[w], no[w]), 4) if w.any() else {"n": 0, "sessions": 0}
                    tests.add(group="OPTION", tf=tf, direction=name, kind="single", cut=cut, level=label, early=out["early"], late=out["late"])
    correction = apply_correction(tests.rows, _config_minimums()[0], A_MIN_N, A_MIN_SESSIONS)
    return {"correction": correction, "frame_disagreed_with_evaluator": disagreed, "min_n_per_half": A_MIN_N, "min_sessions_per_half": A_MIN_SESSIONS, "half_split": sessions[half],
            "held": [r for r in tests.rows if r["verdict"] in (ec.HOLDS, ec.HOLDS_AND_PAYS)],
            "judged": [r for r in tests.rows if r["verdict"] != ec.CANNOT_TELL]}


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
    named = a["the_91"]
    lines += [f"THE NAMED GROUP: 15 minutes, within 1 candle, the cross alone: {named['count']} ideas {named['by_side']}", A_HEAD,
              a_line("options", named["options"]), a_line("options today", named["options_todays"]), a_line("CE", named["CE"]), a_line("PE", named["PE"]),
              a_line("stock buy", named["stock_buy"]), a_line("stock sell", named["stock_sell"]),
              f"Against random picks, same session and side: {named['random_pick']}", ""]
    for reading in ("within 1", "within 2", "within 3", "last hour"):
        lines += [f"OPTION IDEAS, CROSS {reading.upper()} (ideas = stock + option qualifying; priced = options with a real result)", A_HEAD]
        for tf in TIMEFRAMES:
            b = a["timeframes"][str(tf)][reading]
            for name in DIRECTIONS.values():
                lines.append(a_line(f"{tf}m {name}", b[name]["options"], b[name]["qualify"]))
        lines.append("")
    lines += ["STOCK (cash) IDEAS, CROSS WITHIN 1", A_HEAD]
    for tf in TIMEFRAMES:
        for name in DIRECTIONS.values():
            lines.append(a_line(f"{tf}m {name}", a["timeframes"][str(tf)]["within 1"][name]["stocks"]))
    lines += ["", "OVERLAP: ideas crossing on both of two timeframes, within 1 candle", "  " + ", ".join(f"{k} {v}" for k, v in a["overlap"]["pairs_within_1"].items())]
    for reading, block in a["overlap"]["by_count"].items():
        lines += [f"Options by how many timeframes crossed {reading}", A_HEAD]
        lines += [a_line(k.replace("|", " ")[:13], g) for k, g in block.items()]
    lines += ["", "CANDLES SINCE THE CROSS, all option ideas (the review saw winners with old crosses)", A_HEAD]
    for tf in (15, 60, 5):
        for k, g in a["since_cross"][str(tf)].items():
            lines.append(a_line(f"{tf}m {k}".replace("candles|", "").replace("|", " "), g))
    lines += ["", "PULLBACK: first touch of the fast EMA after the cross, in the last 3 closed candles", A_HEAD]
    for tf in TIMEFRAMES:
        for name in DIRECTIONS.values():
            b = a["pullback"][str(tf)][name]
            lines.append(a_line(f"{tf}m {name}", b["options"], b["qualify"]))
    c = a["cuts"]
    lines += ["", f"WHEN IT WORKS, LAYER A: crosses within {A_CUT_WITHIN} candles, earlier sessions (to before {c['half_split']}) against later; needs "
              f"{c['min_n_per_half']} priced and {c['min_sessions_per_half']} sessions in each half: {c['correction']}"]
    lines += [f"  {r['tf']}m {r['direction']} {r['cut']} = {r['level']}: earlier {_r(r['early'].get('mean'))} (n {r['early'].get('n')}), later {_r(r['late'].get('mean'))} (n {r['late'].get('n')}), {r['verdict']}, q {r['early_q']}"
              for r in c["judged"]]
    return lines


B_HEAD = (f"{'':17}{'n':>8}{'ses':>6}{'netR':>7}{'95% CI (sessions)':>18}{'gross':>7}{'ctrl':>7}{'T2%':>6}{'T1%':>6}{'stop%':>6}{'MFE':>6}{'MAE':>6}"
          f"{'+1bar':>7}{'+3bar':>7}{'+6bar':>7}{'EOD':>7}{'ATR%':>6}")


def b_line(name: str, h: dict, control: dict | None = None) -> str:
    if not h.get("n"):
        return f"{name[:16]:17}{0:>8}"
    return (f"{name[:16]:17}{h['n']:>8}{h['sessions']:>6}{_r(h['mean']):>7}{_ci(h.get('ci95')):>18}{_r(h['gross']):>7}{_r((control or {}).get('mean')):>7}"
            f"{h['t2_pct']:>6.1f}{h['t1_pct']:>6.1f}{h['stop_pct']:>6.1f}{h['mfe']:>6.2f}{h['mae']:>6.2f}{_r(h.get('f1')):>7}{_r(h.get('f3')):>7}{_r(h.get('f6')):>7}{_r(h['feod']):>7}{h['atr_pct']:>6.2f}")


def text_b(b: dict, meta: dict) -> list[str]:
    win = meta["windows"]
    lines = [LABEL_B, f"Development {win['range']}, {win['development']} sessions ({win['selection']} earlier to {SELECTION_END}, {win['later']} later from {OOS_FROM}); "
             f"holdout from {win['holdout_from']} and embargo {win['embargo']} never read; {win['short_sessions_left_out']} short special sessions left out. "
             f"Symbols {len(meta['symbols'])}; left out for too few bars: {meta['no_bars']}", ""]
    for group in GROUPS.values():
        for window in ("earlier", "later"):
            lines += [f"{group}, {window}: the cross, entry next bar, stop 1 ATR, target 2 ATR, flat by the plan exit. netR after the {ec.COST_PCT_OF_SPOT} % of spot yardstick. ctrl = evenly spaced candles walked the same way.", B_HEAD]
            for tf in TIMEFRAMES:
                for name in DIRECTIONS.values():
                    c = b["cells"][f"{group}|{tf}|{name}"][window]
                    lines.append(b_line(f"{tf}m {name}", c["cross"], c["control"]))
            lines.append("")
    lines += ["PULLBACK: first touch of the fast EMA after the cross (within 20 candles), entry next bar, same walk", ]
    for group in GROUPS.values():
        for window in ("earlier", "later"):
            lines += [f"{group}, {window}", B_HEAD]
            for tf in TIMEFRAMES:
                for name in DIRECTIONS.values():
                    c = b["cells"][f"{group}|{tf}|{name}"][window]
                    lines.append(b_line(f"{tf}m {name}", c["pullback"], c["control"]))
            lines.append("")
    lines += ["BY REGIME (NIFTY daily trend at the previous close): target before stop %, netR, n", ]
    for group in GROUPS.values():
        lines.append(f"{group}{'':20}" + "".join(f"{reg + ' earlier':>24}{reg + ' later':>24}" for reg in ec.REGIME_CODES))
        for tf in TIMEFRAMES:
            for name in DIRECTIONS.values():
                cell = b["cells"][f"{group}|{tf}|{name}"]
                parts = []
                for reg in ec.REGIME_CODES:
                    for window in ("earlier", "later"):
                        h = cell[window]["regime"][reg]
                        parts.append(f"{h.get('t2_pct', 0) or 0:>7.1f}%{_r(h.get('mean')):>8}{h.get('n', 0):>8}")
                lines.append(f"{f'{tf}m {name}':25}" + "".join(parts))
    lines += ["", f"CORRECTION: Benjamini-Hochberg q {b['q']} over every earlier-window comparison, then over the later-window results of the survivors. Minimum {b['min_n']} events and {b['min_sessions']} sessions in each window, else CANNOT TELL.",
              f"  {b['correction']}", "", "CONDITIONS THAT HELD IN BOTH WINDOWS"]
    held = sorted(b["held"], key=lambda r: (r["group"], r["direction"], r["tf"], r["kind"], r["cut"]))
    lines += [f"  {r['group']} {r['tf']}m {r['direction']} [{r['kind']}] {r['cut']} {r['level']}: earlier {_r(r['early']['mean'])} vs {_r(r['early']['other_mean'])} (n {r['early']['n']}), later {_r(r['late']['mean'])} vs {_r(r['late']['other_mean'])} (n {r['late']['n']}), q {r['early_q']}/{r['late_q']}: {r['verdict']}" for r in held] or ["  none"]
    lines += ["", "STRONGEST THAT FELL SHORT (better in both windows and above zero after the yardstick, but failed the correction)"]
    lines += [f"  {r['group']} {r['tf']}m {r['direction']} [{r['kind']}] {r['cut']} {r['level']}: earlier {_r(r['early']['mean'])} vs {_r(r['early']['other_mean'])} (n {r['early']['n']}), later {_r(r['late']['mean'])} vs {_r(r['late']['other_mean'])} (n {r['late']['n']}), q {r['early_q']}/{r['late_q']}" for r in b["top_lifts"]] or ["  none"]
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
        b["last_session_read"] = ec.from_day(int(max(ev["day"].max(), control["day"].max()))).isoformat()
    result = {"ticket": TICKET, "prereg_digest": digest(PREREG), "counted": comparison_count(), "holdout_spent": False, "layer_a": a, "layer_b": b}
    out.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    lines = [summary.read_text(encoding="utf-8").rstrip()] if summary and summary.exists() else []
    lines += ["", "=" * 40 + " LAYER A TABLES " + "=" * 40]
    lines += text_a(a) if a else ["Layer A not run"]
    lines += ["", "=" * 40 + " LAYER B TABLES " + "=" * 40]
    lines += text_b(b, meta) if b else ["Layer B not run"]
    lines += ["", f"Registered: {result['counted']}; holdout spent: none; last session read in Layer B: {(b or {}).get('last_session_read')}"]
    txt.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--data", type=Path)
    parser.add_argument("--layer", choices=("a", "b"))
    parser.add_argument("--work", type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--txt", type=Path)
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args(argv)
    if args.register:
        print(f"registered {register_trials()} rows; {comparison_count()}")
        return 0
    lower_priority()
    if args.report:
        write_report(args.work, args.out, args.txt, args.summary)
        print(f"wrote {args.out}")
        return 0
    os.environ["MIA_BACKTEST_DATA_DIR"] = str(args.data / "replay-data" / "data")
    args.work.mkdir(parents=True, exist_ok=True)
    if args.layer == "a":
        run_layer_a(args.data, args.work)
    else:
        run_layer_b(args.work, args.limit)
    print("done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
