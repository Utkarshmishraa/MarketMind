"""T-3146 (owner 6 Nov 2026): tune the five My strategy candidates for a stable region, not a peak. RESEARCH ONLY, EXPLORATORY: no live rule, no Kite;
read-only on an after-close copy; the S2 holdout and embargo are cut before any candle exists (``study.development_bars``); nothing spends a holdout.

Rows: every candle of each cross up to MAX_AGE candles after it, as the engine reads ``cross_within_bars`` (a state: the first candle of the N where
all filters pass is the idea). A setting's result is that first candle per cross. ``--exact`` semantics (the search's: only candle N-1) stay readable, to tie to the search.

Tuning: coordinate steps from the original on one setting at a time, a value is scored by the median of itself and its neighbours (a plateau, never a peak), on the
training years only. Out-of-sample: the four walk-forward splits of the search, each tuned on its earlier years and scored on the next. The luck line: the whole nested
tuning again with outcomes shuffled inside each session. Layer B is the underlying's move in R, net of the measured table read as a move of spot; never a premium.

    python -m backtest.tools.setup_tuning --rows --data <copy> --work <dir> --shard k/n
    python -m backtest.tools.setup_tuning --tune <setup number> --work <dir> [--shuffles 100]
    python -m backtest.tools.setup_tuning --layer-a --data <copy> --work <dir>        (WSL: recorded ideas, real premiums)
    python -m backtest.tools.setup_tuning --day-table N --data <copy> --work <dir>, then --day-luck N --work <dir>   (T-3237: does the day choice beat random sessions?)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

import numpy as np

from shared.contracts import setup_evaluator as af
from backtest import ema_cross_cuts as ec
from backtest.tools import ema_cross_timeframes_study as study
from backtest.tools import owner_method_study as o
from backtest.tools import setup_search as ss
from shared.contracts.kite_names import INDEX_SPOT_NAMES

MAX_AGE = 4                         # candles after the cross: within 1, 2, 3, 5
WITHIN = (1, 2, 3, 5)
STOPS, TARGETS = (0.75, 1.0, 1.25, 1.5), (1.5, 2.0, 2.5, 3.0, None)
TRAILS, HORIZONS = (0.75, 1.0), (2, 4, 6)    # ATR behind the peak once +1 ATR is reached; candles of the signal timeframe held at most
COLUMNS = tuple({"stop": s, "target": t, "trail": None, "horizon": None} for s in STOPS for t in TARGETS) \
    + tuple({"stop": 1.0, "target": None, "trail": t, "horizon": None} for t in TRAILS) \
    + tuple({"stop": 1.0, "target": 2.0, "trail": None, "horizon": h} for h in HORIZONS)
CENTRE = next(i for i, c in enumerate(COLUMNS) if c["stop"] == 1.0 and c["target"] == 2.0 and c["trail"] is None and c["horizon"] is None)
MIN_TRAIN_TRADES = 60
FLOOR_SHARE = 0.5                   # a tuned setting keeps at least this share of the original's trades on the same years
LABEL = ("EXPLORATORY tuning. Layer B: underlying move in R net of the measured spread table read as a move of spot (MODELLED), no option premium, stocks = today's F&O list "
         "(survivorship), development sessions only, no holdout spent. Every period and threshold is a PARAMETER UNDER TEST.")

# Each setup: who, direction, line, timeframe, within, and the filter settings tuned, by option label.
SETUPS: dict[int, dict] = {
    1: {"name": "Stock breakout", "who": "STOCK", "side": 1, "kind": "EMA", "fast": 9, "slow": 20, "tf": 45, "within": 2, "keep": {"adx": 20.0, "rvol": 1.2},
        "filters": {"adx": ">=25", "volume": ">=1.5x", "days to expiry": "2-3"}},
    2: {"name": "Stock breakdown", "who": "STOCK", "side": -1, "kind": "EMA", "fast": 9, "slow": 21, "tf": 30, "within": 5, "keep": {"adx": 20.0},
        "filters": {"adx": ">=25", "adx rising": "rising", "gap": "with >=0.5", "days to expiry": "0-1"}},
    3: {"name": "Other indexes breakdown", "who": "OTHER INDEX", "side": -1, "kind": "DEMA", "fast": 5, "slow": 13, "tf": 45, "within": 2, "keep": {},
        "filters": {"supertrend": "10,3", "strength": ">0"}},
    4: {"name": "BANKNIFTY breakdown", "who": "BANKNIFTY", "side": -1, "kind": "DEMA", "fast": 10, "slow": 20, "tf": 15, "within": 2, "keep": {},
        "filters": {"supertrend": "both", "NIFTY day": "with >=0.15"}},
    5: {"name": "Index breakout", "who": "ALL INDEX", "side": 1, "kind": "EMA", "fast": 9, "slow": 20, "tf": 45, "within": 1, "keep": {},
        "filters": {"supertrend": "both"}},
}
# Two readings the measured costs asked for, each its own tuning with its tries counted: setup 5 on the two indexes with a liquid measured spread, and setup 3 at the median
# spread instead of the mean (the chain quotes of those indexes have a long tail; a median fill is a hope, not a measurement of fills).
SETUPS[6] = {**SETUPS[5], "name": "Index breakout, the two main indexes only", "rows_from": 5, "classes": ss.ROOTS}
SETUPS[7] = {**SETUPS[3], "name": "Other indexes breakdown with a chain quote, at the MEDIAN spread", "rows_from": 3, "classes": ss.WHO_CLASSES["OTHER INDEX"][:2], "cost": "median"}
TIMEFRAME_STEPS = {15: (10, 15, 30), 30: (15, 30, 45), 45: (30, 45, 60)}


def signal_defs(setup: dict) -> list[dict]:
    """The lines and timeframes of one setup: periods around the original in a grid, the other average at the original periods, the timeframes either side."""
    fast, slow, tf = setup["fast"], setup["slow"], setup["tf"]
    grid = [{"kind": setup["kind"], "fast": f, "slow": s, "tf": tf} for f in range(max(fast - 2, 3), fast + 3) for s in (slow - 4, slow - 2, slow, slow + 2, slow + 4) if f < s]
    if {"kind": setup["kind"], "fast": fast, "slow": 21, "tf": tf} not in grid and slow == 20:
        grid.append({"kind": setup["kind"], "fast": fast, "slow": 21, "tf": tf})
    other = {"kind": "DEMA" if setup["kind"] == "EMA" else "EMA", "fast": fast, "slow": slow, "tf": tf}
    steps = [{"kind": setup["kind"], "fast": fast, "slow": slow, "tf": t} for t in TIMEFRAME_STEPS[tf] if t != tf]
    return grid + [other] + steps


def def_neighbours(defs: list[dict], setup: dict) -> list[list[int]]:
    """Each line's neighbours, itself included: one step in fast and slow; the timeframes next to each other through the original."""
    fasts = sorted({d["fast"] for d in defs})
    centre = next(i for i, d in enumerate(defs) if d["kind"] == setup["kind"] and d["fast"] == setup["fast"] and d["slow"] == setup["slow"] and d["tf"] == setup["tf"])
    out = []
    for i, d in enumerate(defs):
        if d["tf"] != setup["tf"]:
            out.append([i, centre])
        elif d["kind"] != setup["kind"]:
            out.append([i])
        else:
            slows = sorted({x["slow"] for x in defs if x["kind"] == d["kind"] and x["tf"] == d["tf"]})
            near = [j for j, x in enumerate(defs) if x["kind"] == d["kind"] and x["tf"] == d["tf"] and abs(fasts.index(x["fast"]) - fasts.index(d["fast"])) <= 1
                    and abs(slows.index(x["slow"]) - slows.index(d["slow"])) <= 1]
            out.append(near + ([j for j, x in enumerate(defs) if x["tf"] != setup["tf"]] if i == centre else []))
    return out


