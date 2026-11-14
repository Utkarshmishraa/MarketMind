"""T-3121 (owner 6 Nov 2026): search the permutations of the moving average cross setup, keep only what beats luck. RESEARCH ONLY,
EXPLORATORY: nothing here changes a live rule, card or setting; no Kite; read-only on an after-close copy. The S2 holdout and
embargo are cut before any candle exists (``ema_cross_timeframes_study.development_bars``); nothing spends a holdout.

One row per signal, codes for every filter, then combinations are read as tables over the codes, so a shuffle costs one
pass over the rows. A cell is (average and periods, timeframe, direction, entry, who). A combination is a cell plus at most
MAX_FILTERS filters: the full product of the grid is about 240 billion, nearly all of it below the minimum sample.

Walk-forward: for each split the combination is chosen on the earlier years (net R above zero on at least MIN_TRAIN trades)
and scored on the next years, MIN_TEST trades at least; it must be chosen in at least MIN_SPLITS splits. Its result is the pooled
net R over the test windows where it was chosen. Luck test: the whole search again with outcomes shuffled within session in
each cell (so within session and direction), N_SHUFFLES times: the best result per direction and who under shuffling is what
luck alone can reach. A shuffle inside a session cannot break a filter that is the same for the whole session (VIX, days to
expiry), so for those the bar is the session's own result, and those filters cannot be cleared by this test alone.

Layer B is the underlying's move, net of the yardstick in ``backtest.ema_cross_cuts``, never a premium. A stock cell keeps at most
PER_SYMBOL_CELL evenly spaced rows of each symbol, labelled; trades per year are scaled back. Layer A is the recorded ideas with
real premiums, kept apart, same evaluator, earlier half of the sessions against the later.

Trial accounting: one row in ``backtest/research_searches.jsonl`` with the total tried, never the study register (T-3123).

    python -m backtest.tools.setup_search --data <copy> --features --work <dir> --shard k/n
    python -m backtest.tools.setup_search --split-cells --work <dir>
    python -m backtest.tools.setup_search --search --work <dir> --shard k/n [--shuffles 200]
    python -m backtest.tools.setup_search --ideas --data <copy> --work <dir>       (Layer A rows and search)
    python -m backtest.tools.setup_search --report --work <dir> --out <json> --txt <txt> [--summary <txt>] [--record]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date
from itertools import combinations
from pathlib import Path

import numpy as np

from shared.contracts import setup_evaluator as af
from backtest import ema_cross_cuts as ec
from backtest.tools import ema_cross_timeframes_study as study
from backtest.tools.index_study_common import ROOTS, research_history_from
from shared.contracts.kite_names import INDEX_EXCHANGE, INDEX_SPOT_NAMES

TIMEFRAMES = af.TIMEFRAMES
PAIRS = tuple(tuple(int(n) for n in p.split("/")) for p in ("5/13", "8/21", "9/20", "9/21", "10/20", "12/26", "20/50"))   # fast/slow periods
KINDS = ("EMA", "DEMA")
LINES = tuple((k, f, s) for k in KINDS for f, s in PAIRS)
ENTRIES = ("within 1", "within 2", "within 3", "within 5", "pullback")
WHO = {0: "OTHER INDEX", **{i + 1: root for i, root in enumerate(ROOTS)}, 3: "STOCK"}
PER_SYMBOL_CELL = 500
MAX_FILTERS = 3
N_SHUFFLES = 200
MIN_TRAIN, MIN_TEST, MIN_SPLITS = 100, 30, 3       # trades; each split; splits chosen in
A_MIN_TRAIN, A_MIN_TEST = 15, 15                   # Layer A, per half of the sessions
# owner 13 Nov 2026: the years start at backtest.yaml history_from (2018); each split trains on every tested year before its test years
FIRST_YEAR = date.fromisoformat(research_history_from()).year
SPLITS = tuple((tuple(range(FIRST_YEAR, test[0])), test) for test in ((2020,), (2021,), (2022,), (2023, 2024)))
YEARS = tuple(range(FIRST_YEAR, 2025))
TOP_PER_CELL = 40
# Friction is one replaceable table: rows are read in order, the first match wins, "*" matches anything. Costs come off at search time from
# the rows' gross R and ATR, so a rerun with a measured table (--friction, T-3132) rebuilds no feature. On replay bars only who and time of
# day can be told apart (the underlying has no contract), so moneyness and premium stay "*" here. spot_pct: the cost of a trade; stress_spot_pct:
# on top of it. Both ASSUMED: 0.9 % slippage per side on a premium of about 2 % of spot at delta 0.5; stress 1 % (stock) and 0.3 % (index) per side.
FRICTION_ASSUMED = {"label": "ASSUMED", "rows": [
    {"who": "stock", "moneyness": "*", "time": "*", "premium": "*", "spot_pct": ec.COST_PCT_OF_SPOT, "stress_spot_pct": 0.08},
    {"who": "index", "moneyness": "*", "time": "*", "premium": "*", "spot_pct": ec.COST_PCT_OF_SPOT, "stress_spot_pct": 0.024}]}
LABEL = ("EXPLORATORY search. Layer B: underlying move net of friction, no option premium, stocks = today's F&O list (survivorship), development "
         "sessions only, no holdout spent. Layer A: recorded real premiums, kept apart. Every indicator threshold and period is a PARAMETER UNDER TEST, not a fact.")

# A dimension: its options, and which codes pass each. Option 0 is always "off". The last code is "unknown": it passes only "off".
DIMS: dict[str, dict] = {
    "volume": {"codes": 5, "options": {"off": None, ">=1.2x": (1, 2, 3), ">=1.5x": (2, 3), ">=2x": (3,)}},       # 0 <1.2, 1 1.2-1.5, 2 1.5-2, 3 2+, 4 unknown
    "supertrend": {"codes": 17, "options": {"off": None, "7,3 green": "g7", "10,3 green": "g10", "both green": "g", "7,3 flipped": "f7",
                                            "10,3 flipped": "f10", "both flipped": "f"}},                        # bits g7 1, g10 2, f7 4, f10 8; 16 unknown
    "adx": {"codes": 7, "options": {"off": None, "rising": (1, 3, 5), ">=20": (2, 3, 4, 5), ">=25": (4, 5), ">=20 rising": (3, 5), ">=25 rising": (5,)}},
    "vwap": {"codes": 3, "options": {"off": None, "right side": (1,)}},
    "rsi": {"codes": 5, "options": {"off": None, "40-70": (1, 2), "50-70": (2,)}},                               # 0 <40, 1 40-50, 2 50-70, 3 70+, 4 unknown
    "1h EMA": {"codes": 3, "options": {"off": None, "with": (1,)}},
    "daily EMA": {"codes": 3, "options": {"off": None, "with": (1,)}},
    "squeeze": {"codes": 3, "options": {"off": None, "yes": (1,)}},
    "strength vs NIFTY": {"codes": 3, "options": {"off": None, "stronger": (1,)}},
    "NIFTY day": {"codes": 4, "options": {"off": None, "with": (2,), "against": (0,)}},                          # 0 against, 1 flat, 2 with, 3 unknown
    "time": {"codes": 5, "options": {"off": None, "first 45 min": (0,), "10:00-11:30": (1,), "11:30-13:30": (2,), "13:30-14:30": (3,)}},
    "days to expiry": {"codes": 5, "options": {"off": None, "0-1": (0,), "2-3": (1,), "4-7": (2,), "8+": (3,)}},
    "VIX": {"codes": 5, "options": {"off": None, "<14": (0,), "14-18": (1,), "18-24": (2,), "24+": (3,)}},
    "gap": {"codes": 4, "options": {"off": None, "against": (0,), "none": (1,), "with": (2,)}},
    "distance from fast line": {"codes": 4, "options": {"off": None, "<0.5 ATR": (0,), "<1 ATR": (0, 1)}},       # 0 <0.5, 1 0.5-1, 2 1+, 3 unknown
}
DIM_NAMES = tuple(DIMS)


def _supertrend_passes(rule: str) -> tuple[int, ...]:
    need = {"g7": 1, "g10": 2, "g": 3, "f7": 4, "f10": 8, "f": 12}[rule]
    return tuple(c for c in range(16) if c & need == need)


def option_matrix(dim: str) -> np.ndarray:
    """options x codes, True where the code passes the option."""
    spec = DIMS[dim]
    out = np.zeros((len(spec["options"]), spec["codes"]), dtype=np.int32)
    for i, passes in enumerate(spec["options"].values()):
        if passes is None:
            out[i, :] = 1
        else:
            out[i, list(_supertrend_passes(passes) if isinstance(passes, str) else passes)] = 1
    return out


def grid_size(max_filters: int = MAX_FILTERS) -> int:
    """Combinations of one cell with at most ``max_filters`` filters on."""
    counts = [len(s["options"]) - 1 for s in DIMS.values()]
    return sum(int(np.prod(c)) for k in range(max_filters + 1) for c in combinations(counts, k))


def full_product() -> int:
    return int(np.prod([len(s["options"]) for s in DIMS.values()], dtype=np.int64))


def row_codes(k: dict, flip7: np.ndarray, flip10: np.ndarray, is_index: bool) -> dict[str, np.ndarray]:
    """Each dimension's code per row, from ``ema_cross_cuts.features`` values, signed with the trade."""
    n = len(k["mins"])

    def bins(x, edges, unknown):
        out = np.digitize(x, edges)
        out[np.isnan(x)] = unknown
        return out.astype(np.int8)

    def flag(x):
        out = (x > 0).astype(np.int8)
        out[np.isnan(x)] = 2
        return out

    st = (k["st7"] > 0).astype(np.int8) + 2 * (k["st10"] > 0).astype(np.int8) + 4 * ((flip7 > 0) & (k["st7"] > 0)).astype(np.int8) \
        + 8 * ((flip10 > 0) & (k["st10"] > 0)).astype(np.int8)
    st[np.isnan(k["st7"]) | np.isnan(k["st10"])] = 16
    high = np.digitize(k["adx"], (20.0, 25.0))
    adx = (high * 2 + (k["adx_slope"] > 0)).astype(np.int8)
    adx[np.isnan(k["adx"]) | np.isnan(k["adx_slope"])] = 6
    return {"volume": np.full(n, 4, dtype=np.int8) if is_index else bins(k["rvol"], (1.2, 1.5, 2.0), 4),
            "supertrend": st, "adx": adx, "vwap": np.full(n, 2, dtype=np.int8) if is_index else flag(k["vwap"]),
            "rsi": bins(k["rsi"], (40.0, 50.0, 70.0 + 1e-9), 4), "1h EMA": flag(k["htf"]), "daily EMA": flag(k["daily"]),
            "squeeze": flag(k["squeeze"] - 0.5), "strength vs NIFTY": flag(k["rs"]),
            "NIFTY day": bins(k["nifty"], (-0.15 + 1e-9, 0.15), 3),
            "time": np.digitize(k["mins"].astype(float), (45.0, 135.0, 255.0, 315.0 + 1e-6)).astype(np.int8),
            "days to expiry": bins(np.where(k["dte"] < 0, np.nan, k["dte"]), (2.0, 4.0, 8.0), 4),
            "VIX": bins(k["vix"], (14.0, 18.0, 24.0), 4), "gap": bins(k["gap"], (-0.5 + 1e-9, 0.5), 3),
            "distance from fast line": bins(k["dist"], (0.5, 1.0), 3)}


