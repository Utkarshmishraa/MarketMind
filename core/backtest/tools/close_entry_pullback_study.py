"""T-3212: one pre-registered rule, facts read at 15:15 and a call bought before the close. RESEARCH ONLY, paper, not advice: no Kite call, read-only on an
after-close copy, nothing here changes a live rule, card or setting.

The contract is ``backtest/studies/t3212_close_entry_pullback_holdout_preregistration.json`` (PREREG); its digest (``backtest.core.holdout_once``) keys the spent
ledger and the development record. Nothing in it is chosen here: the rule is three of ``momentum_continuation_study``'s CONDITIONS (calls), never retuned.

Facts at the read (normal session: 15:15 IST, READ_BEFORE_CLOSE minutes before the CM close; a special session: SPECIAL_READ_BEFORE_CLOSE minutes before its close;
both from ``shared.session``): the day candle so far from the 5-minute bars closed by the read (open of the first bar, high / low of those bars, the last closed
bar's close as the day's close). Its volume is read against the 20 earlier full-session day volumes scaled by the stock's share of a normal session's volume traded
by the read, measured on its 20 earlier normal sessions (5-minute bars). Every earlier day's facts are the development facts of the stored day candles
(``momentum_continuation_study.day_facts``, the so-far candle in today's place), so a week ending today closes on the so-far close.

Entry: the open of the 5-minute bar starting at the read (the 15:15 bar), on that session's IV (known before it); ATM monthly call with the live roll
(``stock_ema45_hold_study.roll_plan``). Exit: the close of the 3rd session after the signal day on that day's IV. Measured friction per side, the dated charges, one
lot of the dated lot, then the model benchmark (Rs 180, T-2997) taken off. MODELLED premium (Black-Scholes at the engine's IV): an UPPER BOUND. Survivorship:
today's F&O list only.

Beside it, labelled and never a verdict: the development rule as T-3191 read it (facts at the full close, entry the next session's first 5-minute open).

Every verdict-entry trade is also written in the REAL_OPTION_EOD layer's input shape (``layer_row``; ``--report`` collects them into
``<work>/<mode>/trades.jsonl``), so ``backtest.tools.fo_eod_layer --trades`` re-prices the same contracts on real NSE daily closes (T-3238).

Two modes, never mixed:
* development: the development sessions the pre-registration names, bars cut before the holdout (``ema_cross_timeframes_study.development_bars``). Its report is
  the recorded development result (DEV_RECORD) the holdout asks for.
* holdout: ONE read. ``--spend`` refuses unless the owner's approval is quoted in PREREG (not PENDING), a recorded development pass exists for the same digest and
  no spent row exists; it writes the spent row BEFORE any bar past the development cut is loaded. ``--build`` / ``--report`` then run only in the work folder
  that spent row names, and never after its report exists.

    python -m backtest.tools.close_entry_pullback_study --mode development --data <copy> --work <dir> --build [--shard k/n]
    python -m backtest.tools.close_entry_pullback_study --mode development --data <copy> --work <dir> --report
    python -m backtest.tools.close_entry_pullback_study --mode holdout --work <dir> --spend
    python -m backtest.tools.close_entry_pullback_study --mode holdout --data <copy> --work <dir> --build [--shard k/n]
    python -m backtest.tools.close_entry_pullback_study --mode holdout --data <copy> --work <dir> --report
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path

import numpy as np

import shared.session
from backtest import ema_cross_cuts as ec
from backtest.core import MODELLED, holdout_once
from backtest.tools import ema_cross_timeframes_study as study
from backtest.tools import index_study_common as common
from backtest.tools import momentum_continuation_study as mc
from backtest.tools import owner_method_study as o
from backtest.tools import stock_ema45_hold_study as hold

TICKET = "T-3212"
STUDY = "backtest.tools.close_entry_pullback_study"
PREREG = Path(__file__).resolve().parents[1] / "studies" / "t3212_close_entry_pullback_holdout_preregistration.json"
DEV_RECORD = Path(__file__).resolve().parents[1] / "studies" / "results" / "t3212_close_entry_development.json"
LABEL = ("RESEARCH ONLY, paper, not advice. MODELLED option premium (Black-Scholes at the engine's IV), an UPPER BOUND, even after the Rs 180 benchmark. "
         "Friction: the measured table (16 sessions of Oct-Nov 2026), not a spread of any earlier year. Survivorship: today's F&O list only. No Kite call.")

RULE = ("volume 3x", "day and week trend on side", "pullback to the daily EMA 20")
SIDE_INDEX = 0                                  # calls (CE) only: mc.SIDES[0]
PLAN = "3 sessions, monthly"
PLAN_INDEX = mc.PLANS.index(PLAN)
HOLD = mc.PLAN_HOLD[PLAN_INDEX]
BENCHMARK_RS = 180.0                            # the pre-registered model benchmark a trade (T-2997)
READ_BEFORE_CLOSE = 15                          # minutes before the CM close: 15:15 on a normal session
SPECIAL_READ_BEFORE_CLOSE = 60                  # minutes before a special session's close
BAR_MINUTES = ec.BASE_MINUTES
MIN_T = 2.0
ENTRIES = ("at the read", "next open")                # the verdict reads the first; the second is the development entry, beside it
MIN_BARS = 2000
MODES = ("development", "holdout")
FAMILY = "T-3212 close entry pullback"          # the layer's family key (FAMILY|SIDE)


class Refused(SystemExit):
    """A holdout step that must not run; nothing was read or written."""


# ------------------------------------------------------------------------------------------------- the contract

def load_prereg(path: Path | None = None) -> dict:
    return json.loads(Path(path or PREREG).read_text(encoding="utf-8"))


def conditions() -> tuple:
    """The rule's conditions exactly as the development tool defines them."""
    found = tuple(c for c in mc.CONDITIONS if c[0] in RULE)
    if len(found) != len(RULE):
        raise ValueError(f"{mc.STUDY} no longer defines all of {RULE}")
    return found