def walk_grid(base: ec.Base, close_at: np.ndarray, day: np.ndarray, atr: np.ndarray, dirs: np.ndarray, tf: int, exit_minute: int) -> dict[str, np.ndarray]:
    """Every exit in COLUMNS for each signal, in ATR. Same rules as ``ema_cross_cuts.walk``: entry at the open of the first bar after the candle, a bar touching both counts as the
    stop, else out at the last bar by the plan exit. A trail moves the stop on the peak of the bars before this one, so a bar never trails on its own high."""
    m = len(close_at)
    out = np.full((m, len(COLUMNS)), np.nan, dtype=np.float32)
    hold = np.zeros(m, dtype=np.int16)
    atr_pct = np.full(m, np.nan, dtype=np.float32)
    entries = np.searchsorted(base.ts, close_at, "left")
    good = (entries < len(base.ts)) & np.isfinite(atr) & (atr > 0)
    good[good] = base.day[entries[good]] == day[good]
    day_end = (day * 1440 - ec.IST_OFFSET_MINUTES + exit_minute) - ec.BASE_MINUTES
    lasts = np.searchsorted(base.ts, day_end, "right") - 1
    good &= lasts >= entries
    stops, targets = np.array(STOPS), np.array([t if t is not None else np.inf for t in TARGETS])
    per_tf = max(tf // ec.BASE_MINUTES, 1)
    plain = len(STOPS) * len(TARGETS)
    for k in np.nonzero(good)[0]:
        s, t, d, a = int(entries[k]), int(lasts[k]) + 1, int(dirs[k]), float(atr[k])
        en = float(base.o[s])
        fav = np.maximum.accumulate(((base.h[s:t] - en) if d > 0 else (en - base.l[s:t])) / a)
        adv = np.maximum.accumulate(((en - base.l[s:t]) if d > 0 else (base.h[s:t] - en)) / a)
        close = d * (base.c[s:t] - en) / a
        size = t - s
        i_stop, i_tgt = np.searchsorted(adv, stops, "left"), np.searchsorted(fav, targets, "left")
        grid = np.where((i_stop[:, None] < size) & (i_stop[:, None] <= i_tgt[None, :]), -stops[:, None], np.where(i_tgt[None, :] < size, targets[None, :], close[-1]))
        out[k, :plain] = grid.ravel()
        centre_stop, centre_tgt = i_stop[STOPS.index(1.0)], i_tgt[TARGETS.index(2.0)]
        hold[k] = min(int(centre_stop), int(centre_tgt), size - 1) + 1
        bar_worst = ((base.l[s:t] - en) if d > 0 else (en - base.h[s:t])) / a
        peak_before = np.concatenate(([0.0], fav[:-1]))
        for j, trail in enumerate(TRAILS):
            line = np.where(peak_before >= 1.0, peak_before - trail, -1.0)
            hit = bar_worst <= line
            out[k, plain + j] = float(line[hit.argmax()]) if hit.any() else float(close[-1])
        for j, h in enumerate(HORIZONS):
            last = min(h * per_tf, size) - 1
            first = min(int(centre_stop), int(centre_tgt))
            if first <= last:
                out[k, plain + len(TRAILS) + j] = -1.0 if centre_stop <= centre_tgt else 2.0
            else:
                out[k, plain + len(TRAILS) + j] = float(close[last])
        atr_pct[k] = a / en * 100
    return {"y": out, "hold": hold, "atr_pct": atr_pct, "valid": good}


def setup_rows(number: int, setup: dict, frames: dict, base: ec.Base, facts: ec.Days, nifty: ec.Reference, table: study.DayTable, root: str, exit_minute: int) -> dict | None:
    """All candles up to MAX_AGE after each cross of each line of one setup, for one symbol. Rows sorted by line, cross, age."""
    side, parts = setup["side"], []
    for d_id, line in enumerate(signal_defs(setup)):
        tf = line["tf"]
        view = ss.line_view(frames[tf], line["kind"], line["fast"], line["slow"])
        up, down = ec.crosses(view)
        every = np.sort(np.concatenate((up, down)))
        starts = up if side > 0 else down
        if not len(starts):
            continue
        pos = np.searchsorted(every, starts, "right")
        following = np.where(pos < len(every), every[np.minimum(pos, len(every) - 1)], len(view.c))
        ages = np.arange(MAX_AGE + 1)
        at = starts[:, None] + ages
        ok = (at < following[:, None]) & (at < len(view.c))
        cross = np.repeat(starts, MAX_AGE + 1).reshape(-1, MAX_AGE + 1)[ok]
        age = np.tile(ages, (len(starts), 1))[ok]
        idx = at[ok]
        in_plan = ec.clock(view.close_at[idx]) - facts.open_minute[np.searchsorted(facts.days, view.day[idx])] <= 315
        idx, cross, age = idx[in_plan], cross[in_plan], age[in_plan]
        if not len(idx):
            continue
        dirs = np.full(len(idx), side, dtype=np.int64)
        known = ec.features(frames, tf, idx, dirs, facts, nifty, {}, every, view=view)
        known.update(table.columns(view.day[idx], root))
        keep = np.ones(len(idx), dtype=bool)
        if "adx" in setup["keep"]:
            keep &= known["adx"] >= setup["keep"]["adx"]
        if "rvol" in setup["keep"]:
            keep &= known["rvol"] >= setup["keep"]["rvol"]
        idx, cross, age, dirs = idx[keep], cross[keep], age[keep], dirs[keep]
        if not len(idx):
            continue
        known = {k: v[keep] for k, v in known.items()}
        done = walk_grid(base, view.close_at[idx], view.day[idx], view.atr[idx], dirs, tf, exit_minute)
        good = done["valid"]
        if not good.any():
            continue
        st =(known["st7"][good] > 0).astype(np.int8) + 2 * (known["st10"][good] > 0).astype(np.int8)
        parts.append({"line": np.full(good.sum(), d_id, dtype=np.int16), "cross": cross[good].astype(np.int32), "age": age[good].astype(np.int8), "day": view.day[idx[good]].astype(np.int32),
                      "mins": known["mins"][good].astype(np.int16), "weekday": known["weekday"][good].astype(np.int8), "dte": known["dte"][good].astype(np.int16),
                      "vix": known["vix"][good].astype(np.float32), "regime": known["regime"][good].astype(np.int8), "adx": known["adx"][good].astype(np.float32),
                      "slope": known["adx_slope"][good].astype(np.float32), "rvol": known["rvol"][good].astype(np.float32), "st": st, "gap": known["gap"][good].astype(np.float32),
                      "rs": known["rs"][good].astype(np.float32), "nifty": known["nifty"][good].astype(np.float32), "atr_pct": done["atr_pct"][good], "hold": done["hold"][good],
                      "y": done["y"][good].astype(np.float16)})
    if not parts:
        return None
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}


def run_rows(work: Path, shard: str | None) -> None:
    from backtest.core import data_root, engine, file_name, load_config
    from backtest.core.data import Cache
    config = load_config()
    root = data_root(config)
    cache = Cache(root, config)
    ctx = engine.Context(config, cache)
    table = study.DayTable(ctx, engine.regime_labeller(ctx), cache.daily(config["fetch"]["vix_symbol"]))
    nifty_all = cache.bars("5minute", INDEX_SPOT_NAMES["NIFTY"])
    windows = study.study_windows(nifty_all)
    development, holdout_from = windows["development"], windows["holdout_from"]
    nifty_dev = study.development_bars(nifty_all, development, holdout_from)
    nifty = ec.Reference(nifty_dev)
    exit_minute = sum(int(p) * m for p, m in zip(study.plan_window("")[2].split(":"), (60, 1)))
    if not shard or shard.startswith("0/"):
        firsts: dict[int, tuple[float, float]] = {}
        for b in nifty_dev:
            y = b.session.year
            firsts[y] = (firsts[y][0] if y in firsts else b.open, b.close)
        (work / "nifty_years.json").write_text(json.dumps({str(y): round((c / o - 1) * 100, 1) for y, (o, c) in firsts.items()}), encoding="utf-8")
        (work / "windows.json").write_text(json.dumps({"range": windows["range"], "holdout_from": holdout_from, "exit": study.plan_window("")[2]}), encoding="utf-8")
    names = study.universe(cache, root)
    for number in SETUPS:
        (work / "rows" / str(number)).mkdir(parents=True, exist_ok=True)
    for k, (symbol, opt_root, group) in enumerate(study.shard_of(names, shard)):
        who = ss.who_of(symbol, group)
        wanted = [n for n, s in SETUPS.items() if "rows_from" not in s and (s["who"] == ss.WHO[who] or (s["who"] == "ALL INDEX" and group == 0))]
        wanted = [n for n in wanted if not (work / "rows" / str(n) / f"{file_name(symbol)}.npz").exists()]
        if not wanted:
            continue
        ss.wait_for_memory()
        bars = study.development_bars(cache.bars("5minute", symbol), development, holdout_from)
        if len(bars) < 2000:
            continue
        base, facts = ec.build_base(bars), ec.build_days(bars)
        needed = {d["tf"] for n in wanted for d in signal_defs(SETUPS[n])} | {15, 60}
        frames = {tf: ec.build_frame(bars, tf) for tf in needed}
        for n in wanted:
            rows = setup_rows(n, SETUPS[n], frames, base, facts, nifty, table, opt_root if group == 0 else study.REPRESENTATIVE_STOCK, exit_minute)
            path = work / "rows" / str(n) / f"{file_name(symbol)}.npz"
            temp = path.with_suffix(".tmp.npz")
            np.savez(temp, **(rows or {"line": np.zeros(0, dtype=np.int16)}), cls=np.array(opt_root if group == 0 else "STOCK"), symbol=np.array(symbol))
            temp.replace(path)
        print(k, symbol, flush=True)


# ---------------------------------------------------------------------------------------------------------- settings on rows

def _at_least(col: str, x: float):
    return lambda d: d[col] >= x


FILTER_OPTIONS: dict[str, list[tuple[str, object]]] = {
    "adx": [(f">={v:g}", _at_least("adx", v)) for v in (20.0, 22.5, 25.0, 27.5, 30.0)],
    "adx rising": [("any", None), ("rising", lambda d: d["slope"] > 0)],
    "volume": [(f">={v:g}x", _at_least("rvol", v)) for v in (1.2, 1.3, 1.5, 1.75, 2.0)],
    "days to expiry": [("off", None), ("0-1", lambda d: (d["dte"] >= 0) & (d["dte"] < 2)), ("2-3", lambda d: (d["dte"] >= 2) & (d["dte"] < 4)), ("4-7", lambda d: (d["dte"] >= 4) & (d["dte"] < 8)), ("8+", lambda d: d["dte"] >= 8)],
    "gap": [("off", None)] + [(f"with >={v:g}", _at_least("gap", v)) for v in (0.25, 0.5, 0.75, 1.0)],
    "strength": [("off", None), (">0", lambda d: d["rs"] > 0)] + [(f">={v:g}", _at_least("rs", v)) for v in (0.1, 0.25, 0.5)],
    "NIFTY day": [("off", None), ("with >=0", lambda d: d["nifty"] > 0)] + [(f"with >={v:g}", _at_least("nifty", v)) for v in (0.15, 0.3, 0.5)],
    "supertrend": [("off", None), ("10,3", lambda d: (d["st"] & 2) > 0), ("both", lambda d: d["st"] == 3), ("7,3", lambda d: (d["st"] & 1) > 0)],
    "from min": [(f"{v}", _at_least("mins", v)) for v in (0, 30, 60, 90, 120)],
    "to min": [(f"{v}", (lambda v: lambda d: d["mins"] <= v)(v)) for v in (180, 225, 270, 315)],
}
ALWAYS_TUNED = ("from min", "to min")


def exit_neighbours() -> list[list[int]]:
    out = []
    for i, c in enumerate(COLUMNS):
        if c["trail"] is None and c["horizon"] is None:
            si, ti = STOPS.index(c["stop"]), TARGETS.index(c["target"])
            near = [j for j, x in enumerate(COLUMNS) if x["trail"] is None and x["horizon"] is None and abs(STOPS.index(x["stop"]) - si) <= 1 and abs(TARGETS.index(x["target"]) - ti) <= 1]
        else:
            near = [j for j, x in enumerate(COLUMNS) if (x["trail"] is not None and c["trail"] is not None) or (x["horizon"] is not None and c["horizon"] is not None)]
        out.append(near)
    return out