def flips(frames: dict, tf: int, idx: np.ndarray, dirs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Did each Supertrend turn the trade's way on the last candle closed by then, on the owner's floor?"""
    fr, reader = frames[tf], frames[af.supertrend_timeframe(tf)]
    j = np.searchsorted(reader.close_at, fr.close_at[idx], "right") - 1
    good = j >= 1
    out = []
    for trend in (reader.st7, reader.st10):
        now, before = trend[np.maximum(j, 1)], trend[np.maximum(j, 1) - 1]
        with np.errstate(invalid="ignore"):
            out.append(np.where(good & (now != before) & (now == dirs), 1.0, 0.0))
    return out[0], out[1]


def line_view(fr: ec.Frame, kind: str, fast: int, slow: int) -> ec.Frame:
    closes = list(fr.c)
    return replace(fr, fast=np.array(af.average_line(kind, closes, fast), dtype=float), slow=np.array(af.average_line(kind, closes, slow), dtype=float))


def entries_of(fr: ec.Frame, starts: np.ndarray, side: int, every: np.ndarray, within: int) -> np.ndarray:
    """Candle ``within - 1`` after each cross, while no later cross has come: the idea that crossed within N candles."""
    if within == 1:
        return starts
    pos = np.searchsorted(every, starts, "right")
    following = np.where(pos < len(every), every[np.minimum(pos, len(every) - 1)], len(fr.c))
    at = starts + within - 1
    return at[(at < following) & (at < len(fr.c))]


def thin(idx: np.ndarray, most: int) -> np.ndarray:
    return idx if len(idx) <= most else idx[np.linspace(0, len(idx) - 1, most).astype(np.int64)]


def symbol_rows(bars: list, nifty: ec.Reference, table: study.DayTable, root: str, exit_minute: int, who: int) -> dict:
    """The search rows of one symbol, every cell. A stock cell keeps PER_SYMBOL_CELL evenly spaced rows; ``counts`` holds the totals."""
    base, facts = ec.build_base(bars), ec.build_days(bars)
    frames = {tf: ec.build_frame(bars, tf) for tf in TIMEFRAMES}
    is_index = who != 3
    out: dict[str, list] = defaultdict(list)
    counts: list[tuple[int, int, int]] = []
    for line, (kind, fast, slow) in enumerate(LINES):
        for t, tf in enumerate(TIMEFRAMES):
            view = line_view(frames[tf], kind, fast, slow)
            up, down = ec.crosses(view)
            every = np.sort(np.concatenate((up, down)))
            back, back_dirs = ec.pullbacks(view, up, down)
            for d_code, (side, starts) in enumerate(((1, up), (-1, down))):
                for e, entry in enumerate(ENTRIES):
                    if entry == "pullback":
                        idx = back[back_dirs == side]
                    else:
                        idx = entries_of(view, starts, side, every, int(entry.split()[1]))
                    in_plan = ec.clock(view.close_at[idx]) - facts.open_minute[np.searchsorted(facts.days, view.day[idx])] <= 315 \
                        if len(idx) else np.zeros(0, dtype=bool)
                    idx = idx[in_plan]
                    cell = cell_id(line, t, d_code, e, who)
                    counts.append((cell, len(idx), len(np.unique(view.day[idx])) if len(idx) else 0))
                    idx = idx if is_index else thin(idx, PER_SYMBOL_CELL)
                    if not len(idx):
                        continue
                    dirs = np.full(len(idx), side, dtype=np.int64)
                    done = ec.walk(base, view.close_at[idx], view.day[idx], view.atr[idx], dirs, tf, exit_minute)
                    good = done["valid"]
                    idx, dirs = idx[good], dirs[good]
                    if not len(idx):
                        continue
                    known = ec.features(frames, tf, idx, dirs, facts, nifty, {}, every, view=view)
                    known.update(table.columns(view.day[idx], root))
                    f7, f10 = flips(frames, tf, idx, dirs)
                    codes = row_codes(known, f7, f10, is_index)
                    for name in DIM_NAMES:
                        out[f"c{DIM_NAMES.index(name)}"].append(codes[name])
                    out["cell"].append(np.full(len(idx), cell, dtype=np.int32))
                    out["r"].append(done["r"][good].astype(np.float32))
                    out["hit2"].append(done["hit2"][good].astype(np.int8))
                    out["atr_pct"].append((view.atr[idx] / done["entry"][good] * 100).astype(np.float32))
                    out["day"].append(view.day[idx].astype(np.int32))
                    out["regime"].append(known["regime"].astype(np.int8))
    rows = {k: np.concatenate(v) for k, v in out.items()}
    rows["counts"] = np.array(counts, dtype=np.int64)
    return rows


def cell_id(line: int, t: int, d: int, e: int, who: int) -> int:
    return line + len(LINES) * (t + len(TIMEFRAMES) * (d + 2 * (e + len(ENTRIES) * who)))


def cell_parts(cell: int) -> dict:
    line, rest = cell % len(LINES), cell // len(LINES)
    t, rest = rest % len(TIMEFRAMES), rest // len(TIMEFRAMES)
    d, rest = rest % 2, rest // 2
    e, who = rest % len(ENTRIES), rest // len(ENTRIES)
    kind, fast, slow = LINES[line]
    return {"average": kind, "fast": fast, "slow": slow, "tf": TIMEFRAMES[t], "direction": "breakout" if d == 0 else "breakdown",
            "entry": ENTRIES[e], "who": WHO[who]}


def who_of(symbol: str, group: int) -> int:
    if group == 1:
        return 3
    return {INDEX_SPOT_NAMES[root]: i + 1 for i, root in enumerate(ROOTS)}.get(symbol, 0)


MIN_FREE_GB = 6.0        # owner's machine rule, 6 Nov 2026: a worker waits while the PC has less free
SPLIT_BATCHES = 12       # cells written per pass of the symbol files, so only a twelfth of the rows is in memory


def free_memory_gb() -> float:
    if os.name == "nt":
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                        ("total_page", ctypes.c_ulonglong), ("avail_page", ctypes.c_ulonglong), ("total_virtual", ctypes.c_ulonglong),
                        ("avail_virtual", ctypes.c_ulonglong), ("extended", ctypes.c_ulonglong)]
        status = Status()
        status.length = ctypes.sizeof(Status)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return status.avail / 2 ** 30
    with open("/proc/meminfo", encoding="ascii") as handle:
        for line in handle:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 2 ** 20
    return float("inf")


def wait_for_memory(minimum: float = MIN_FREE_GB, read=free_memory_gb, pause=None) -> None:
    """Back off between units of work while free memory is under the machine's floor."""
    import time
    while read() < minimum:
        (pause or time.sleep)(30)


def run_features(work: Path, shard: str | None) -> None:
    """Rows of each symbol to ``work/s/<symbol>.npz``. A killed run resumes."""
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
    nifty = ec.Reference(study.development_bars(nifty_all, development, holdout_from))
    exit_minute = sum(int(p) * m for p, m in zip(study.plan_window("")[2].split(":"), (60, 1)))
    target = work / "s"
    target.mkdir(parents=True, exist_ok=True)
    names = study.universe(cache, root)
    for k, (symbol, opt_root, group) in enumerate(study.shard_of(names, shard)):
        path = target / f"{file_name(symbol)}.npz"
        if path.exists():
            continue
        wait_for_memory()
        bars = study.development_bars(cache.bars("5minute", symbol), development, holdout_from)
        if len(bars) < 2000:
            continue
        rows = symbol_rows(bars, nifty, table, opt_root if group == 0 else study.REPRESENTATIVE_STOCK, exit_minute, who_of(symbol, group))
        temp = path.with_suffix(".tmp.npz")
        np.savez(temp, **rows)
        temp.replace(path)
        print(f"{k} {symbol}", flush=True)
    if not shard:
        (work / "s_meta.json").write_text(json.dumps({"windows": {"range": windows["range"], "holdout_from": holdout_from}}), encoding="utf-8")


def run_split_cells(work: Path) -> None:
    """All symbols' rows, one file per cell, sorted by day; totals per cell for the scale of trades per year. Batches of cells, so
    memory holds a part of the rows at a time; a written cell is not written again."""
    files = sorted((work / "s").glob("*.npz"))
    totals: Counter = Counter()
    for path in files:
        with np.load(path) as held:
            for cell, n, _ in held["counts"]:
                totals[int(cell)] += int(n)
    target = work / "cells"
    target.mkdir(parents=True, exist_ok=True)
    written = rows_written = 0
    for batch in range(SPLIT_BATCHES):
        parts: dict[str, list] = defaultdict(list)
        for path in files:
            with np.load(path) as held:
                cell = held["cell"]
                keep = cell % SPLIT_BATCHES == batch
                for name in held.files:
                    if name != "counts":
                        parts[name].append(held[name][keep])
        rows = {k: np.concatenate(v) for k, v in parts.items()}
        del parts
        order = np.lexsort((rows["day"], rows["cell"]))
        rows = {k: v[order] for k, v in rows.items()}
        cells, first = np.unique(rows["cell"], return_index=True)
        ends = np.append(first[1:], len(rows["cell"]))
        for cell, a, b in zip(cells, first, ends):
            np.savez(target / f"{cell}.npz", **{k: v[a:b] for k, v in rows.items() if k != "cell"})
        written += len(cells)
        rows_written += len(rows["cell"])
        del rows
    (work / "cell_totals.json").write_text(json.dumps({str(k): v for k, v in totals.items()}), encoding="utf-8")
    print(f"{written} cells, {rows_written} rows", flush=True)


# Reading the measured table (T-3132, % of premium per side) on replay bars, which have no contract: what crossing the spread twice costs as a move
# of the underlying, on the same yardstick as FRICTION_ASSUMED (premium about 2 % of spot, delta 0.5: 2 sides x 2 % / 0.5 = 0.08 x the side's %). The premium
# only picks the table's band: about 2 % of each class's spot level, Nov 2026. MODELLED. Time of day is read at the middle of each search window.
SPOT_PCT_PER_PREMIUM_PCT = 0.08
CLASS_PREMIUM = {"STOCK": 35.0, "NIFTY": 500.0, "BANKNIFTY": 1150.0, "FINNIFTY": 520.0, "MIDCPNIFTY": 260.0, "NIFTYNXT50": 1350.0,
                 "SENSEX": 1650.0, "BANKEX": 1250.0}
# the other indexes the replay holds: the NSE ones with a premium above (T-3348: an index root added to kite_names without
# replay bars or a premium here, NIFTYFPI, is not a class of this search)
WHO_CLASSES = {"STOCK": ("STOCK",), **{root: (root,) for root in ROOTS},
               "OTHER INDEX": tuple(r for r in INDEX_SPOT_NAMES if r in CLASS_PREMIUM and r not in ROOTS and r not in INDEX_EXCHANGE)}
TIME_MIDDLES = {"first 45 min": 30, "10:00-11:30": 90, "11:30-13:30": 195, "13:30-14:30": 285}     # minutes after the open


def class_side_pct(cls: str, time_label: str, measured: dict, stat: str = "mean") -> tuple[float, float]:
    """(one side's cost, its p90), % of premium: the table's mean half-spread (``stat`` median: the middle one, a what-if), plus the owner's measured market-order excess on an index where the table charges it."""
    from datetime import timedelta
    import option_charges
    at = ec.shared.session.fetch_start(date(2026, 11, 2)) + timedelta(minutes=TIME_MIDDLES.get(time_label, TIME_MIDDLES["13:30-14:30"]))
    cell = option_charges.friction_for(cls, CLASS_PREMIUM[cls], at=at, table=measured)
    excess = measured["execution_excess"]
    extra = excess["groups"]["INDEX|MARKET"]["excess_mean"] if cls != "STOCK" and "INDEX|MARKET" in excess["charged"] else 0.0
    return (cell["median"] if stat == "median" else cell["pct"]) + extra, cell["p90"] + extra


def measured_rows(measured: dict) -> dict:
    """The T-3132 table as this search's rows: one row per who and time of day, an equal mean over a group's classes."""
    rows = []
    for who, classes in WHO_CLASSES.items():
        for label in TIME_MIDDLES:
            sides = [class_side_pct(cls, label, measured) for cls in classes]
            mean, p90 = (float(np.mean([s[i] for s in sides])) for i in (0, 1))
            rows.append({"who": who, "moneyness": "*", "time": label, "premium": "*", "spot_pct": round(mean * SPOT_PCT_PER_PREMIUM_PCT, 4),
                         "stress_spot_pct": round(max(p90 - mean, 0.0) * SPOT_PCT_PER_PREMIUM_PCT, 4)})
        rows.append({**rows[-1], "time": "*"})          # after the last window: the last window's cost
    return {"label": "MEASURED", "table": measured["version"], "source": measured["label"], "rows": rows}


def load_friction(path: Path | None) -> dict:
    if not path:
        return FRICTION_ASSUMED
    raw = json.loads(path.read_text(encoding="utf-8"))
    return measured_rows(raw) if str(raw.get("schema", "")).startswith("friction_table/") else raw


def friction_of(table: dict, who: str, time_code: np.ndarray, field: str = "spot_pct") -> np.ndarray:
    """The friction in % of spot per row: the first table row matching who (the group by name, or stock / index) and time of day."""
    kind = "stock" if who == "STOCK" else "index"
    labels = list(DIMS["time"]["options"])[1:]
    per_code = []
    for code in range(DIMS["time"]["codes"]):
        label = labels[code] if code < len(labels) else None
        row = next(r for r in table["rows"] if r["who"] in (who, kind, "*") and r["time"] in (label, "*"))
        per_code.append(row[field])
    return np.array(per_code, dtype=float)[time_code]


def net_rows(held: dict, who: str, table: dict) -> np.ndarray:
    """Net R of each row under the friction table. Nothing else depends on friction."""
    cost = friction_of(table, who, held[f"c{DIM_NAMES.index('time')}"])
    return np.asarray(held["r"], dtype=float) - cost / np.asarray(held["atr_pct"], dtype=float)


def fold_of_years(day: np.ndarray) -> np.ndarray:
    years = np.array([ec.from_day(int(d)).year for d in np.unique(day)])
    uniq, inv = np.unique(day, return_inverse=True)
    return (years[inv] - YEARS[0]).astype(np.int32)


def canonical_pattern(dims: tuple[int, ...], n_dims: int) -> np.ndarray:
    """Pattern over dims (on or off), True only where this table is the first holding that set of active dims, so a combination
    is read in exactly one table."""
    out = np.zeros((2,) * len(dims), dtype=bool)
    for pattern in np.ndindex(*out.shape):
        active = [d for d, on in zip(dims, pattern) if on]
        rest = [d for d in range(n_dims) if d not in active][:len(dims) - len(active)]
        out[pattern] = tuple(sorted(active + rest)) == tuple(dims)
    return out


def table_code(codes: list[np.ndarray], fold: np.ndarray, n_folds: int, dims: tuple[int, ...], matrices) -> tuple[np.ndarray, tuple[int, ...]]:
    """The one number per row that a table counts on, and the raw shape: folds, then the code sizes of dims[-1] .. dims[0]."""
    sizes = [matrices[d].shape[1] for d in dims]
    code = np.zeros(len(fold), dtype=np.int64)
    scale = 1
    for d, size in zip(dims, sizes):
        code += codes[d].astype(np.int64) * scale
        scale *= size
    return code + fold.astype(np.int64) * scale, (n_folds, *sizes[::-1])


def contract(code: np.ndarray, shape: tuple[int, ...], dims: tuple[int, ...], matrices, weights=None) -> np.ndarray:
    """folds x options[dims[-1]] x ... x options[dims[0]]: rows (or the sum of ``weights``) of each combination, one pass over the rows."""
    tensor = np.bincount(code, weights=weights, minlength=int(np.prod(shape))).reshape(shape)
    for position, d in zip(range(len(dims)), reversed(dims)):
        tensor = np.moveaxis(np.tensordot(matrices[d], tensor, axes=(1, position + 1)), 0, position + 1)
    return tensor


def table_counts(codes: list[np.ndarray], fold: np.ndarray, n_folds: int, dims: tuple[int, ...], matrices, weights=None) -> np.ndarray:
    code, shape = table_code(codes, fold, n_folds, dims, matrices)
    return contract(code, shape, dims, matrices, weights)


def walk_forward(sums: np.ndarray, counts: np.ndarray, train_masks: list[np.ndarray], test_masks: list[np.ndarray], min_train: int,
                 min_test: int, min_splits: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(score, oos trades, splits chosen) per combination, over its folds on axis 0. Score: pooled net R of the test windows where the
    earlier window chose it; NaN when not chosen in ``min_splits`` splits."""
    oos_sum = oos_n = chosen = 0
    for train, test in zip(train_masks, test_masks):
        tn, ts = counts[train].sum(axis=0), sums[train].sum(axis=0)
        xn, xs = counts[test].sum(axis=0), sums[test].sum(axis=0)
        with np.errstate(invalid="ignore", divide="ignore"):
            pick = (tn >= min_train) & (xn >= min_test) & (ts > 0)
        oos_sum = oos_sum + np.where(pick, xs, 0.0)
        oos_n = oos_n + np.where(pick, xn, 0.0)
        chosen = chosen + pick.astype(np.int32)
    with np.errstate(invalid="ignore", divide="ignore"):
        score = np.where(chosen >= min_splits, oos_sum / np.maximum(oos_n, 1), np.nan)
    return score, oos_n, chosen


def search_cell(codes: list[np.ndarray], y: np.ndarray, fold: np.ndarray, day: np.ndarray, n_folds: int, train_masks, test_masks, min_train: int,
                min_test: int, min_splits: int, shuffles: int, seed: int, max_filters: int = MAX_FILTERS, top: int = TOP_PER_CELL) -> dict:
    """The real search of one cell and its shuffled repeats. Rows must be sorted by day. Each table's combinations that can be judged are
    fixed from the counts once; a shuffle then only re-adds the outcomes over them."""
    matrices = [option_matrix(d) for d in DIM_NAMES]
    n_dims = len(matrices)
    rng = np.random.default_rng(seed)
    train_matrix, test_matrix = np.array(train_masks, dtype=float), np.array(test_masks, dtype=float)
    tables = []
    for dims in combinations(range(n_dims), max_filters):
        code, shape = table_code(codes, fold, n_folds, dims, matrices)
        counts = contract(code, shape, dims, matrices).astype(np.float64)
        pattern = canonical_pattern(dims, n_dims)
        options = counts.shape[1:]
        keep = np.zeros(options, dtype=bool)
        for index in np.ndindex(*options):
            keep[index] = pattern[tuple(int(i > 0) for i in index[::-1])]
        kept_counts = counts[(slice(None), keep)]                   # folds x kept combinations
        train_n, test_n = train_matrix @ kept_counts, test_matrix @ kept_counts
        can = (train_n >= min_train) & (test_n >= min_test)         # splits x kept
        worth = can.sum(axis=0) >= min_splits
        tried_here = int(can.any(axis=0).sum())
        if not worth.any():
            if tried_here:
                tables.append((dims, None, None, None, None, None, tried_here))
            continue
        where = np.array(np.nonzero(keep)).T[worth]
        mask = np.zeros(options, dtype=bool)
        mask[tuple(where.T)] = True
        rows = where.shape[0]
        order = np.nonzero(mask.ravel())[0]
        tables.append((dims, code.astype(np.int32), shape, (can[:, worth], test_n[:, worth]), mask, (where, order, rows), tried_here))
    tried = sum(t[6] for t in tables)
    active = [t for t in tables if t[1] is not None]

    def scores(table, values: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        dims, code, shape, (can, test_n), mask, _, _ = table
        sums = contract(code, shape, dims, matrices, values)[(slice(None), mask)]
        picked = can & ((train_matrix @ sums) > 0)
        chosen = picked.sum(axis=0)
        oos_n = (picked * test_n).sum(axis=0)
        with np.errstate(invalid="ignore", divide="ignore"):
            score = np.where(chosen >= min_splits, (picked * (test_matrix @ sums)).sum(axis=0) / np.maximum(oos_n, 1), np.nan)
        return score, oos_n, chosen

    best_real = float("-inf")
    found: list[tuple] = []
    for table in active:
        score, oos_n, chosen = scores(table, y)
        good = np.nonzero(np.isfinite(score))[0]
        if len(good):
            best_real = max(best_real, float(score[good].max()))
            where = table[5][0]
            # ``mask`` lists its combinations in array order, the same order as ``where`` sorted
            in_order = where[np.lexsort(where.T[::-1])]
            for i in good:
                found.append((float(score[i]), table[0], tuple(int(v) for v in in_order[i]), int(oos_n[i]), int(chosen[i])))
    found.sort(key=lambda x: -x[0])
    found = found[:top]
    luck = np.full(shuffles, np.nan)
    if active:
        n = len(y)
        for s in range(shuffles):
            ys = y[np.lexsort((rng.random(n), day))]
            best = float("-inf")
            for table in active:
                score = scores(table, ys)[0]
                if np.isfinite(score).any():
                    best = max(best, float(np.nanmax(score)))
            luck[s] = best if np.isfinite(best) else np.nan
    return {"tried": tried, "best": best_real if np.isfinite(best_real) else None, "found": found, "luck": luck}


def split_masks(splits=SPLITS) -> tuple[list[np.ndarray], list[np.ndarray]]:
    years = np.array(YEARS)
    return [np.isin(years, s[0]) for s in splits], [np.isin(years, s[1]) for s in splits]


def run_search(work: Path, shard: str | None, shuffles: int, max_filters: int, friction: Path | None = None) -> None:
    """Every cell of this shard; one result file per cell, so a stop loses at most one cell."""
    table = load_friction(friction)
    out_dir = work / f"r{shuffles}_{max_filters}_{table['label']}"
    out_dir.mkdir(parents=True, exist_ok=True)
    cells = sorted((work / "cells").glob("*.npz"), key=lambda p: int(p.stem))
    train_masks, test_masks = split_masks()
    for path in study.shard_of(cells, shard):
        target = out_dir / f"{path.stem}.json"
        if target.exists():
            continue
        wait_for_memory()
        with np.load(path) as held:
            codes = [held[f"c{i}"] for i in range(len(DIM_NAMES))]
            y = net_rows(held, cell_parts(int(path.stem))["who"], table)
            day = held["day"]
        got = search_cell(codes, y, fold_of_years(day), day, len(YEARS), train_masks, test_masks, MIN_TRAIN, MIN_TEST, MIN_SPLITS, shuffles,
                          seed=int(path.stem), max_filters=max_filters)
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps({"tried": got["tried"], "best": got["best"], "found": got["found"], "luck": [None if np.isnan(v) else v for v in got["luck"]],
                                    "rows": len(y)}), encoding="utf-8")
        temp.replace(target)
        print(path.stem, len(y), flush=True)


def describe(dims: tuple[int, ...], index: tuple[int, ...]) -> dict[str, str]:
    """{dimension: option} of the filters on. ``index`` is in table order: the last dim first."""
    out = {}
    for d, i in zip(reversed(dims), index):
        name = DIM_NAMES[d]
        if i:
            out[name] = list(DIMS[name]["options"])[i]
    return out


def filter_mask(codes: dict[str, np.ndarray], filters: dict[str, str]) -> np.ndarray:
    n = len(next(iter(codes.values())))
    mask = np.ones(n, dtype=bool)
    for name, option in filters.items():
        passes = option_matrix(name)[list(DIMS[name]["options"]).index(option)]
        mask &= passes[codes[name]].astype(bool)
    return mask


WHO_KINDS = {"STOCK": "stock", "OTHER INDEX": "other_index", "INDEX": "index"}


def preset(parts: dict, filters: dict[str, str]) -> tuple[dict, list[str]]:
    """The Test a setup config of a candidate, and the filters the engine cannot express yet."""
    within = int(parts["entry"].split()[1]) if parts["entry"] != "pullback" else 1
    config: dict = {"timeframe_minutes": parts["tf"], "ema": {"average": parts["average"], "fast": parts["fast"], "slow": parts["slow"], "cross_within_bars": within},
                    "volume": {"enabled": False}, "supertrend": {"require_green": False},
                    "extras": {"direction": {"enabled": True, "side": parts["direction"]},
                               "who": {"enabled": True, "kind": WHO_KINDS.get(parts["who"], parts["who"])}}}
    missing = [] if parts["entry"] != "pullback" else ["pullback entry"]
    for name, option in filters.items():
        if name == "volume":
            config["volume"] = {"enabled": True, "min_ratio": float(option[2:-1])}
        elif name == "supertrend":
            which = {"7,3": [[7, 3]], "10,3": [[10, 3]], "both": [[7, 3], [10, 3]]}[option.split()[0]]
            config["supertrend"] = {"settings": which, "require_green": True, "require_flip": option.endswith("flipped"), "flip_within_bars": 1, "flip_scope": "all"}
        elif name == "adx":   # T-3125: the engine reads ADX rising too (3 candles, as ``adx_slope``)
            config["extras"]["adx"] = {"enabled": True, "min": 0.0 if option == "rising" else float(option.split()[0][2:]), "rising": option.endswith("rising")}
        elif name == "days to expiry":
            low, _, high = option.rstrip("+").partition("-")
            config["extras"]["days_to_expiry"] = {"enabled": True, "min": int(low), "max": int(high) if high else af.RANGES["extras.days_to_expiry.max"][2]}
        elif name == "gap":
            config["extras"]["gap"] = {"enabled": True, "side": option}
        elif name == "NIFTY day":   # bins above: +-0.15 % since the open, no last-hour rule
            config["extras"]["nifty_day"] = {"enabled": True, "side": option, "since_open_pct": 0.15, "m60_against_max_pct": af.RANGES["extras.nifty_day.m60_against_max_pct"][2]}
        elif name == "strength vs NIFTY":
            config["extras"]["strength"] = {"enabled": True}
        elif name == "vwap":
            config["extras"]["vwap"] = {"enabled": True}
        elif name == "rsi":
            low, high = option.split("-")
            config["extras"]["rsi"] = {"enabled": True, "min": float(low), "max": float(high)}
        elif name == "1h EMA" and parts["tf"] < 60:
            config["extras"]["higher_timeframe"] = {"enabled": True, "minutes": 60, "ema": 20}
        elif name == "time":
            windows = {"first 45 min": (0, 45), "10:00-11:30": (45, 135), "11:30-13:30": (135, 255), "13:30-14:30": (255, 315)}[option]
            config["extras"]["time_window"] = {"enabled": True, "from_minutes_after_open": windows[0], "to_minutes_after_open": windows[1]}
        else:
            missing.append(f"{name} {option}")
    return af.validate_config(config), missing


def candidate_line(parts: dict, filters: dict[str, str], held: dict, totals: dict, cell: int, score: float, oos_n: int, chosen: int, table: dict) -> dict:
    """Everything the report shows of one combination, from its rows."""
    codes = {name: held[f"c{i}"] for i, name in enumerate(DIM_NAMES)}
    mask = filter_mask(codes, filters)
    y, r = net_rows(held, parts["who"], table), held["r"].astype(np.float64)
    day = held["day"]
    years = np.array([ec.from_day(int(d)).year for d in day])
    stress = friction_of(table, parts["who"], held[f"c{DIM_NAMES.index('time')}"], "stress_spot_pct") / held["atr_pct"]
    line = ec.win_line(y[mask], day[mask], draws=500)
    per_year = {str(a): round(float(y[mask & (years == a)].mean()), 3) for a in YEARS if (mask & (years == a)).sum() >= 10}
    regime = {name: round(float(y[mask & (held["regime"] == code)].mean()), 3) for name, code in ec.REGIME_CODES.items() if (mask & (held["regime"] == code)).sum() >= 20}
    in_test = np.isin(years, [a for s in SPLITS for a in s[1]])
    scale = totals.get(str(cell), len(y)) / max(len(y), 1)
    config, missing = preset(parts, filters)
    return {**parts, "filters": filters, "oos_net_r": round(score, 3), "oos_trades": oos_n, "splits_chosen": chosen, "trades": line.get("n"),
            "win_pct": line.get("win_pct"), "avg_win": line.get("avg_win"), "avg_loss": line.get("avg_loss"), "net_r_all": line.get("net_r"), "net_ci": line.get("net_ci"),
            "gross_r": round(float(r[mask].mean()), 3) if mask.any() else None, "net_r_stress": round(float((y - stress)[mask].mean()), 3) if mask.any() else None,
            "oos_net_stress": round(float((y - stress)[mask & in_test].mean()), 3) if (mask & in_test).any() else None,
            "trades_per_year": round(int(mask.sum()) * scale / 7.5), "sampled": scale > 1.001, "per_year": per_year, "worst_year": min(per_year.values()) if per_year else None,
            "positive_years": sum(v > 0 for v in per_year.values()), "regime": regime, "preset": config, "not_in_engine": missing}


def run_report(work: Path, shuffles: int, max_filters: int, out: Path, txt: Path, summary: Path | None, record: bool, friction: Path | None = None) -> None:
    table = load_friction(friction)
    results = work / f"r{shuffles}_{max_filters}_{table['label']}"
    totals = json.loads((work / "cell_totals.json").read_text(encoding="utf-8"))
    by_part: dict[tuple, list] = defaultdict(list)
    luck: dict[tuple, list] = defaultdict(list)
    tried = cells_done = rows = 0
    for path in results.glob("*.json"):
        got = json.loads(path.read_text(encoding="utf-8"))
        cell = int(path.stem)
        parts = cell_parts(cell)
        key = (parts["direction"], parts["who"])
        tried += got["tried"]
        rows += got["rows"]
        cells_done += 1
        luck[key].append([np.nan if v is None else v for v in got["luck"]])
        by_part[key] += [(score, cell, dims, index, n, chosen) for score, dims, index, n, chosen in got["found"]]
    report: dict = {"label": LABEL, "friction": table, "cells": cells_done, "rows": rows, "tried_combinations": tried, "grid_per_cell": grid_size(max_filters), "full_product_per_cell": full_product(),
                    "max_filters": max_filters, "shuffles": shuffles, "min_train": MIN_TRAIN, "min_test": MIN_TEST, "min_splits": MIN_SPLITS, "splits": SPLITS, "partitions": {}}
    filter_use: dict[str, Counter] = defaultdict(Counter)
    for key in sorted(by_part):
        name = f"{key[0]} {key[1]}"
        matrix = np.array(luck[key], dtype=float)
        best_luck = np.nanmax(matrix, axis=0) if matrix.size and shuffles else np.array([])
        ranked = sorted(by_part[key], key=lambda x: -x[0])[:20]
        lines = []
        for score, cell, dims, index, n, chosen in ranked:
            with np.load(work / "cells" / f"{cell}.npz") as held:
                line = candidate_line(cell_parts(cell), describe(tuple(dims), tuple(index)), {k: held[k] for k in held.files}, totals, cell, score, n, chosen, table)
            line["beats_luck_share"] = round(float((best_luck < score).mean()), 3) if best_luck.size else None
            lines.append(line)
            for f, option in line["filters"].items():
                filter_use[name][f"{f} {option}"] += 1
        report["partitions"][name] = {"top": lines, "luck_best_median": round(float(np.nanmedian(best_luck)), 3) if best_luck.size else None,
                                      "luck_best_95": round(float(np.nanquantile(best_luck, 0.95)), 3) if best_luck.size else None,
                                      "luck_best_max": round(float(np.nanmax(best_luck)), 3) if best_luck.size else None,
                                      "real_best": round(float(ranked[0][0]), 3) if ranked else None,
                                      "beats_luck_95": bool(ranked and best_luck.size and ranked[0][0] > np.nanquantile(best_luck, 0.95)), "filters_in_top": dict(filter_use[name].most_common())}
    ideas_file = work / "ideas_search.json"
    if ideas_file.exists():
        report["layer_a"] = json.loads(ideas_file.read_text(encoding="utf-8"))
    check_file = work / "ideas_check.json"
    if check_file.exists():
        report["candidates_on_real_premiums"] = json.loads(check_file.read_text(encoding="utf-8"))
    out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    txt.write_text(text_of(report, summary), encoding="utf-8")
    if record:
        write_record(report)
    print(f"wrote {out}; tried {tried}")


def write_record(report: dict) -> None:
    """One row for the whole search, in its own file, never in the study register (T-3123)."""
    from backtest import trial_ledger
    path = Path(trial_ledger.__file__).resolve().parent / "research_searches.jsonl"
    trial_ledger.append_jsonl(path, [{"ticket": "T-3121", "study": "backtest.tools.setup_search", "exploratory": True, "evaluated_at": "2026-11-06",
                                      "layer_b_combinations_tried": report["tried_combinations"], "layer_a_combinations_tried": (report.get("layer_a") or {}).get("tried"),
                                      "shuffles": report["shuffles"], "note": "any candidate promoted later carries this total"}])


def _r(v) -> str:
    return "-" if v is None else f"{v:+.3f}"


def _line(c: dict) -> str:
    what = f"{c['average']} {c['fast']}/{c['slow']} {c['tf']}m {c['entry']}" + "".join(f" | {k} {v}" for k, v in c["filters"].items())
    return (f"  {_r(c['oos_net_r'])} oos ({c['oos_trades']} in {c['splits_chosen']} splits), stress {_r(c['oos_net_stress'])}, win {c['win_pct']} %, avg win {_r(c['avg_win'])}, avg loss {_r(c['avg_loss'])}, "
            f"all years {_r(c['net_r_all'])} {c['net_ci']}, {c['trades_per_year']} a year{' (scaled)' if c['sampled'] else ''}, worst year {_r(c['worst_year'])}, {c['positive_years']}/{len(c['per_year'])} years up, "
            f"regimes {c['regime']}, better than luck in {c['beats_luck_share']} of shuffles: {what}")


def text_of(report: dict, summary: Path | None) -> str:
    lines = [summary.read_text(encoding="utf-8").rstrip(), ""] if summary and summary.exists() else []
    lines += [report["label"], f"Every net R and stress figure in Layer B rests on the friction table labelled {report['friction']['label']}: {report['friction']['rows']}", f"Layer B: {report['cells']} cells, {report['rows']} rows, {report['tried_combinations']} combinations with enough trades to judge; grid {report['grid_per_cell']} per cell at most {report['max_filters']} filters (full product {report['full_product_per_cell']} per cell). "
              f"{report['shuffles']} shuffled repeats. Minimum: {report['min_train']} trades to choose, {report['min_test']} to score, chosen in {report['min_splits']} of {len(report['splits'])} splits.", ""]
    for name, part in report["partitions"].items():
        lines += [f"== {name}: best {part['real_best']}; by luck alone the best reaches median {part['luck_best_median']}, 95 % {part['luck_best_95']}, most {part['luck_best_max']}; beats luck: {part['beats_luck_95']}"]
        lines += [_line(c) for c in part["top"]]
        lines += [f"  Filters in the top: {part['filters_in_top']}", ""]
    layer_a = report.get("layer_a")
    if layer_a:
        lines += ["== LAYER A, real premiums, earlier half of the sessions chooses, later half scores", json.dumps({k: v for k, v in layer_a.items() if k != "top"})]
        lines += ["  " + json.dumps(c) for c in layer_a.get("top", [])]
    if report.get("candidates_on_real_premiums"):
        lines += ["", "== EVERY TOP CANDIDATE ON THE RECORDED IDEAS, real premiums, never blended with the above; an index candidate is read on all index ideas"]
        for c in report["candidates_on_real_premiums"]:
            k = c["check"]
            lines.append(f"  {c['partition']} #{c['rank']} {c['average']} {c['fast']}/{c['slow']} {c['tf']}m {c['entry']} {c['filters']}: n {k.get('n')}, win {k.get('win_pct')} %, net R {_r(k.get('net_r'))} {k.get('net_ci')}, Rs {k.get('rs_total')}, stress {_r(k.get('stress_r_assumed'))} (ASSUMED), {k['verdict']}")
    return "\n".join(lines) + "\n"


def candidate_key(c: dict) -> tuple | None:
    """Layer A's cell of a Layer B candidate; None when it cannot be checked there (a pullback entry)."""
    if c["entry"] == "pullback":
        return None
    return (LINES.index((c["average"], c["fast"], c["slow"])), TIMEFRAMES.index(c["tf"]), 0 if c["direction"] == "breakout" else 1,
            ENTRIES.index(c["entry"]), 3 if c["who"] == "STOCK" else 1)


def check_line(picked: list[dict], mask: np.ndarray) -> dict:
    """A candidate on the recorded ideas it would have let through: real net R, assumed spread stress, enough to say how small the sample is."""
    rows = [r for r, keep in zip(picked, mask) if keep]
    y = np.array([r["recorded"]["net_r"] for r in rows], dtype=float)
    day = np.array([ec.to_day(date.fromisoformat(r["session"])) for r in rows], dtype=np.int64)
    stress = [r["recorded"]["st_r"] for r in rows if r["recorded"].get("st_r") is not None]
    return {**ec.win_line(y, day, draws=500), "rs_total": round(sum(r["recorded"]["net_rs"] for r in rows)), "stress_r_assumed": round(float(np.mean(stress)), 3) if stress else None,
            "verdict": "too few to read" if len(y) < A_MIN_TEST else "see the figures"}


def run_ideas(data: Path, work: Path, shuffles: int, candidates: Path | None = None) -> None:
    """Layer A rows and the same search: priced option ideas, real net R, cross within 1, 2, 3, 5 candles. With ``candidates`` (a search
    report): no search, each candidate is read against the same rows and written to ``ideas_check.json``."""
    wanted: dict[tuple, list] = defaultdict(list)
    checks: list[dict] = []
    if candidates:
        for name, part in json.loads(candidates.read_text(encoding="utf-8"))["partitions"].items():
            for rank, c in enumerate(part["top"]):
                line = {"partition": name, "rank": rank + 1, "average": c["average"], "fast": c["fast"], "slow": c["slow"], "tf": c["tf"], "entry": c["entry"],
                        "filters": c["filters"], "check": {"verdict": "pullback entry: not checkable on recorded ideas"}}
                checks.append(line)
                key = candidate_key(c)
                if key is not None:
                    line["check"] = {"n": 0, "verdict": "too few to read"}
                    wanted[key].append(line)
    from backtest.tools import alert_filter_lab as lab
    from backtest.core import data_root, engine, load_config
    from backtest.core.data import Cache
    config = load_config()
    cache = Cache(data_root(config), config)
    ctx = engine.Context(config, cache)
    table = study.DayTable(ctx, engine.regime_labeller(ctx), cache.daily(config["fetch"]["vix_symbol"]))
    sessions = lab.idea_sessions(data, study.A_FROM, study.A_TO)
    bars = lab.RecordedBars(data, sessions)
    rows = [r for r in lab.load_ideas(data, study.A_FROM, study.A_TO, bars) if r["kind"] == "OPTION" and r["recorded"]]
    card = lab.card_facts(data, study.A_FROM, study.A_TO)
    nifty = ec.Reference(bars.underlying("NIFTY"))
    half = set(sessions[:len(sessions) // 2])
    frames_of: dict = {}
    facts_of: dict = {}
    cells: dict[tuple, list] = defaultdict(list)
    for r in rows:
        at = r["entry_at"] or r["card_at"]
        held = bars.underlying(r["symbol"])
        if at is None or len(held) < 200:
            continue
        if r["symbol"] not in frames_of:
            frames_of[r["symbol"]] = {tf: ec.build_frame(held, tf) for tf in TIMEFRAMES}
            facts_of[r["symbol"]] = ({}, ec.build_days(held))
        frames = frames_of[r["symbol"]]
        views, facts = facts_of[r["symbol"]]
        minute = int(at.timestamp()) // 60
        for line, (kind, fast, slow) in enumerate(LINES):
            for t, tf in enumerate(TIMEFRAMES):
                if (line, tf) not in views:
                    v = line_view(frames[tf], kind, fast, slow)
                    up, down = ec.crosses(v)
                    views[(line, tf)] = (v, up, down, np.sort(np.concatenate((up, down))))
                v, up, down, every = views[(line, tf)]
                d = r["direction"]
                i = int(np.searchsorted(v.close_at, minute, "right")) - 1
                if i < 1 or not d * (v.fast[i] - v.slow[i]) > 0:
                    continue
                mine = up if d > 0 else down
                pos = int(np.searchsorted(mine, i, "right")) - 1
                if pos < 0:
                    continue
                since = i - int(mine[pos])
                for e, within in enumerate((1, 2, 3, 5)):
                    if since < within:
                        cells[(line, t, 0 if d > 0 else 1, e, 1 if r["is_index"] else 3)].append((r, i))
    train, test = [np.array([True, False])], [np.array([False, True])]
    total_tried = 0
    found_all = []
    luck_by_key: dict = defaultdict(list)
    for key, picked in cells.items():
        line, t, d_code, e, who = key
        if candidates and key not in wanted:
            continue
        if not candidates and len(picked) < 2 * A_MIN_TEST:
            continue
        tf = TIMEFRAMES[t]
        columns: dict[str, list] = defaultdict(list)
        y, day, fold = [], [], []
        for r, i in sorted(picked, key=lambda p: p[0]["session"]):
            frames = frames_of[r["symbol"]]
            views, facts = facts_of[r["symbol"]]
            v, up, down, every = views[(line, tf)]
            idx, dirs = np.array([i]), np.array([r["direction"]])
            known = ec.features(frames, tf, idx, dirs, facts, nifty, {}, every, view=v)
            known.update(table.columns(v.day[idx], study.REPRESENTATIVE_STOCK))
            expiry = card["expiry"].get(r["id"])
            known["dte"] = np.array([float((date.fromisoformat(expiry) - date.fromisoformat(r["session"])).days) if expiry else -1.0])
            f7, f10 = flips(frames, tf, idx, dirs)
            for name, value in row_codes(known, f7, f10, r["is_index"]).items():
                columns[name].append(value[0])
            y.append(r["recorded"]["net_r"])
            day.append(ec.to_day(date.fromisoformat(r["session"])))
            fold.append(0 if r["session"] in half else 1)
        codes = [np.array(columns[n], dtype=np.int8) for n in DIM_NAMES]
        if candidates:
            ordered = [r for r, _ in sorted(picked, key=lambda p: p[0]["session"])]
            by_name = dict(zip(DIM_NAMES, codes))
            for one in wanted[key]:
                one["check"] = check_line(ordered, filter_mask(by_name, one["filters"]))
            continue
        got = search_cell(codes, np.array(y, dtype=np.float64), np.array(fold, dtype=np.int32), np.array(day), 2, train, test, A_MIN_TRAIN, A_MIN_TEST, 1, shuffles,
                          seed=hash(key) % 2 ** 31, max_filters=2, top=5)
        total_tried += got["tried"]
        parts = cell_parts(cell_id(line, t, d_code, e, who))
        parts["who"] = "INDEX" if who == 1 else "STOCK"
        for score, dims, index, n, chosen in got["found"]:
            found_all.append({**parts, "filters": describe(dims, index), "later_half_net_r": round(score, 3), "later_half_ideas": n})
        luck_by_key[(parts["direction"], parts["who"])].append(got["luck"])
    if candidates:
        (work / "ideas_check.json").write_text(json.dumps(checks, indent=1, default=str), encoding="utf-8")
        return
    out = {"label": "LAYER A: real recorded premiums, 1,220 priced ideas in 16 sessions, NIFTY up about 10 %. Chosen on the earlier half, scored on the later. At most 2 filters: more falls below the minimum.",
           "tried": total_tried, "shuffles": shuffles, "min_per_half": A_MIN_TEST, "partitions": {}, "top": []}
    found_all.sort(key=lambda c: -c["later_half_net_r"])
    for key, matrix in luck_by_key.items():
        best = np.nanmax(np.array(matrix, dtype=float), axis=0) if shuffles else np.array([])
        mine = [c for c in found_all if (c["direction"], c["who"]) == key]
        out["partitions"][f"{key[0]} {key[1]}"] = {"real_best": mine[0]["later_half_net_r"] if mine else None, "luck_best_median": round(float(np.nanmedian(best)), 3) if best.size else None,
                                                   "luck_best_95": round(float(np.nanquantile(best, 0.95)), 3) if best.size else None}
    out["top"] = found_all[:40]
    (work / "ideas_search.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for flag in ("--features", "--split-cells", "--search", "--ideas", "--report", "--record"):
        parser.add_argument(flag, action="store_true")
    parser.add_argument("--data", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--shard")
    parser.add_argument("--shuffles", type=int, default=N_SHUFFLES)
    parser.add_argument("--max-filters", type=int, default=MAX_FILTERS)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--txt", type=Path)
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--candidates", type=Path, help="with --ideas: check a search report's candidates, no search")
    parser.add_argument("--friction", type=Path, help="a measured friction table, same shape as FRICTION_ASSUMED")
    args = parser.parse_args(argv)
    args.work.mkdir(parents=True, exist_ok=True)
    if args.data:
        os.environ["MIA_BACKTEST_DATA_DIR"] = str(args.data / "replay-data" / "data")
    if args.features:
        run_features(args.work, args.shard)
    elif args.split_cells:
        run_split_cells(args.work)
    elif args.search:
        run_search(args.work, args.shard, args.shuffles, args.max_filters, args.friction)
    elif args.ideas:
        run_ideas(args.data, args.work, args.shuffles, args.candidates)
    elif args.report:
        run_report(args.work, args.shuffles, args.max_filters, args.out, args.txt, args.summary, args.record, args.friction)
    print("done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