def spans(prereg: dict) -> dict:
    """(first, last) session of the development and the holdout, as the pre-registration states them."""
    found = re.search(r"(\d{4}-\d{2}-\d{2}) \.\. (\d{4}-\d{2}-\d{2})", prereg["development_first"]["what"])
    if not found:
        raise ValueError("the pre-registration does not state the development sessions")
    return {"development": (found[1], found[2]), "holdout": (prereg["holdout"]["first_session"], prereg["holdout"]["last_session"])}


def approved(prereg: dict) -> bool:
    text = str(prereg.get("owner_approval") or "").strip()
    return bool(text) and not text.upper().startswith("PENDING")


# ------------------------------------------------------------------------------------------------- the read time and the day candle so far

def read_minute(day: date, schedule: shared.session.Schedule) -> int | None:
    """IST minute of the day the facts are read: READ_BEFORE_CLOSE before the CM close (15:15), SPECIAL_READ_BEFORE_CLOSE on a special session."""
    before = SPECIAL_READ_BEFORE_CLOSE if schedule.special_session(day) is not None else READ_BEFORE_CLOSE
    at = schedule.minutes_before_close(day, "CM_CAS", before, any_day=True)
    return at.hour * 60 + at.minute if at else None


def read_at(day: date, minute: int) -> datetime:
    return datetime.combine(day, time(minute // 60, minute % 60), shared.session.IST)


@dataclass
class SoFar:
    """Per session of one symbol's 5-minute bars: the day candle so far at the read, the entry bar's open and the volumes."""
    days: np.ndarray
    minute: np.ndarray          # the read, IST minute of the day
    special: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray          # traded by the read
    entry: np.ndarray           # open of the bar starting at the read; NaN when there is none
    full_volume: np.ndarray     # the whole session's 5-minute volume


def so_far(bars: list, schedule: shared.session.Schedule) -> SoFar:
    """A row is NaN when the bar closing exactly at the read is missing: the pre-registered close is that bar's close, never an earlier one."""
    ts, day = ec.stamps(bars)
    minute = ec.clock(ts)
    op, hi, lo, cl = (np.array([getattr(b, k) for b in bars], dtype=float) for k in ("open", "high", "low", "close"))
    vol = np.array([b.volume or 0 for b in bars], dtype=float)
    days, first = np.unique(day, return_index=True)
    ends = np.append(first[1:], len(day))
    n = len(days)
    out = SoFar(days, np.full(n, -1, dtype=np.int64), np.zeros(n, dtype=bool), *(np.full(n, np.nan) for _ in range(7)))
    for k, (a, b) in enumerate(zip(first, ends)):
        d = ec.from_day(int(days[k]))
        out.special[k] = schedule.special_session(d) is not None
        out.full_volume[k] = vol[a:b].sum()
        read = read_minute(d, schedule)
        if read is None:
            continue
        out.minute[k] = read
        closed = int(np.searchsorted(minute[a:b] + BAR_MINUTES, read, "right"))
        if closed == 0 or minute[a + closed - 1] + BAR_MINUTES != read:
            continue
        out.open[k], out.close[k] = op[a], cl[a + closed - 1]
        out.high[k], out.low[k] = hi[a:a + closed].max(), lo[a:a + closed].min()
        out.volume[k] = vol[a:a + closed].sum()
        if a + closed < b and minute[a + closed] == read:
            out.entry[k] = op[a + closed]
    return out


def volume_share(by_read: np.ndarray, full: np.ndarray, special: np.ndarray, sessions: int = mc.VOLUME_DAYS) -> np.ndarray:
    """Per session, the share of a normal session's volume traded by the read: summed over the ``sessions`` earlier normal sessions; NaN with fewer."""
    out = np.full(len(by_read), np.nan)
    kept: list[int] = []
    for k in range(len(by_read)):
        if len(kept) >= sessions:
            use = kept[-sessions:]
            total = full[use].sum()
            if total > 0:
                out[k] = by_read[use].sum() / total
        if not special[k] and np.isfinite(by_read[k]) and full[k] > 0:
            kept.append(k)
    return out


def usual_volume(day_volumes: np.ndarray, sessions: int = mc.VOLUME_DAYS) -> np.ndarray:
    """Per day candle, the mean full-session volume of the ``sessions`` before it (``day_facts``'s usual)."""
    v = np.asarray(day_volumes, dtype=float)
    out = np.full(len(v), np.nan)
    for i in range(sessions, len(v)):
        mean = v[i - sessions:i].mean()
        out[i] = mean if mean > 0 else np.nan
    return out


def volume_at_read(volume_so_far: np.ndarray, usual: np.ndarray, share: np.ndarray) -> np.ndarray:
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(volume_so_far > 0, volume_so_far / (usual * share), np.nan)


def facts_at_read(sessions: list[date], opens, highs, lows, closes, p: int, candle: tuple[float, float, float, float]) -> dict[str, float]:
    """The call side's facts of day candle ``p`` with the so-far ``candle`` (open, high, low, close) in its place. Rows after ``p`` are never passed; the next session's
    date alone is, as the calendar knows it at the read, so a week ending today closes (on the so-far close). Volume is read separately (``volume_at_read``)."""
    k = min(p + 2, len(sessions))
    rows = [np.array(x[:k], dtype=float) for x in (opens, highs, lows, closes)]
    for row, value in zip(rows, candle):
        row[p:] = value
    facts = mc.day_facts(sessions[:k], *rows, np.zeros(k))
    return {name: float(sides[1][p]) for name, sides in facts.items() if name != "volume"}


# ------------------------------------------------------------------------------------------------- one symbol

def call_of(pricing, spot: float, out_spot: float, at_in: datetime, at_out: datetime, expiry: date, step: float, iv_in, iv_out, lot: int) -> tuple | None:
    """(net %, rupees, money, stressed %) of the ATM call: ``momentum_continuation_study.price_one``, its call side."""
    got: dict = {}
    mc.price_one(lambda sd, *values: got.__setitem__(sd, values), pricing, spot, out_spot, at_in, at_out, expiry, step, iv_in, iv_out, lot)
    return got.get(SIDE_INDEX)


def trade_points(days: list[date], di: int, entry: str, sf: SoFar, day_open: np.ndarray, day_close: np.ndarray) -> dict | None:
    """Where one trade of a signal on ``days[di]`` enters and exits: spot, its moment, the contract's day index, the exit spot and moment."""
    t = di + HOLD
    if t >= len(days):
        return None
    if entry == ENTRIES[0]:
        if not (np.isfinite(sf.entry[di]) and sf.minute[di] >= 0):
            return None
        i, spot, at_in = di, float(sf.entry[di]), read_at(days[di], int(sf.minute[di]))
    else:
        i = di + 1
        spot, at_in = float(day_open[i]), o.at_clock(days[i], 0)
    return {"i": i, "t": t, "spot": spot, "at_in": at_in, "out_spot": float(day_close[t]), "at_out": o.at_clock(days[t], o.session_minutes(days[t]))}


def layer_row(symbol: str, days: list[date], di: int, t: int, spot: float, expiry: date, step: float, lot: int, rupees: float) -> dict:
    """One verdict-entry trade (signal on ``days[di]``, out at the close of ``days[t]``) in the REAL_OPTION_EOD layer's input shape
    (``fo_eod_layer.day_horizon``): the MODELLED net a lot, the ATM call's strike, expiry and lot the study priced."""
    return {"layer": MODELLED, "family": FAMILY, "side": mc.SIDES[SIDE_INDEX][1], "symbol": symbol, "contract": None,
            "expiry": expiry.isoformat(), "strike": float(mc.atm_strike(spot, step)), "quantity": int(lot), "session": days[di].isoformat(),
            "horizon_end": days[t].isoformat(), "horizon_sessions": HOLD, "horizon_complete": True, "label_horizon": f"{HOLD}_SESSIONS",
            "net_rupees": round(float(rupees), 2), "entry_rule": ENTRIES[0], "label": LABEL}


def build_symbol(symbol: str, root: str, ctx, cache, bars: list, daily: list, signal_days: set[str], calendar: list[date], schedule, target: Path) -> str:
    if len(bars) < MIN_BARS:
        return "too few bars"
    conds = conditions()
    cheap = tuple(c for c in conds if c[1] == "volume")
    rest = tuple(c for c in conds if c[1] != "volume")
    base, sf = ec.build_base(bars), so_far(bars, schedule)
    day_no = sf.days
    days = [ec.from_day(int(d)) for d in day_no]
    first = np.searchsorted(base.day, day_no, "left")
    last = np.append(first[1:], len(base.day)) - 1
    day_open, day_close = base.o[first], base.c[last]
    sessions = [b.session for b in daily]
    at = {d: i for i, d in enumerate(sessions)}
    O, H, L, C, V = (np.array([getattr(b, k) or 0 for b in daily], dtype=float) for k in ("open", "high", "low", "close", "volume"))
    place = np.array([at.get(d, -1) for d in days])
    held = place >= 0
    daily_close = np.full(len(days), np.nan)
    daily_close[held] = C[place[held]]
    with np.errstate(invalid="ignore", divide="ignore"):
        mismatch = ~(np.abs(day_close / daily_close - 1) <= mc.MAX_DAY_MISMATCH)    # the two series disagree (a split in one): no row, as development
    usual = np.full(len(days), np.nan)
    usual[held] = usual_volume(V)[place[held]]
    vol_read = volume_at_read(sf.volume, usual, volume_share(sf.volume, sf.full_volume, sf.special))
    full = mc.day_facts(sessions, O, H, L, C, V)
    full_signal = np.zeros(len(days), dtype=bool)
    full_signal[held] = mc.rule_mask({c[1]: full[c[1]][1] for c in conds}, conds)[place[held]]
    lock = mc.locked_days(H, L, C)
    banded_full = mc.price_banded(H, L, C)
    prev = np.full(len(days), np.nan)
    prev[held & (place > 0)] = C[place[held & (place > 0)] - 1]
    lock_read = mc.locked_days(sf.high, sf.low, sf.close, prev=prev)
    ivs, expiries, steps, pricing, lot_of = o.model_inputs(ctx, cache, root, 1, days, daily, sessions, day_open)
    left = lambda day, expiry: hold.sessions_left(calendar, day, expiry)
    shape = (len(ENTRIES), len(days))
    net, rupees, money, stress = (np.full(shape, np.nan, dtype=np.float32) for _ in range(4))
    signal = np.zeros(shape, dtype=bool)
    vols = np.full(len(days), np.nan, dtype=np.float32)
    trades: list[dict] = []
    for di, day in enumerate(days):
        if day.isoformat() not in signal_days or place[di] < 0 or mismatch[di]:
            continue
        p = int(place[di])
        vols[di] = vol_read[di]
        banded_read = bool(lock_read[di]) or bool(lock[max(0, p - mc.BAND_LOOKBACK):p].any())
        banded_open = bool(banded_full[p]) or (p + 1 < len(banded_full) and bool(banded_full[p + 1]))
        for en, entry in enumerate(ENTRIES):
            if (banded_read if en == 0 else banded_open):
                continue
            if en == 0:
                if np.isfinite(sf.close[di]) and mc.rule_mask({"volume": np.array([vol_read[di]])}, cheap)[0]:
                    facts = facts_at_read(sessions, O, H, L, C, p, (sf.open[di], sf.high[di], sf.low[di], sf.close[di]))
                    signal[en, di] = bool(mc.rule_mask({c[1]: np.array([facts[c[1]]]) for c in rest}, rest)[0])
            else:
                signal[en, di] = full_signal[di]
            pts = trade_points(days, di, entry, sf, day_open, day_close)
            if pts is None:
                continue
            i, t = pts["i"], pts["t"]
            if any(place[k] != p + (k - di) or mismatch[k] for k in range(di, t + 1)):      # a hole in either series: no outcome, as development
                continue
            iv_in = ivs[di] if en == 0 else ivs[di + 1]     # the 15:15 entry: the IV known before that session; next open: as development
            if iv_in is None or ivs[t] is None or steps[i] is None or not (np.isfinite(pts["spot"]) and np.isfinite(pts["out_spot"])):
                continue
            expiry = mc.contract_of(PLAN_INDEX, False, days, i, t, expiries[i], left)
            if expiry is None:
                continue
            lot = lot_of(days[i], expiry)
            got = call_of(pricing, pts["spot"], pts["out_spot"], pts["at_in"], pts["at_out"], expiry, steps[i], iv_in, ivs[t], lot)
            if got is not None:
                net[en, di], rupees[en, di], money[en, di], stress[en, di] = got
                if en == 0 and signal[en, di] and np.isfinite(got[0]) and np.isfinite(got[1]):
                    trades.append(layer_row(symbol, days, di, t, pts["spot"], expiry, steps[i], lot, got[1]))
    target.with_suffix(".trades.jsonl").write_text("".join(json.dumps(r) + "\n" for r in trades), encoding="utf-8")
    temp = target.with_suffix(".tmp.npz")
    np.savez_compressed(temp, days=day_no, signal=signal, net=net, rupees=rupees, money=money, stress=stress, volume_at_read=vols)
    temp.replace(target)
    return f"built, {int(signal[0].sum())} signals at the read"


# ------------------------------------------------------------------------------------------------- sessions of each mode

def session_sets(nifty_bars: list, prereg: dict) -> dict:
    """Signal sessions and history sessions of each mode, from the one research split (T-3317); short special sessions left out as development did."""
    per_day = Counter(b.ts.date().isoformat() for b in nifty_bars)
    short = {d for d, n in per_day.items() if n < study.SHORT_SESSION_BARS}
    split = common.research_split(sorted(per_day))
    span = spans(prereg)
    if split["holdout_from"] != span["holdout"][0]:
        raise Refused(f"the research split starts the holdout {split['holdout_from']}, the pre-registration {span['holdout'][0]}; refused")
    dev, gap, held = set(split["development"]) - short, set(split["embargo"]) - short, set(split["holdout"]) - short
    (d0, d1), (h0, h1) = span["development"], span["holdout"]
    return {"development": {d for d in dev if d0 <= d <= d1}, "development_history": dev,
            "holdout": {d for d in held if h0 <= d <= h1}, "holdout_history": {d for d in dev | gap | held if d <= h1},
            "holdout_from": split["holdout_from"], "embargo_from": split["embargo_from"], "short_left_out": len(short)}


def symbol_bars(mode: str, cache, symbol: str, sets: dict) -> tuple[list, list]:
    """(5-minute bars, day candles) one mode may read. Development: cut before the holdout (refuses a later bar). Holdout: nothing after its last session."""
    bars = cache.bars("5minute", symbol)
    if mode == "development":     # day candles cut before the embargo: no embargo or holdout candle is read
        cut = date.fromisoformat(sets["embargo_from"])
        return study.development_bars(bars, sets["development_history"], sets["holdout_from"]), [b for b in cache.daily(symbol) if b.session < cut]
    last = date.fromisoformat(max(sets["holdout"]))
    allowed = sets["holdout_history"]
    return [b for b in bars if b.ts.date().isoformat() in allowed], [b for b in cache.daily(symbol) if b.session <= last]


# ------------------------------------------------------------------------------------------------- the holdout's one read

def development_passed(prereg_path: Path | None = None, record: Path | None = None) -> dict:
    """The recorded development result for this digest; raises Refused unless it passed all three lines."""
    prereg_path, record = prereg_path or PREREG, record or DEV_RECORD
    key = holdout_once.digest(prereg_path)
    if not record.is_file():
        raise Refused(f"no recorded development result ({record}); run development first; refused")
    got = json.loads(record.read_text(encoding="utf-8"))
    if got.get("mode") != "development" or got.get("prereg_digest") != key:
        raise Refused(f"the development record is for {got.get('prereg_digest')}, not this pre-registration {key}; refused")
    if not (got.get("verdict") or {}).get("passes"):
        raise Refused(f"development did not pass ({got.get('verdict')}): {TICKET} closes with no read; refused")
    return got


def spend(work: Path, prereg_path: Path | None = None, record: Path | None = None) -> str:
    """Every refusal first, then the spent row, before any holdout bar or outcome is loaded."""
    prereg_path = prereg_path or PREREG
    prereg = load_prereg(prereg_path)
    if not approved(prereg):
        raise Refused(f"owner_approval is not given ({str(prereg.get('owner_approval'))[:40]}...); refused")
    development_passed(prereg_path, record)
    marker = holdout_once.marker(prereg_path, work / "holdout")
    if marker.exists():
        raise Refused(f"the holdout of {prereg_path.name} is already spent ({marker.key}); refused")
    marker.ensure_writable()
    span = spans(prereg)["holdout"]
    marker.write_text(json.dumps({"ticket": TICKET, "study": STUDY, "work": str(work.resolve()), "sessions": list(span),
                                  "owner": prereg["owner_approval"], "rule": list(RULE)}, sort_keys=True))
    return marker.key


def holdout_may_run(work: Path, prereg_path: Path | None = None) -> None:
    """``--build`` / ``--report`` of the holdout: only in the work folder the spent row names, and never once its report exists."""
    prereg_path = prereg_path or PREREG
    marker = holdout_once.marker(prereg_path, work / "holdout")
    if not marker.exists():
        raise Refused("the holdout is not spent: run --spend first; refused")
    row = json.loads(marker.read_text())
    named = (row.get("detail") or row).get("work")
    if named != str(work.resolve()):
        raise Refused(f"the holdout was spent for {named}, not {work.resolve()}; refused")
    if (work / "holdout" / "report.json").exists():
        raise Refused("the holdout report exists: the one read is done; refused")


# ------------------------------------------------------------------------------------------------- build and report

def run_build(mode: str, data: Path, work: Path, shard: str | None, symbols: list[str] | None = None) -> None:
    if mode == "holdout":
        holdout_may_run(work)       # before the data copy is opened
    study.lower_priority()
    from backtest.core import file_name
    from backtest.tools.setup_search import wait_for_memory
    ctx, cache, _, root = o.load_context(data)
    schedule = shared.session.load()
    sets = session_sets(cache.bars("5minute", o.INDEX_SPOT_NAMES["NIFTY"]), load_prereg())
    calendar = [date.fromisoformat(d) for d in sorted(sets[f"{mode}_history"])]
    target = work / mode / "t"
    target.mkdir(parents=True, exist_ok=True)
    wanted = [(s, r) for s, r, g in study.universe(cache, root) if g == 1 and (not symbols or file_name(s) in symbols)]
    for symbol, root_name in study.shard_of(wanted, shard):
        path = target / f"{file_name(symbol)}.npz"
        if path.exists():
            continue
        wait_for_memory()
        bars, daily = symbol_bars(mode, cache, symbol, sets)
        print(symbol, build_symbol(symbol, root_name, ctx, cache, bars, daily, sets[mode], calendar, schedule, path), flush=True)


def _m(x) -> float | None:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    return round(float(x.mean()), 3) if len(x) else None


def _med(x) -> float | None:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    return round(float(np.median(x)), 3) if len(x) else None


def lines(signal: np.ndarray, net: np.ndarray, rupees: np.ndarray, money: np.ndarray, years: np.ndarray, entry: str, bench: float = BENCHMARK_RS) -> dict:
    """The pre-registered figures of one entry on days x names tables, and the three pass lines."""
    good = signal & np.isfinite(net) & np.isfinite(rupees)
    if not good.any():
        return {"trades": 0, "verdict": {"rupees_after_benchmark": False, "beats_every_stock_t2": False, "one_at_a_time": False, "passes": False}}
    day, name = np.nonzero(good)
    y, rs = net[good], rupees[good]
    every = np.where(np.isfinite(net), net, np.nan)
    with np.errstate(all="ignore"):
        day_mean = np.nanmean(every, axis=1)
        day_rupees = np.nanmean(np.where(np.isfinite(rupees), rupees, np.nan), axis=1)
    excess = y - day_mean[day]
    t = mc.clustered_t(excess, day)
    kept: list[float] = []
    for k in np.unique(name):
        d = day[name == k]
        kept.extend(rupees[d[mc.one_at_a_time(d, HOLD, "close" if entry == ENTRIES[0] else "open")], k] - bench)
    out = {"trades": int(good.sum()), "sessions": int(len(np.unique(day))), "names": int(len(np.unique(name))),
           "rupees_mean": _m(rs), "rupees_median": _med(rs), "rupees_less_benchmark": _m(rs - bench),
           "pct_of_premium_mean": _m(y), "pct_of_premium_median": _med(y), "rupees_as_pct_of_money": round(float(rs.sum() / money[good].sum() * 100), 2),
           "every_stock_same_days_pct": _m(day_mean[day]), "difference_pct": _m(excess), "difference_t": t,
           "every_stock_same_days_rupees": _m(day_rupees[day]), "difference_rupees": _m(rs - day_rupees[day]),
           "one_at_a_time": {"trades": len(kept), "mean_less_benchmark": _m(kept), "median_less_benchmark": _med(kept)},
           "years": {int(yr): {"trades": int((years[day] == yr).sum()), "rupees_mean": _m(rs[years[day] == yr]), "pct_mean": _m(y[years[day] == yr]),
                               "every_stock_pct": _m(day_mean[day][years[day] == yr])} for yr in np.unique(years[day])}}
    checks = {"rupees_after_benchmark": (out["rupees_less_benchmark"] or -1) > 0,
              "beats_every_stock_t2": (out["difference_pct"] or -1) > 0 and (t or 0) >= MIN_T,
              "one_at_a_time": (out["one_at_a_time"]["mean_less_benchmark"] or -1) > 0}
    out["verdict"] = {**checks, "passes": all(checks.values())}
    return out


def collect_trades(folder: Path) -> Path:
    """Every built symbol's verdict-entry trades (``layer_row``) in one file beside the folder: the fo_eod_layer's ``--trades``."""
    out = folder.parent / "trades.jsonl"
    out.write_text("".join(f.read_text(encoding="utf-8") for f in sorted(folder.glob("*.trades.jsonl"))), encoding="utf-8")
    return out


def assemble(folder: Path) -> tuple[np.ndarray, dict[str, np.ndarray], list[str]]:
    """(the sessions, {key: entries x days x names}, names) of every built symbol."""
    files = sorted(folder.glob("*.npz"))
    held = [np.load(f) for f in files]
    try:
        cal = np.unique(np.concatenate([h["days"] for h in held])) if held else np.zeros(0, dtype=np.int64)
        tables = {k: np.full((len(ENTRIES), len(cal), len(files)), np.nan if k != "signal" else False, dtype=bool if k == "signal" else np.float32)
                  for k in ("signal", "net", "rupees", "money")}
        for s, h in enumerate(held):
            where = np.searchsorted(cal, h["days"])
            for k, table in tables.items():
                table[:, where, s] = h[k]
    finally:
        for h in held:
            h.close()
    return cal, tables, [f.stem for f in files]


def report(mode: str, work: Path, prereg_path: Path | None = None, record: Path | None = None) -> dict:
    prereg_path, record = prereg_path or PREREG, record or DEV_RECORD
    if mode == "holdout":
        holdout_may_run(work, prereg_path)
    cal, tables, names = assemble(work / mode / "t")
    collect_trades(work / mode / "t")
    years = np.array([ec.from_day(int(d)).year for d in cal])
    used = np.isfinite(tables["net"]).any(axis=(0, 2))
    out = {"ticket": TICKET, "study": STUDY, "mode": mode, "label": LABEL, "prereg": prereg_path.name, "prereg_digest": holdout_once.digest(prereg_path),
           "rule": list(RULE), "side": "CE", "plan": PLAN, "benchmark_rs": BENCHMARK_RS, "names": len(names), "sessions_with_an_outcome": int(used.sum()),
           "first_session": ec.from_day(int(cal[used][0])).isoformat() if used.any() else None,
           "last_session": ec.from_day(int(cal[used][-1])).isoformat() if used.any() else None, "entries": {}}
    for en, entry in enumerate(ENTRIES):
        block = lines(tables["signal"][en], tables["net"][en], tables["rupees"][en], tables["money"][en], years, entry)
        if en:
            block["note"] = "the development entry (facts at the full close, next open), labelled beside; never a verdict"
        out["entries"][entry] = block
    out["verdict"] = out["entries"][ENTRIES[0]]["verdict"]
    if mode == "holdout":
        out["development_beside"] = development_passed(prereg_path, record).get("entries")
        out["what_a_result_cannot_say"] = load_prereg(prereg_path)["what_a_result_cannot_say"]
    target = work / mode / "report.json"
    target.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    if mode == "development":
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps(out, indent=1, default=str) + "\n", encoding="utf-8", newline="\n")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=MODES, required=True)
    for flag in ("--spend", "--build", "--report"):
        parser.add_argument(flag, action="store_true")
    parser.add_argument("--data", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--shard")
    parser.add_argument("--symbols")
    parser.add_argument("--record", type=Path, help="the recorded development result (written by development --report, read by the holdout)")
    args = parser.parse_args(argv)
    args.work.mkdir(parents=True, exist_ok=True)
    if args.spend:
        if args.mode != "holdout":
            raise Refused("--spend is the holdout's step")
        print("spent", spend(args.work, record=args.record), flush=True)
    elif args.build:
        run_build(args.mode, args.data, args.work, args.shard, args.symbols.split(",") if args.symbols else None)
    elif args.report:
        got = report(args.mode, args.work, record=args.record)
        print(json.dumps(got["verdict"]), flush=True)
    print("done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