class Line:
    """The rows of one line of one setup. Rows are in cross order; ``first_of_cross`` gives the idea of each cross."""

    def __init__(self, rows: dict, cost: np.ndarray, stress: np.ndarray) -> None:
        self.rows, self.cost, self.stress = rows, cost, stress
        self.year = np.array([ec.from_day(int(d)).year for d in np.unique(rows["day"])])[np.unique(rows["day"], return_inverse=True)[1]].astype(np.int16) - ss.YEARS[0]
        self.perm: np.ndarray | None = None
        self._net: dict[int, np.ndarray] = {}
        self._moved: tuple[np.ndarray, np.ndarray] | None = None
        self._net_moved: dict[int, np.ndarray] = {}

    def move_days(self, y: np.ndarray | None, atr_pct: np.ndarray | None) -> None:
        """T-3237: each row's outcomes read from another session's candle at the same clock (``y`` rows x COLUMNS, NaN where that session has no such candle),
        the measured cost of this row's clock re-read on that candle's ATR. None puts them back."""
        self._moved = None if y is None else (y, atr_pct)
        self._net_moved = {}

    def net(self, col: int) -> np.ndarray:
        if self._moved is not None:
            got = self._net_moved.get(col)
            if got is None:
                y, atr_pct = self._moved
                with np.errstate(invalid="ignore", divide="ignore"):
                    got = self._net_moved[col] = ((y[:, col].astype(np.float32) - self.cost * self.rows["atr_pct"] / atr_pct) / COLUMNS[col]["stop"]).astype(np.float32)
            return got
        got = self._net.get(col)
        if got is None:
            stop = COLUMNS[col]["stop"]
            got = self._net[col] = ((self.rows["y"][:, col].astype(np.float32) - self.cost) / stop).astype(np.float32)
        return got if self.perm is None else got[self.perm]

    def shuffle(self, rng: np.random.Generator | None) -> None:
        """Outcomes re-dealt inside each session (and this line and direction). None puts them back."""
        if rng is None:
            self.perm = None
            return
        day = self.rows["day"]
        base = np.argsort(day, kind="stable")
        new = np.lexsort((rng.random(len(day)), day))
        perm = np.empty(len(day), dtype=np.int64)
        perm[base] = new
        self.perm = perm


def first_of_cross(cross: np.ndarray, mask: np.ndarray, line_ids: np.ndarray | None = None) -> np.ndarray:
    """Row numbers of the first passing candle of each cross (rows sorted by cross, then age); ``line_ids`` keeps symbols apart."""
    idx = np.flatnonzero(mask)
    if not len(idx):
        return idx
    ids = cross[idx] if line_ids is None else cross[idx].astype(np.int64) * 4096 + line_ids[idx]
    return idx[np.concatenate(([True], ids[1:] != ids[:-1]))]


def mask_of(rows: dict, cfg: dict, tuned: list[str], exact: bool = False) -> np.ndarray:
    within = cfg["within"]
    mask = rows["age"] == abs(within) - 1 if exact or within < 0 else rows["age"] < within      # a negative within: only that candle after the cross
    for name in tuned:
        fn = dict(FILTER_OPTIONS[name])[cfg[name]]
        if fn is not None:
            mask = mask & fn(rows)
    return mask


class Scorer:
    """Per-year (sum of net R, trades) of a setting, remembered per deal of the outcomes, so a split reuses what another split asked."""

    def __init__(self, lines: dict[int, Line], tuned: list[str]) -> None:
        self.lines, self.tuned = lines, tuned
        self.memo: dict[tuple, tuple[np.ndarray, np.ndarray]] = {}
        self.tried: set[tuple] = set()

    def key(self, cfg: dict) -> tuple:
        return (cfg["line"], cfg["within"], cfg["exit"], *(cfg[n] for n in self.tuned))

    def years(self, cfg: dict) -> tuple[np.ndarray, np.ndarray]:
        key = self.key(cfg)
        hit = self.memo.get(key)
        if hit is not None:
            return hit
        self.tried.add(key)
        line = self.lines.get(cfg["line"])
        size = len(ss.YEARS)
        if line is None:
            out = (np.zeros(size), np.zeros(size))
        else:
            idx = first_of_cross(line.rows["sid_cross"], mask_of(line.rows, cfg, self.tuned))
            net = line.net(cfg["exit"])[idx]
            known = np.isfinite(net)          # a moved session with no candle at that clock (T-3237) is no trade
            year = line.year[idx][known]
            out = (np.bincount(year, net[known], minlength=size), np.bincount(year, minlength=size).astype(float))
        self.memo[key] = out
        return out

    def forget(self) -> None:
        self.memo = {}


def choose(scorer: Scorer, start: dict, dims: dict[str, tuple[list, list[list[int]]]], train: np.ndarray, floor: float, passes: int = 2) -> dict:
    """Coordinate steps on the training years. A value's score is the lower median over itself and its neighbours with enough trades; it must hold ``floor`` trades itself."""
    cfg = dict(start)

    def own(c: dict) -> tuple[float, float]:
        s, n = scorer.years(c)
        return float(s[train].sum()), float(n[train].sum())

    for _ in range(passes):
        moved = False
        for name, (options, near) in dims.items():
            best, best_score = cfg[name], -np.inf
            current = options.index(cfg[name])
            for i, value in enumerate(options):
                sums, counts = own({**cfg, name: value})
                if counts < floor:
                    continue
                around = []
                for j in near[i]:
                    s, n = own({**cfg, name: options[j]})
                    if n >= MIN_TRAIN_TRADES / 2:
                        around.append(s / n)
                score = sorted(around)[(len(around) - 1) // 2] if around else sums / counts     # the lower median: an edge value has one neighbour
                if i == current:
                    score += 0.01      # a move has to earn its place
                if score > best_score:
                    best, best_score = value, score
            if best != cfg[name]:
                cfg[name] = best
                moved = True
        if not moved:
            break
    return cfg


def nested(scorer: Scorer, start: dict, dims: dict, splits_train: list[np.ndarray], splits_test: list[np.ndarray]) -> dict:
    """The tuned result out of sample: tune on each split's earlier years, score on its later ones, pooled."""
    total, trades, picks = 0.0, 0.0, []
    for train, test in zip(splits_train, splits_test):
        s0, n0 = scorer.years(start)
        floor = max(MIN_TRAIN_TRADES, FLOOR_SHARE * float(n0[train].sum()))
        pick = choose(scorer, start, dims, train, floor)
        s, n = scorer.years(pick)
        total += float(s[test].sum())
        trades += float(n[test].sum())
        picks.append(pick)
    return {"net_r": round(total / trades, 3) if trades else None, "trades": int(trades), "picks": picks}


def fixed_test(scorer: Scorer, cfg: dict, splits_test: list[np.ndarray]) -> dict:
    s, n = scorer.years(cfg)
    each = [(float(s[t].sum()), float(n[t].sum())) for t in splits_test]
    total, trades = sum(e[0] for e in each), sum(e[1] for e in each)
    return {"net_r": round(total / trades, 3) if trades else None, "trades": int(trades), "per_split": [round(a / b, 3) if b else None for a, b in each], "per_split_trades": [int(b) for _, b in each]}


def max_losing_run(y: np.ndarray) -> int:
    best = run = 0
    for lost in y <= 0:
        run = run + 1 if lost else 0
        best = max(best, run)
    return best


def theta_cost_r(rows: dict, idx: np.ndarray, is_stock: bool) -> np.ndarray:
    """MODELLED, a rough figure and no more: the time decay of an at-the-money option over the hold, as a move of spot at delta 0.5, in ATR. Premium about 0.4 x vol x spot x sqrt(T), vol = VIX
    (x 1.5 for a stock), T in calendar years; a session counts as one calendar day. Holds to the plan exit at most."""
    vol = np.nan_to_num(rows["vix"][idx].astype(float), nan=15.0) / 100 * (1.5 if is_stock else 1.0)
    left_today = np.clip((375 - rows["mins"][idx].astype(float)) / 375, 0.01, 1.0)
    t0 = (np.maximum(rows["dte"][idx].astype(float), 0) + left_today) / 365
    held = rows["hold"][idx].astype(float) * ec.BASE_MINUTES / 375 / 365
    t1 = np.maximum(t0 - held, 1e-5)
    decay_pct = 0.4 * vol * (np.sqrt(t0) - np.sqrt(t1)) * 100
    return decay_pct * 2 / rows["atr_pct"][idx].astype(float)


def summary(line: Line, cfg: dict, tuned: list[str], nifty_years: dict, is_stock: bool, exact: bool = False) -> dict:
    """Everything shown of one setting, on all development years."""
    rows = line.rows
    idx = first_of_cross(rows["sid_cross"], mask_of(rows, cfg, tuned, exact))
    y = line.net(cfg["exit"])[idx].astype(float)
    if not len(y):
        return {"n": 0}
    day = rows["day"][idx]
    order = np.argsort(day, kind="stable")
    head = ec.win_line(y, day, draws=500)
    years = line.year[idx] + ss.YEARS[0]
    per_year = {str(a): round(float(y[years == a].mean()), 3) for a in ss.YEARS if (years == a).sum() >= 5}
    per_year_n = {str(a): int((years == a).sum()) for a in ss.YEARS if (years == a).any()}
    up = [a for a in per_year if nifty_years.get(a, 0) > 0]
    down = [a for a in per_year if nifty_years.get(a, 0) <= 0]
    regime = {name: {"net_r": round(float(y[rows["regime"][idx] == code].mean()), 3), "n": int((rows["regime"][idx] == code).sum())}
              for name, code in ec.REGIME_CODES.items() if (rows["regime"][idx] == code).sum() >= 10}
    span = (ec.from_day(int(day.max())) - ec.from_day(int(day.min()))).days / 365.25
    stop = COLUMNS[cfg["exit"]]["stop"]
    stress = float((y - line.stress[idx] / stop).mean())
    theta = theta_cost_r(rows, idx, is_stock) / stop
    return {**head, "trades_per_year": round(len(y) / max(span, 0.5), 1), "worst_year": min(per_year.values()) if per_year else None, "per_year": per_year, "per_year_trades": per_year_n,
            "positive_years": sum(v > 0 for v in per_year.values()), "years_read": len(per_year), "up_years_net": round(float(np.mean([per_year[a] for a in up])), 3) if up else None,
            "down_years": {a: per_year[a] for a in down}, "regime": regime, "max_losing_run": max_losing_run(y[order]), "stress_net_r": round(stress, 3),
            "modelled_theta_r": round(float(theta.mean()), 3), "net_after_modelled_theta": round(float((y - theta).mean()), 3), "mean_hold_minutes": round(float(rows["hold"][idx].mean()) * ec.BASE_MINUTES)}


def load_lines(work: Path, number: int, defs: list[dict], who_classes: tuple[str, ...] | None = None, stat: str = "mean") -> tuple[dict[int, Line], dict]:
    """All symbols' rows per line, with the measured cost per row in ATR and the symbol a row came from."""
    import option_charges
    measured = option_charges.load_friction()
    parts: dict[int, list[dict]] = {}
    names = []
    for s_id, path in enumerate(sorted((work / "rows" / str(SETUPS[number].get("rows_from", number))).glob("*.npz"))):
        with np.load(path) as held:
            cls = str(held["cls"])
            if who_classes is not None and option_charges.option_class(cls) not in who_classes:
                continue
            if not len(held["line"]):
                continue
            names.append(str(held["symbol"]))
            rows = {k: held[k] for k in held.files if k not in ("cls", "symbol")}
        cost_pct, stress_pct = cost_per_row(rows, option_charges.option_class(cls), measured, stat)
        rows["cost"], rows["stress"] = cost_pct / rows["atr_pct"], stress_pct / rows["atr_pct"]
        rows["sid_cross"] = rows["cross"].astype(np.int64) * 1024 + s_id
        for line in np.unique(rows["line"]):
            keep = rows["line"] == line
            parts.setdefault(int(line), []).append({k: v[keep] for k, v in rows.items() if k != "line"})
    lines = {}
    for line, chunks in parts.items():
        rows = {k: np.concatenate([c[k] for c in chunks]) for k in chunks[0]}
        lines[line] = Line(rows, rows.pop("cost"), rows.pop("stress"))
    return lines, {"symbols": names}


_COST_MEMO: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]] = {}


def cost_per_row(rows: dict, cls: str, measured: dict, stat: str = "mean") -> tuple[np.ndarray, np.ndarray]:
    """Cost of the round trip and its stress on top, % of spot, per row: the measured table of this class at this time of day (setup_search's reading). ``stat`` median: the middle
    half-spread in place of the mean, the same execution excess on top; a what-if, labelled."""
    if (cls, stat) not in _COST_MEMO:
        labels = list(ss.TIME_MIDDLES)
        sides = [ss.class_side_pct(cls, label, measured, stat) for label in labels]
        _COST_MEMO[(cls, stat)] = (np.array([s[0] for s in sides]) * ss.SPOT_PCT_PER_PREMIUM_PCT, np.array([max(s[1] - s[0], 0.0) for s in sides]) * ss.SPOT_PCT_PER_PREMIUM_PCT)
    code = np.minimum(np.digitize(rows["mins"].astype(float), (45.0, 135.0, 255.0)), 3)
    return _COST_MEMO[(cls, stat)][0][code].astype(np.float32), _COST_MEMO[(cls, stat)][1][code].astype(np.float32)


def run_cost_check(work: Path) -> None:
    """Each index setup by symbol, original and tuned, at the mean and the median of the measured spread and at the old assumed cost: how much of the answer is the cost."""
    out: dict = {}
    for number in (3, 4, 5):
        setup = SETUPS[number]
        defs = signal_defs(setup)
        tuned, _, start = dims_of(setup, defs)
        got = json.loads((work / f"tuned_{number}.json").read_text(encoding="utf-8"))
        final = got["variants"]["as named"]["tuned_cfg"]
        one: dict = {}
        for stat in ("mean", "median"):
            lines, meta = load_lines(work, number, defs, None, stat)
            for label, cfg in (("original", start), ("tuned", final)):
                line = lines[cfg["line"]]
                idx = first_of_cross(line.rows["sid_cross"], mask_of(line.rows, cfg, tuned))
                y = line.net(cfg["exit"])[idx].astype(float)
                sid = line.rows["sid_cross"][idx] % 1024
                names = sorted(p.stem for p in (work / "rows" / str(number)).glob("*.npz"))
                for s in np.unique(sid):
                    one.setdefault(names[int(s)], {}).setdefault(label, {})[stat] = {"n": int((sid == s).sum()), "net_r": round(float(y[sid == s].mean()), 3), "win_pct": round(float((y[sid == s] > 0).mean() * 100), 1)}
        out[str(number)] = one
    (work / "cost_check.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out)[:3000], flush=True)


def dims_of(setup: dict, defs: list[dict]) -> tuple[list[str], dict, dict]:
    """(tuned filters, the settings tuned with their neighbours, the original setting)."""
    tuned = [*setup["filters"], *[n for n in ALWAYS_TUNED if n not in setup["filters"]]]
    near_linear = lambda n: [[j for j in (i - 1, i, i + 1) if 0 <= j < n] for i in range(n)]
    entries = [*WITHIN, *(-w for w in WITHIN[1:])]    # first passing candle within N (the engine); only candle N after the cross (the search's reading)
    plain = len(WITHIN)
    entry_near = [[j for j in (i - 1, i, i + 1) if 0 <= j < plain] for i in range(plain)] + [[plain + j for j in (i - 1, i, i + 1) if 0 <= j < plain - 1] for i in range(plain - 1)]
    dims: dict = {"line": (list(range(len(defs))), def_neighbours(defs, setup)), "within": (entries, entry_near), "exit": (list(range(len(COLUMNS))), exit_neighbours())}
    for name in tuned:
        labels = [o[0] for o in FILTER_OPTIONS[name]]
        dims[name] = (labels, near_linear(len(labels)))
    start = {"line": next(i for i, d in enumerate(defs) if d["kind"] == setup["kind"] and d["fast"] == setup["fast"] and d["slow"] == setup["slow"] and d["tf"] == setup["tf"]),
             "within": setup["within"], "exit": CENTRE, "from min": "0", "to min": "315", **setup["filters"]}
    return tuned, dims, start


def expiry_check(lines: dict[int, Line], centre: int, setup: dict, cfg: dict, tuned: list[str], band: tuple[int, int]) -> dict:
    """Is the expiry window a real effect? The tuned setting without it, in the window against the same weekdays in weeks with 8+ days to expiry, session-clustered, per year; the same
    on nearby lines; and a profile over days to expiry, to see whether the window stands alone."""
    rows_cfg = {**cfg, "days to expiry": "off"}
    out: dict = {"window": band, "lines": []}
    for line_id in sorted(lines, key=lambda k: (k != centre, k)):
        line = lines[line_id]
        rows = line.rows
        idx = first_of_cross(rows["sid_cross"], mask_of(rows, rows_cfg, tuned))
        y = line.net(cfg["exit"])[idx].astype(float)
        dte, day, wk = rows["dte"][idx], rows["day"][idx], rows["weekday"][idx]
        inside = (dte >= band[0]) & (dte <= band[1])
        same = np.isin(wk, np.unique(wk[inside])) & (dte >= 8) if inside.any() else np.zeros(len(y), dtype=bool)
        cell = ec.Cell(y, day)
        lift = cell.lift(inside, same)
        out["lines"].append({"line": line_id, "n_in": int(inside.sum()), "n_ctrl": int(same.sum()), "in": round(float(y[inside].mean()), 3) if inside.any() else None,
                             "ctrl": round(float(y[same].mean()), 3) if same.any() else None, "diff": round(lift["diff"], 3) if lift.get("diff") is not None else None, "p": round(lift["p"], 4) if lift.get("p") is not None else None})
        if line_id == centre:
            year = line.year[idx] + ss.YEARS[0]
            out["per_year"] = {str(a): {"in": round(float(y[inside & (year == a)].mean()), 3) if (inside & (year == a)).sum() >= 3 else None, "n_in": int((inside & (year == a)).sum()),
                                        "ctrl": round(float(y[same & (year == a)].mean()), 3) if (same & (year == a)).sum() >= 3 else None, "n_ctrl": int((same & (year == a)).sum())} for a in ss.YEARS}
            profile = {}
            edges = (0, 1, 2, 3, 4, 6, 8, 11, 15, 21, 41)
            for lo, stop_at in zip(edges, edges[1:]):
                hi = stop_at - 1
                m = (dte >= lo) & (dte <= hi)
                if m.sum() >= 5:
                    profile[f"{lo}-{hi}" if lo != hi else str(lo)] = {"n": int(m.sum()), "sessions": int(len(np.unique(day[m]))), "net_r": round(float(y[m].mean()), 3)}
            out["profile"] = profile
            out["weekday_of_window"] = {str(int(w)): int((wk[inside] == w).sum()) for w in np.unique(wk[inside])}
    diffs = [x["diff"] for x in out["lines"] if x["diff"] is not None and x["n_in"] >= 30]
    out["lines_positive"] = f"{sum(d > 0 for d in diffs)} of {len(diffs)}"
    out["lines_significant"] = sum(1 for x in out["lines"] if x["diff"] is not None and x["n_in"] >= 30 and x["diff"] > 0 and (x["p"] or 1) < 0.05)
    return out


def describe_cfg(cfg: dict, defs: list[dict], tuned: list[str]) -> dict:
    d = defs[cfg["line"]]
    c = COLUMNS[cfg["exit"]]
    return {"average": d["kind"], "fast": d["fast"], "slow": d["slow"], "tf": d["tf"], "within": cfg["within"], "stop_atr": c["stop"], "target_atr": c["target"], "trail_atr": c["trail"],
            "exit_after_candles": c["horizon"], "filters": {n: cfg[n] for n in tuned}}


def run_tune(work: Path, number: int, shuffles: int) -> None:
    setup = SETUPS[number]
    defs = signal_defs(setup)
    lines, meta = load_lines(work, number, defs, setup.get("classes"), setup.get("cost", "mean"))
    tuned, dims, start = dims_of(setup, defs)
    scorer = Scorer(lines, tuned)
    train_masks, test_masks = ss.split_masks()
    every_year = np.ones(len(ss.YEARS), dtype=bool)
    nifty_years = json.loads((work / "nifty_years.json").read_text(encoding="utf-8"))
    is_stock = setup["who"] == "STOCK"
    centre = start["line"]
    report: dict = {"number": number, "name": setup["name"], "label": LABEL, "symbols": len(meta["symbols"]), "rows": sum(len(x.rows["day"]) for x in lines.values())}
    report["original"] = describe_cfg(start, defs, tuned)
    report["original_exact_candle"] = summary(lines[centre], start, tuned, nifty_years, is_stock, exact=True)
    report["original_stats"] = summary(lines[centre], start, tuned, nifty_years, is_stock)
    report["original_oos"] = fixed_test(scorer, start, test_masks)
    variants = {"as named": (start, dims, tuned)}
    if "days to expiry" in setup["filters"]:
        free_start = {**start, "days to expiry": "off"}
        free_dims = {k: v for k, v in dims.items() if k != "days to expiry"}
        variants["without the expiry filter"] = (free_start, free_dims, tuned)
    report["variants"] = {}
    for name, (begin, use_dims, use_tuned) in variants.items():
        one: dict = {}
        real = nested(scorer, begin, use_dims, train_masks, test_masks)
        one["start_oos"] = fixed_test(scorer, begin, test_masks)
        one["start_stats"] = summary(lines[begin["line"]], begin, use_tuned, nifty_years, is_stock)
        one["nested_oos"] = {"net_r": real["net_r"], "trades": real["trades"], "picks": [describe_cfg(p, defs, use_tuned) for p in real["picks"]]}
        floor = max(MIN_TRAIN_TRADES, FLOOR_SHARE * float(scorer.years(begin)[1].sum()))
        final = choose(scorer, begin, use_dims, every_year, floor)
        one["tuned"] = describe_cfg(final, defs, use_tuned)
        one["tuned_cfg"] = {k: v for k, v in final.items()}
        one["tuned_stats"] = summary(lines[final["line"]], final, use_tuned, nifty_years, is_stock)
        one["tuned_oos_fixed"] = fixed_test(scorer, final, test_masks)
        tables = {}
        for dim, (options, near) in use_dims.items():
            at = options.index(final[dim])
            rows_out = []
            for i in near[at] if dim in ("line", "exit") else range(len(options)):
                c = {**final, dim: options[i]}
                s, n = scorer.years(c)
                t = fixed_test(scorer, c, test_masks)
                rows_out.append({"option": defs[options[i]] if dim == "line" else COLUMNS[options[i]] if dim == "exit" else options[i], "trades": int(n.sum()), "net_r": round(float(s.sum() / n.sum()), 3) if n.sum() else None,
                                 "oos": t["net_r"], "per_split": t["per_split"], "neighbour": i in near[at], "chosen": i == at})
            good = [r["net_r"] for r in rows_out if r["neighbour"] and r["net_r"] is not None]
            tables[dim] = {"rows": rows_out, "neighbour_low": min(good) if good else None, "neighbour_high": max(good) if good else None, "chosen": rows_out[[r["chosen"] for r in rows_out].index(True)]["option"]}
        one["neighbours"] = tables
        report["variants"][name] = one
    report["tries"] = len(scorer.tried)
    (work / f"tuned_{number}.partial.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print("real done, tries", report["tries"], flush=True)
    rng = np.random.default_rng(3146 + number)
    for name, (begin, use_dims, use_tuned) in variants.items():
        luck = []
        for k in range(shuffles):
            for line in lines.values():
                line.shuffle(rng)
            scorer.forget()
            got = nested(scorer, begin, use_dims, train_masks, test_masks)
            if got["net_r"] is not None:
                luck.append(got["net_r"])
            if k % 10 == 0:
                print(name, k, flush=True)
        for line in lines.values():
            line.shuffle(None)
        scorer.forget()
        one = report["variants"][name]
        one["luck"] = {"runs": len(luck), "median": round(float(np.median(luck)), 3) if luck else None, "p95": round(float(np.quantile(luck, 0.95)), 3) if luck else None, "max": round(float(np.max(luck)), 3) if luck else None}
        one["beats_luck_share"] = round(float((np.array(luck) < one["nested_oos"]["net_r"]).mean()), 3) if luck and one["nested_oos"]["net_r"] is not None else None
    if "days to expiry" in setup["filters"]:
        band = {"0-1": (0, 1), "2-3": (2, 3)}[setup["filters"]["days to expiry"]]
        tuned_cfg = report["variants"]["without the expiry filter"]["tuned_cfg"]
        report["expiry_check"] = expiry_check(lines, centre, setup, {**start, "days to expiry": "off"}, tuned, band)
        report["expiry_check_tuned"] = expiry_check({tuned_cfg["line"]: lines[tuned_cfg["line"]]}, tuned_cfg["line"], setup, tuned_cfg, tuned, band)
    report["defs"] = defs
    (work / f"tuned_{number}.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print("done", number, flush=True)


WATCH_MIN_TRADES = {1: 20, 2: 8, 3: 10, 4: 10, 5: 10, 6: 10, 7: 10}      # in the test years, per symbol: setup 2 trades about a sixth as often as setup 1


def per_symbol(line: Line, cfg: dict, tuned: list[str], names: list[str]) -> dict[str, dict]:
    """Each symbol's trades by year: (sum of net R, trades) per year of the search's years."""
    idx = first_of_cross(line.rows["sid_cross"], mask_of(line.rows, cfg, tuned))
    y = line.net(cfg["exit"])[idx].astype(float)
    sid, year = (line.rows["sid_cross"][idx] % 1024).astype(np.int64), line.year[idx]
    out = {}
    for s in np.unique(sid):
        here = sid == s
        out[names[int(s)]] = {"sums": np.bincount(year[here], y[here], minlength=len(ss.YEARS)), "counts": np.bincount(year[here], minlength=len(ss.YEARS)).astype(float)}
    return out


def pick_watchlist(symbols: dict[str, dict], train_masks: list[np.ndarray], test_masks: list[np.ndarray], least: int) -> dict:
    """Does picking names work? Each split picks the symbols above zero on its earlier years (at least ``least`` trades there) and scores them on its later ones, against all symbols in the same
    years. The list itself: above zero on the test years pooled and on the years before them, at least ``least`` trades in the test years."""
    picked_sum = picked_n = all_sum = all_n = 0.0
    every_split = []
    for train, test in zip(train_masks, test_masks):
        p_s = p_n = a_s = a_n = 0.0
        for got in symbols.values():
            a_s += got["sums"][test].sum()
            a_n += got["counts"][test].sum()
            if got["counts"][train].sum() >= least and got["sums"][train].sum() > 0:
                p_s += got["sums"][test].sum()
                p_n += got["counts"][test].sum()
        every_split.append({"picked": round(p_s / p_n, 3) if p_n else None, "picked_trades": int(p_n), "all": round(a_s / a_n, 3) if a_n else None, "all_trades": int(a_n)})
        picked_sum, picked_n, all_sum, all_n = picked_sum + p_s, picked_n + p_n, all_sum + a_s, all_n + a_n
    test_years = np.any(test_masks, axis=0)
    first_test = int(np.argmax(test_years))
    before = np.arange(len(ss.YEARS)) < first_test
    rows = []
    for name, got in symbols.items():
        n_test, n_before = got["counts"][test_years].sum(), got["counts"][before].sum()
        if n_test >= least and got["sums"][test_years].sum() > 0 and n_before >= least / 2 and got["sums"][before].sum() > 0:
            rows.append({"symbol": name, "test_trades": int(n_test), "test_net_r": round(float(got["sums"][test_years].sum() / n_test), 3), "before_trades": int(n_before),
                         "before_net_r": round(float(got["sums"][before].sum() / n_before), 3), "test_years_up": int(sum(got["sums"][i] > 0 for i in np.nonzero(test_years)[0] if got["counts"][i]))})
    rows.sort(key=lambda r: -r["test_net_r"])
    return {"picked_then_scored": round(picked_sum / picked_n, 3) if picked_n else None, "picked_trades": int(picked_n), "all_symbols": round(all_sum / all_n, 3) if all_n else None, "all_trades": int(all_n), "per_split": every_split,
            "symbols_read": len(symbols), "least_test_trades": least, "list": rows}


def run_watchlists(work: Path) -> None:
    """Per strategy, from its tuned setting (expiry filter off for 1 and 2). Picking names from the same results adds selection bias: ``picked_then_scored`` shows what picking earned on later years."""
    train_masks, test_masks = ss.split_masks()
    out: dict = {"label": "EXPLORATORY. Picking names from the same results adds selection bias; survivorship: today's F&O stocks. picked_then_scored is the honest figure: names chosen on earlier years, scored on later ones."}
    for number, variant in ((1, "without the expiry filter"), (2, "without the expiry filter"), (3, "as named"), (4, "as named"), (5, "as named"), (6, "as named"), (7, "as named")):
        setup = SETUPS[number]
        path = work / f"tuned_{number}.json"
        path = path if path.exists() else work / f"tuned_{number}.partial.json"
        if not path.exists():
            continue
        defs = signal_defs(setup)
        tuned, _, _ = dims_of(setup, defs)
        cfg = json.loads(path.read_text(encoding="utf-8"))["variants"][variant]["tuned_cfg"]
        lines, _ = load_lines(work, number, defs, setup.get("classes"), setup.get("cost", "mean"))
        names = []
        for p in sorted((work / "rows" / str(setup.get("rows_from", number))).glob("*.npz")):
            with np.load(p) as held:
                names.append(str(held["symbol"]))
        least = WATCH_MIN_TRADES[number]
        got = pick_watchlist(per_symbol(lines[cfg["line"]], cfg, tuned, names), train_masks, test_masks, least)
        out[str(number)] = {"name": setup["name"], "variant": variant, "setting": describe_cfg(cfg, defs, tuned), **got}
        print(number, setup["name"], got["picked_then_scored"], got["picked_trades"], got["all_symbols"], got["all_trades"], [r["symbol"] for r in got["list"]], flush=True)
    (work / "watchlists.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")


def passes_on_idea(known: dict, cfg: dict, tuned: list[str], dte: float, mins: float) -> bool:
    """One recorded idea against a setting's filters; the same option functions as the replay rows."""
    one = {"adx": known["adx"], "slope": known["adx_slope"], "rvol": known["rvol"], "dte": np.array([dte]), "gap": known["gap"], "rs": known["rs"], "nifty": known["nifty"],
           "st": ((known["st7"] > 0).astype(np.int8) + 2 * (known["st10"] > 0).astype(np.int8)), "mins": np.array([mins])}
    for name in tuned:
        fn = dict(FILTER_OPTIONS[name])[cfg[name]]
        if fn is not None and not bool(np.asarray(fn(one)).all()):
            return False
    return True


def run_layer_a(data: Path, work: Path) -> None:
    """Each setting of each setup on the recorded ideas: real premiums, the ideas' own stops and targets, paper candle-touch fills. Never blended with Layer B."""
    from backtest.core import data_root, engine, load_config
    from backtest.core.data import Cache
    from backtest.tools import alert_filter_lab as lab
    config = load_config()
    cache = Cache(data_root(config), config)
    ctx = engine.Context(config, cache)
    table = study.DayTable(ctx, engine.regime_labeller(ctx), cache.daily(config["fetch"]["vix_symbol"]))
    sessions = lab.idea_sessions(data, study.A_FROM, study.A_TO)
    bars = lab.RecordedBars(data, sessions)
    rows = [r for r in lab.load_ideas(data, study.A_FROM, study.A_TO, bars) if r["kind"] == "OPTION" and r["recorded"]]
    card = lab.card_facts(data, study.A_FROM, study.A_TO)
    nifty = ec.Reference(bars.underlying("NIFTY"))
    frames_of: dict = {}
    out: dict = {"label": "LAYER A: real recorded premiums, the ideas' own stops and targets, paper candle-touch fills, 15 Oct - 6 Nov 2026, NIFTY up about 10 %. Too few to judge anything below 15.", "ideas": len(rows), "sessions": len(sessions), "setups": {}}

    def check(setup: dict, cfg: dict, tuned: list[str], defs: list[dict]) -> dict:
        line = defs[cfg["line"]]
        tf, side = line["tf"], setup["side"]
        passed = []
        side_ideas = crossed = 0
        for r in rows:
            if r["direction"] != side:
                continue
            is_stock = not r["is_index"]
            if (setup["who"] == "STOCK") != is_stock:
                continue
            side_ideas += 1
            if setup["who"] == "BANKNIFTY" and r["symbol"] != "BANKNIFTY":
                continue
            if setup["who"] == "OTHER INDEX" and r["symbol"] in ss.ROOTS:
                continue
            if setup.get("classes") and r["symbol"] not in setup["classes"]:
                continue
            at = r["entry_at"] or r["card_at"]
            held = bars.underlying(r["symbol"])
            if at is None or len(held) < 200:
                continue
            if r["symbol"] not in frames_of:
                frames_of[r["symbol"]] = ({t: ec.build_frame(held, t) for t in (10, 15, 30, 45, 60)}, ec.build_days(held), {})
            frames, facts, views = frames_of[r["symbol"]]
            key = (line["kind"], line["fast"], line["slow"], tf)
            if key not in views:
                v = ss.line_view(frames[tf], *key[:3])
                views[key] = (v, *ec.crosses(v))
            v, up, down = views[key]
            i = int(np.searchsorted(v.close_at, int(at.timestamp()) // 60, "right")) - 1
            mine = up if side > 0 else down
            pos = int(np.searchsorted(mine, i, "right")) - 1
            since = i - int(mine[pos]) if pos >= 0 else -1
            if i < 1 or pos < 0 or not side * (v.fast[i] - v.slow[i]) > 0 or (since >= cfg["within"] if cfg["within"] > 0 else since != -cfg["within"] - 1):
                continue
            crossed += 1
            idx, dirs = np.array([i]), np.array([side])
            known = ec.features(frames, tf, idx, dirs, facts, nifty, {}, np.sort(np.concatenate((up, down))), view=v)
            expiry = card["expiry"].get(r["id"])
            dte = float((date.fromisoformat(expiry) - date.fromisoformat(r["session"])).days) if expiry else -1.0
            if passes_on_idea(known, cfg, tuned, dte, float(known["mins"][0])):
                passed.append(r)
        y = np.array([r["recorded"]["net_r"] for r in passed], dtype=float)
        day = np.array([ec.to_day(date.fromisoformat(r["session"])) for r in passed], dtype=np.int64)
        stress = [r["recorded"]["st_r"] for r in passed if r["recorded"].get("st_r") is not None]
        return {**ec.win_line(y, day, draws=500), "ideas_this_side": side_ideas, "with_the_cross": crossed, "rs_total": round(sum(r["recorded"]["net_rs"] for r in passed)), "stress_r_assumed": round(float(np.mean(stress)), 3) if stress else None}

    del table
    for number, setup in SETUPS.items():
        path = work / f"tuned_{number}.json"
        if not path.exists():
            continue
        got = json.loads(path.read_text(encoding="utf-8"))
        defs = signal_defs(setup)
        tuned, _, start = dims_of(setup, defs)
        one = {"original": check(setup, start, tuned, defs)}
        for name, variant in got["variants"].items():
            one[name] = check(setup, variant["tuned_cfg"], tuned, defs)
        out["setups"][str(number)] = one
        print(number, json.dumps(one)[:400], flush=True)
    (work / "layer_a.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")


def _line_text(s: dict) -> str:
    if not s.get("n"):
        return "no trades"
    return (f"{s['n']} trades in {s['sessions']} sessions, {s['trades_per_year']} a year; win {s['win_pct']} %, avg win {s['avg_win']:+.2f}, avg loss {s['avg_loss']:+.2f}; net {s['net_r']:+.3f} R {s['net_ci']}; "
            f"stress {s['stress_net_r']:+.3f}; worst year {s['worst_year']:+.3f}, {s['positive_years']}/{s['years_read']} years up; longest losing run {s['max_losing_run']}; "
            f"MODELLED after time decay {s['net_after_modelled_theta']:+.3f} (decay {s['modelled_theta_r']:.3f} R, mean hold {s['mean_hold_minutes']} min)")


def _what(c: dict) -> str:
    exit_text = f"stop {c['stop_atr']} ATR, " + (f"trail {c['trail_atr']} ATR behind the peak after +1 ATR" if c["trail_atr"] else f"target {c['target_atr']} ATR" if c["target_atr"] else "no target") + (f", out after {c['exit_after_candles']} candles" if c["exit_after_candles"] else "")
    entry = f"cross within {c['within']}" if c["within"] > 0 else f"only candle {-c['within']} after the cross"
    return f"{c['average']} {c['fast']}/{c['slow']}, {c['tf']} min, {entry}, {exit_text}; " + ", ".join(f"{k} {v}" for k, v in c["filters"].items())


def preset_of(setup: dict, c: dict) -> dict:
    """The values for My strategies: what the engine holds in ``extras``/``volume``/``supertrend``, and what it cannot express yet."""
    f = c["filters"]
    config: dict = {"timeframe_minutes": c["tf"], "ema": {"average": c["average"], "fast": c["fast"], "slow": c["slow"], "cross_within_bars": abs(c["within"]), "only_that_candle": c["within"] < 0}, "volume": {"enabled": False},
                    "supertrend": {"require_green": False},
                    "extras": {"direction": {"enabled": True, "side": "breakout" if setup["side"] > 0 else "breakdown"},
                               "who": {"enabled": True, "kind": {"STOCK": "stock", "BANKNIFTY": "BANKNIFTY", "OTHER INDEX": "other_index", "ALL INDEX": "index"}[setup["who"]]}}}
    missing = []
    for name, value in f.items():
        if name == "adx":
            config["extras"]["adx"] = {"enabled": True, "min": float(value[2:]), "rising": f.get("adx rising") == "rising"}
        elif name == "days to expiry" and value != "off":
            low, high = {"0-1": (0, 1), "2-3": (2, 3), "4-7": (4, 7), "8+": (8, 400)}[value]
            config["extras"]["days_to_expiry"] = {"enabled": True, "min": low, "max": high}
        elif name == "gap" and value != "off":
            config["extras"]["gap"] = {"enabled": True, "side": "with", "min_pct": float(value.split(">=")[1])}
        elif name == "strength" and value != "off":
            config["extras"]["strength"] = {"enabled": True}
            if value != ">0":
                missing.append(f"strength {value} (the engine reads above zero)")
        elif name == "volume":
            config["volume"] = {"enabled": True, "min_ratio": float(value[2:-1])}
        elif name == "supertrend" and value != "off":
            config["supertrend"] = {"settings": {"10,3": [[10, 3]], "7,3": [[7, 3]], "both": [[7, 3], [10, 3]]}[value], "require_green": True, "require_flip": False}
        elif name == "NIFTY day" and value not in ("off", "with >=0"):
            # the engine's check also limits NIFTY's last 60 minutes against the idea; at its top value that limit reads nothing
            config["extras"]["nifty_day"] = {"enabled": True, "side": "with", "since_open_pct": float(value.split(">=")[1]), "m60_against_max_pct": 20.0}
        elif name == "NIFTY day" and value == "with >=0":
            config["extras"]["nifty_day"] = {"enabled": True, "side": "with", "since_open_pct": 0.0, "m60_against_max_pct": 20.0}
    if f.get("from min", "0") != "0" or f.get("to min", "315") != "315":
        config["extras"]["time_window"] = {"enabled": True, "from_minutes_after_open": int(f.get("from min", "0")), "to_minutes_after_open": int(f.get("to min", "315"))}
    af.validate_config(config)
    return {"name": setup["name"], "side": "buy call" if setup["side"] > 0 else "buy put", "who": setup["who"], "settings": config, "exit_plan": {"stop_atr": c["stop_atr"], "target_atr": c["target_atr"], "trail_atr": c["trail_atr"], "exit_after_candles": c["exit_after_candles"]},
            "not_in_engine": missing, "calibration": "UNCALIBRATED", "label": "EXPLORATORY: replay only, no holdout"}


def yaml_row(number: int, setup: dict, name: str, variant: dict, watch: list[str]) -> str:
    """One row in the shape of core/config/my_strategies.yaml, plus the exit plan and watchlist that file has no field for, as comments."""
    preset = preset_of(setup, variant["tuned"])
    stats = variant["tuned_stats"]
    slug = f"tuned-{number}" + ("-no-expiry" if name != "as named" else "")
    evidence = (f"exploratory tuned: {stats.get('net_r')} R all years on {stats.get('n')} replay trades, tuned on earlier years and scored on later {variant['nested_oos']['net_r']} R, "
                f"luck 95 % {variant['luck']['p95']}; no real premium, no holdout")
    return "\n".join([f"  - id: {slug}", f"    name: \"{setup['name']}, tuned{'' if name == 'as named' else ', no expiry filter'}\"", "    status: research", f"    evidence: \"{evidence}\"",
                      f"    settings: {json.dumps(preset['settings'])}", f"    # exit plan: {json.dumps(preset['exit_plan'])}", f"    # watch: {', '.join(watch) or 'none'}",
                      *([f"    # cannot express: {', '.join(preset['not_in_engine'])}"] if preset["not_in_engine"] else [])])


def report_text(work: Path, summary_text: str) -> tuple[str, dict]:
    lines = [summary_text.rstrip(), "", LABEL, ""]
    payload: dict = {"label": LABEL, "setups": {}}
    watch = json.loads((work / "watchlists.json").read_text(encoding="utf-8")) if (work / "watchlists.json").exists() else {}
    payload["watchlists"] = watch
    payload["cost_check"] = json.loads((work / "cost_check.json").read_text(encoding="utf-8")) if (work / "cost_check.json").exists() else {}
    rows_out = []
    layer_a = json.loads((work / "layer_a.json").read_text(encoding="utf-8")) if (work / "layer_a.json").exists() else {"setups": {}}
    flat = [a for a, move in json.loads((work / "nifty_years.json").read_text(encoding="utf-8")).items() if move < 5]
    for number, setup in SETUPS.items():
        path = work / f"tuned_{number}.json"
        if not path.exists():
            lines += [f"== {number} {setup['name']}: not finished", ""]
            continue
        got = json.loads(path.read_text(encoding="utf-8"))
        payload["setups"][str(number)] = got
        lines += [f"== {number} {setup['name']}. {got['symbols']} symbols, {got['rows']} candles read, {got['tries']} settings tried on the real outcomes (T-3123: counted per setup)",
                  f"  ORIGINAL, as the search read it (only the candle N after the cross): {_line_text(got['original_exact_candle'])}",
                  f"  ORIGINAL, as the engine reads it (first passing candle within N): {_line_text(got['original_stats'])}",
                  f"  Original in the test windows: {got['original_oos']['net_r']} R on {got['original_oos']['trades']}; per split {got['original_oos']['per_split']} ({got['original_oos']['per_split_trades']})"]
        for name, v in got["variants"].items():
            luck = v.get("luck") or {}
            lines += [f"  -- {name}", f"  Start in the test windows: {v['start_oos']['net_r']} R on {v['start_oos']['trades']}; per split {v['start_oos']['per_split']}",
                      f"  TUNED ON EARLIER YEARS, SCORED ON LATER: {v['nested_oos']['net_r']} R on {v['nested_oos']['trades']}; luck median {luck.get('median')}, 95 % {luck.get('p95')}, most {luck.get('max')} ({luck.get('runs')} runs); better than {v.get('beats_luck_share')} of shuffles",
                      "  What each split chose: " + " | ".join(_what(p) for p in v["nested_oos"]["picks"]),
                      f"  TUNED, all years: {_what(v['tuned'])}", f"  {_line_text(v['tuned_stats'])}", f"  Its own test windows (chosen with sight of them, so flattering): {v['tuned_oos_fixed']['net_r']} R, per split {v['tuned_oos_fixed']['per_split']}",
                      f"  Per year {v['tuned_stats'].get('per_year')}; years NIFTY rose under 5 % or fell {flat}: {[v['tuned_stats'].get('per_year', {}).get(a) for a in flat]}; regime {v['tuned_stats'].get('regime')}",
                      f"  {'setting':<16}{'chosen':<34}{'neighbours net R':<22}neighbours (value: trades, net R, test windows)"]
            for dim, t in v["neighbours"].items():
                def show(o):
                    if dim == "line":
                        return f"{o['kind']} {o['fast']}/{o['slow']} {o['tf']}m"
                    if dim == "exit":
                        return f"{o['stop']}/{o['target']}" + (f" trail {o['trail']}" if o["trail"] else "") + (f" {o['horizon']} candles" if o["horizon"] else "")
                    return str(o)
                near = "; ".join(f"{'*' if r['chosen'] else ''}{show(r['option'])}: {r['trades']}, {r['net_r']}, {r['oos']}" for r in t["rows"] if r["neighbour"])
                splits = [x for r in t["rows"] if r["neighbour"] for x in r["per_split"] if x is not None]
                lines.append(f"  {dim:<16}{show(t['chosen']):<34}{str(t['neighbour_low']) + ' .. ' + str(t['neighbour_high']):<22}worst split {min(splits) if splits else None}; {near}")
        for key, title in (("expiry_check", "original line"), ("expiry_check_tuned", "tuned line")):
            e = got.get(key)
            if e:
                centre = e["lines"][0]
                lines += [f"  EXPIRY CHECK, {title}, window {e['window']} calendar days to expiry against the same weekdays with 8+ days: in {centre['in']} on {centre['n_in']}, control {centre['ctrl']} on {centre['n_ctrl']}, difference {centre['diff']}, session-clustered p {centre['p']}; nearby lines better in {e['lines_positive']}, significant in {e['lines_significant']}",
                          f"  Profile by calendar days to expiry: {e.get('profile')}", f"  By year {e.get('per_year')}"]
        a = layer_a["setups"].get(str(number))
        if a:
            lines.append("  RECORDED REAL PREMIUMS (own stops and targets, kept apart): " + "; ".join(f"{k}: {x.get('ideas_this_side')} ideas this side and group, {x.get('with_the_cross')} with the cross, {x.get('n')} pass, win {x.get('win_pct')} %, net {x.get('net_r')} {x.get('net_ci')}, Rs {x.get('rs_total')}" for k, x in a.items()))
        w = watch.get(str(number))
        if w:
            lines.append(f"  WATCHLIST ({w['variant']}, at least {w['least_test_trades']} test trades): names picked on earlier years scored {w['picked_then_scored']} R on {w['picked_trades']} later trades, all names {w['all_symbols']} on {w['all_trades']}. "
                         + (", ".join(f"{r['symbol']} {r['test_net_r']:+.2f} on {r['test_trades']}" for r in w["list"]) or "no name passes"))
        lines.append("")
        payload.setdefault("presets", {})[str(number)] = {name: preset_of(setup, v["tuned"]) for name, v in got["variants"].items()}
        for name, v in got["variants"].items():
            names = [r["symbol"] for r in w["list"]] if w and w["variant"] == name else []
            rows_out.append(yaml_row(number, setup, name, v, names))
    payload["layer_a"] = layer_a
    lines += ["VALUES FOR my_strategies.yaml (each settings line loads through setup_evaluator.validate_config; this file has no field for the exit plan or the watchlist, so they are comments)", *rows_out]
    return "\n".join(lines) + "\n", payload


# ---------------------------------------------------------------------------------------------------------- T-3237 day-level luck

DAY_LUCK_SEED = 3237


def every_candle_outcomes(base: ec.Base, frame: ec.Frame, facts: ec.Days, side: int, exit_minute: int) -> dict[str, np.ndarray]:
    """Every closed candle of one timeframe inside the plan window (as ``setup_rows`` keeps them), walked on the exit grid on the setup's side: the table a moved
    session's outcome is read from. Key = IST day * 1440 + minutes after that session's open at the candle's close."""
    idx = np.arange(len(frame.c))
    mins = ec.clock(frame.close_at) - facts.open_minute[np.searchsorted(facts.days, frame.day)]
    idx = idx[mins <= 315]
    done = walk_grid(base, frame.close_at[idx], frame.day[idx], frame.atr[idx], np.full(len(idx), side, dtype=np.int64), frame.tf, exit_minute)
    good = done["valid"]
    key = frame.day[idx][good].astype(np.int64) * 1440 + mins[idx][good]
    order = np.argsort(key, kind="stable")
    return {"key": key[order], "y": done["y"][good][order].astype(np.float16), "atr_pct": done["atr_pct"][good][order]}


def run_day_table(work: Path, number: int) -> None:
    """The outcome of every candle of each timeframe of setup ``number``'s lines, per symbol of its rows, development sessions only (``run_rows``'s cut)."""
    from backtest.core import data_root, file_name, load_config
    from backtest.core.data import Cache
    config = load_config()
    cache = Cache(data_root(config), config)
    nifty_all = cache.bars("5minute", INDEX_SPOT_NAMES["NIFTY"])
    windows = study.study_windows(nifty_all)
    exit_minute = sum(int(p) * m for p, m in zip(study.plan_window("")[2].split(":"), (60, 1)))
    setup = SETUPS[number]
    tfs = sorted({d["tf"] for d in signal_defs(setup)})
    target = work / "day_table" / str(number)
    target.mkdir(parents=True, exist_ok=True)
    for path in sorted((work / "rows" / str(setup.get("rows_from", number))).glob("*.npz")):
        with np.load(path) as held:
            symbol = str(held["symbol"])
        bars = study.development_bars(cache.bars("5minute", symbol), windows["development"], windows["holdout_from"])
        base, facts = ec.build_base(bars), ec.build_days(bars)
        out = {}
        for tf in tfs:
            got = every_candle_outcomes(base, ec.build_frame(bars, tf), facts, setup["side"], exit_minute)
            out.update({f"{k}_{tf}": v for k, v in got.items()})
        np.savez(target / f"{file_name(symbol)}.npz", **out)
        print(symbol, {tf: len(out[f"key_{tf}"]) for tf in tfs}, flush=True)
    (target / "windows.json").write_text(json.dumps({"range": windows["range"], "holdout_from": windows["holdout_from"]}), encoding="utf-8")


def moved_rows(rows: dict, tf_table: dict[str, np.ndarray], src_day: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(y, atr_pct) of each row read from session ``src_day`` (one per row) at the row's clock; NaN where that session has no candle at that clock."""
    key = src_day.astype(np.int64) * 1440 + rows["mins"].astype(np.int64)
    at = np.searchsorted(tf_table["key"], key)
    hit = at < len(tf_table["key"])
    hit[hit] = tf_table["key"][at[hit]] == key[hit]
    y = np.full((len(key), len(COLUMNS)), np.nan, dtype=np.float32)
    atr = np.full(len(key), np.nan, dtype=np.float32)
    y[hit], atr[hit] = tf_table["y"][at[hit]], tf_table["atr_pct"][at[hit]]
    return y, atr


def apply_day_map(lines: dict[int, Line], tf_of_line: dict[int, int], tables: dict[int, dict], calendar: np.ndarray, day_map: np.ndarray | None) -> None:
    """One map for every line (session k reads session day_map[k] of ``calendar``); None puts the real outcomes back. One symbol a setup (the table's)."""
    for number, line in lines.items():
        if day_map is None:
            line.move_days(None, None)
            continue
        src = calendar[day_map[np.searchsorted(calendar, line.rows["day"])]]
        line.move_days(*moved_rows(line.rows, tables[tf_of_line[number]], src))


def in_calendar(lines: dict[int, Line], calendar: np.ndarray) -> tuple[dict[int, Line], int]:
    """Only rows on sessions of the outcome table: a row whose own session cannot be read there is left out of the real run and of every moved run alike."""
    out, dropped = {}, 0
    for number, line in lines.items():
        keep = np.isin(line.rows["day"], calendar)
        dropped += int((~keep).sum())
        out[number] = Line({k: v[keep] for k, v in line.rows.items()}, line.cost[keep], line.stress[keep])
    return out, dropped


def p_at_least(real: float, luck: np.ndarray) -> float:
    """Share of luck runs at or above the real figure, counting the real run itself (never 0)."""
    luck = luck[np.isfinite(luck)]
    return round(float((1 + (luck >= real).sum()) / (1 + len(luck))), 4)


def run_day_luck(work: Path, number: int, maps: int, shifts: int, nested_maps: int, nested_shifts: int) -> None:
    """Does the setup's DAY choice beat random sessions? Its picks stay where they are; each pick's outcome is read from another session at the same clock
    (a permutation of whole sessions: every filter that is constant over a day is broken, the market's drift stays in), and from a circular shift of the
    sessions (keeps runs of days together, the harsher reading). Two readings: the tuned row fixed (p-value, session-bootstrap interval of the mean and of
    its excess over every session at the same clock), and the whole nested tuning again on moved sessions, so every try is counted again."""
    from backtest.core import file_name
    setup = SETUPS[number]
    defs = signal_defs(setup)
    lines, meta = load_lines(work, number, defs, setup.get("classes"), setup.get("cost", "mean"))
    if len(meta["symbols"]) != 1:
        raise SystemExit("the day-level luck test reads one symbol's sessions; this setup has several")
    held = np.load(work / "day_table" / str(number) / f"{file_name(meta['symbols'][0])}.npz")
    tfs = sorted({d["tf"] for d in defs})
    tables = {tf: {k: held[f"{k}_{tf}"] for k in ("key", "y", "atr_pct")} for tf in tfs}
    tf_of_line = {i: d["tf"] for i, d in enumerate(defs)}
    calendar = np.unique(np.concatenate([tables[tf]["key"] // 1440 for tf in tfs]))
    first_row = min(int(x.rows["day"].min()) for x in lines.values())
    calendar = calendar[calendar >= first_row]
    lines, dropped = in_calendar(lines, calendar)
    tuned, dims, start = dims_of(setup, defs)
    stored = json.loads((work / f"tuned_{number}.json").read_text(encoding="utf-8"))["variants"]["as named"]
    final = {k: v for k, v in stored["tuned_cfg"].items()}
    scorer = Scorer(lines, tuned)
    train_masks, test_masks = ss.split_masks()
    report: dict = {"number": number, "name": setup["name"], "label": LABEL + " T-3237 day-level luck test: outcomes moved across whole development sessions.",
                    "sessions": int(len(calendar)), "first_session": ec.from_day(int(calendar[0])).isoformat(), "last_session": ec.from_day(int(calendar[-1])).isoformat(),
                    "rows_outside_the_table_left_out": dropped, "tuned": describe_cfg(final, defs, tuned)}
    # the identity map must give the stored rows back: the table and the rows are the same candles
    apply_day_map(lines, tf_of_line, tables, calendar, np.arange(len(calendar)))
    line = lines[final["line"]]
    idx = first_of_cross(line.rows["sid_cross"], mask_of(line.rows, final, tuned))
    same = line.net(final["exit"])[idx]
    apply_day_map(lines, tf_of_line, tables, calendar, None)
    y = line.net(final["exit"])[idx].astype(float)
    report["identity_check"] = {"rows": int(len(idx)), "found": int(np.isfinite(same).sum()), "equal": int(np.isclose(same, y, atol=2e-3).sum())}
    day = line.rows["day"][idx]
    real = float(y.mean())
    ci = ec.session_bootstrap(y, day, draws=2000, seed=DAY_LUCK_SEED)
    # every session at the same clock: the drift a random day earns at that time, on this line's timeframe, cost on that candle's ATR
    cost_pct = (line.cost * line.rows["atr_pct"])[idx]
    table = tables[tf_of_line[final["line"]]]
    stop = COLUMNS[final["exit"]]["stop"]
    clock_of = table["key"] % 1440
    expected = np.array([np.nanmean((table["y"][clock_of == m, final["exit"]].astype(float) - c / table["atr_pct"][clock_of == m]) / stop)
                         for m, c in zip(line.rows["mins"][idx], cost_pct)])
    excess = y - expected
    ex_ci = ec.session_bootstrap(excess, day, draws=2000, seed=DAY_LUCK_SEED)
    perm_maps = o.day_perms(len(calendar), maps, DAY_LUCK_SEED)
    shift_maps = o.day_shifts(len(calendar), shifts, DAY_LUCK_SEED + 1)
    fixed = {}
    for name, group in (("moved_days", perm_maps), ("shifted_days", shift_maps)):
        means = []
        for m in group:
            src = calendar[m[np.searchsorted(calendar, day)]]
            yy, aa = moved_rows({"mins": line.rows["mins"][idx]}, table, src)
            with np.errstate(invalid="ignore", divide="ignore"):
                v = (yy[:, final["exit"]] - cost_pct / aa) / stop
            means.append(float(np.nanmean(v)))
        means = np.array(means)
        fixed[name] = {"runs": len(means), "median": round(float(np.median(means)), 3), "p95": round(float(np.quantile(means, 0.95)), 3), "p_value": p_at_least(real, means)}
    report["fixed_row"] = {"n": int(len(y)), "sessions": int(len(np.unique(day))), "net_r": round(real, 3), "net_ci_sessions": [round(ci[0], 3), round(ci[1], 3)] if ci else None,
                           "every_session_same_clock_r": round(float(expected.mean()), 3), "excess_r": round(float(excess.mean()), 3),
                           "excess_ci_sessions": [round(ex_ci[0], 3), round(ex_ci[1], 3)] if ex_ci else None, **fixed}
    real_nested = nested(scorer, start, dims, train_masks, test_masks)
    report["nested_real"] = {"net_r": real_nested["net_r"], "trades": real_nested["trades"], "stored": stored["nested_oos"]["net_r"]}
    print("fixed done", json.dumps(report["fixed_row"]), flush=True)
    for name, group in (("moved_days", perm_maps[:nested_maps]), ("shifted_days", shift_maps[:nested_shifts])):
        luck = []
        for k, m in enumerate(group):
            apply_day_map(lines, tf_of_line, tables, calendar, m)
            scorer.forget()
            got = nested(scorer, start, dims, train_masks, test_masks)
            if got["net_r"] is not None:
                luck.append(got["net_r"])
            if k % 20 == 0:
                print(name, k, flush=True)
        apply_day_map(lines, tf_of_line, tables, calendar, None)
        scorer.forget()
        luck = np.array(luck)
        report[f"nested_{name}"] = {"runs": len(luck), "median": round(float(np.median(luck)), 3), "p95": round(float(np.quantile(luck, 0.95)), 3),
                                    "max": round(float(luck.max()), 3), "p_value": p_at_least(real_nested["net_r"], luck)}
    report["settings_read_real_and_luck"] = len(scorer.tried)
    (work / f"day_luck_{number}.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print(json.dumps(report, default=str), flush=True)


def record_tries(work: Path) -> None:
    """One row for this tuning in the search record, tries per setup (T-3123), never the study register."""
    from backtest import trial_ledger
    tries = {}
    for number in SETUPS:
        path = work / f"tuned_{number}.json"
        if path.exists():
            tries[str(number)] = json.loads(path.read_text(encoding="utf-8"))["tries"]
    target = Path(trial_ledger.__file__).resolve().parent / "research_searches.jsonl"
    trial_ledger.append_jsonl(target, [{"ticket": "T-3146", "study": "backtest.tools.setup_tuning", "exploratory": True, "evaluated_at": "2026-11-07", "settings_tried_per_setup": tries,
                                        "note": "on top of the T-3121 search total; any candidate promoted later carries both"}])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", action="store_true")
    parser.add_argument("--layer-a", action="store_true")
    parser.add_argument("--cost-check", action="store_true")
    parser.add_argument("--watchlists", action="store_true")
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--txt", type=Path)
    parser.add_argument("--tune", type=int)
    parser.add_argument("--data", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--shard")
    parser.add_argument("--shuffles", type=int, default=100)
    parser.add_argument("--day-table", type=int, help="T-3237: every candle's outcome of setup N's timeframes (needs --data)")
    parser.add_argument("--day-luck", type=int, help="T-3237: the day-level luck test of setup N (after --day-table and --tune N)")
    parser.add_argument("--maps", type=int, default=2000)
    parser.add_argument("--shifts", type=int, default=500)
    parser.add_argument("--nested-maps", type=int, default=200)
    parser.add_argument("--nested-shifts", type=int, default=100)
    args = parser.parse_args(argv)
    args.work.mkdir(parents=True, exist_ok=True)
    if args.data:
        os.environ["MIA_BACKTEST_DATA_DIR"] = str(args.data / "replay-data" / "data")
    if args.rows:
        run_rows(args.work, args.shard)
    elif args.tune:
        run_tune(args.work, args.tune, args.shuffles)
    elif args.day_table:
        run_day_table(args.work, args.day_table)
    elif args.day_luck:
        run_day_luck(args.work, args.day_luck, args.maps, args.shifts, args.nested_maps, args.nested_shifts)
    elif args.layer_a:
        run_layer_a(args.data, args.work)
    elif args.cost_check:
        run_cost_check(args.work)
    elif args.watchlists:
        run_watchlists(args.work)
    elif args.report:
        text, payload = report_text(args.work, args.summary.read_text(encoding="utf-8") if args.summary else "")
        args.txt.write_text(text, encoding="utf-8")
        args.out.write_text(json.dumps(payload, indent=1, default=str), encoding="utf-8")
    if args.record:
        record_tries(args.work)
    print("done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
