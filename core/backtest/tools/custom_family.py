"""CUSTOM v1 family (owner 16 Nov 2026 night: "if you cannot find a solid one, build one using the data ... for all the
indices and stocks ... we can call it CUSTOM and keep tuning it"). RESEARCH ONLY, SIMULATED, PAPER ONLY: no Kite call,
no idea, no alert, no order; nothing live reads this module.

One rule SHAPE, normalised so it fits every instrument, with a few discrete parameters chosen per cell (an index root x
side, or a stock group x side) inside each walk-forward training fold only:

* trend-day test (Barbon, Aziz & Zarattini 2024, the "noise area"): z = (close - session open) / the instrument's own
  mean |close - open| at that 5-minute slot over the previous 14 sessions (a time-of-day norm); a trigger needs
  |z| >= k on TWO consecutive closes (the level holds two closes), the close in the outer 30 % of the session's range
  so far (close location), and the instrument's own 15-minute EMA 9 / 20 on the same side (indices) or, for a stock,
  the stock ahead of NIFTY since the open on that side with NIFTY's own day on that side (relative strength, the market
  with it);
* window: from ``start`` to an hour before the F&O close, the first trigger of the session only;
* contract: ATM, the lane's >= 3 sessions expiry floor; premium stop = the band level (open +- k x norm) mapped to the
  premium, at least 17.5 % (the lane floor) and at most 40 % below the entry (the premium-risk cap);
* exit: ``em`` = the expected move over the hold (the IV-implied move to the close) as the target, else the close;
  ``close`` = held to the close;
* volatility filter (post-hoc, the same alert skipped): ``iv<=1.25`` = no trade when the modelled IV is more than 1.25 x
  the EWMA (0.94) forecast of realised volatility (do not buy rich premium on a quiet day); ``any`` = no filter;
* CUSTOM_CARRY (the owner's own best pattern, research cell): an index call at the close 30 minutes before the F&O close when the up trend-day
  test still holds, a contract with > 10 sessions left, held overnight (priced on the next session).

Every signal also gets a MIRROR (the opposite side at the same instant): the naive random-direction baseline for the
permutation test. Literature rules (Part 2 of the program) are stated here too: LIT_LAST30 (Gao, Han, Li & Zhou 2018;
Baltussen et al. 2021), LIT_NOISE_AREA (Barbon, Aziz & Zarattini 2024), LIT_ORB5_BIG (Zarattini & Aziz 2023), LIT_ORB60
(the ORB60 paper trial's shape, without its NIFTY-day and chop filters).

    python -m backtest.tools.rules_test_program run --out <dir> --roots NIFTY --rules CUSTOM,CUSTOM_CARRY,LIT,...
    python -m backtest.tools.custom_family stocks --out <dir>
    python -m backtest.tools.custom_family analyse --index <dir> [--stocks <dir>] --out <file.json>
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import defaultdict, deque
from dataclasses import replace
from functools import lru_cache
from datetime import date, time, timedelta
from pathlib import Path

from backtest.tools import rules_test_program as rtp

LABEL = ("CUSTOM v1: SIMULATED research, PAPER ONLY; modelled ATM option premium (Black-Scholes on the engine's IV path), "
         "corrected cost model; never an alert, approval, size or order")
MIRROR = "~MIRROR"
NORM_SESSIONS = 14             # the noise area's look-back (Barbon, Aziz & Zarattini 2024)
NORM_MIN = 10                  # a slot needs this many earlier sessions before it has a norm
CL_MIN = 0.7                   # close location in the session range so far (outer 30 %)
END = "FO.close - 60m"         # session anchors (shared.session, config/session_schedule.yaml): era-aware
CARRY_AT = "FO.close - 30m"
LAST30_AT = "FO.close - 30m"
LAST30_EXIT = "FO.close - 5m"
NOISE_FIRST = "FO.open + 60m"
RISK_CAP = 40.0                # premium-risk cap (% below the entry)
IV_RATIO_MAX = 1.25
GRID_INDEX = {"k": (1.0, 2.0), "start": ("FO.open + 30m", "FO.open + 60m"), "target": ("em", "close"), "iv": ("any", "iv<=1.25")}
GRID_STOCK = {"k": (1.0, 2.0), "start": ("FO.open + 60m",), "target": ("em", "close"), "iv": ("any", "iv<=1.25")}
STOCK_PER_SIDE = 3             # stocks kept per session and side (largest relative move first)
TRAIN_MIN_TRADES = 30


@lru_cache(maxsize=None)
def at(anchor: str, day: date) -> time:
    """A session time of ``day`` from the one session owner (shared.session.resolve_time)."""
    from shared.session import resolve_time
    t = resolve_time(anchor, day)
    if t is None:
        raise ValueError(f"no session time {anchor!r} on {day}")
    return t


def slot(d: rtp.Day, c: rtp.Candle) -> int:
    return int((c.at - d.opened).total_seconds() // 300)


class SlotNorm:
    """Per session: 5-minute slot -> mean |close(slot) - reference| over the previous ``NORM_SESSIONS`` sessions of the
    same instrument (reference = the session open, or the previous close with ``ref="prev"``). Earlier sessions only."""

    def __init__(self, days: list[rtp.Day], ref: str = "open", sessions: int = NORM_SESSIONS, min_n: int = NORM_MIN):
        self.by_day: dict[date, dict[int, float]] = {}
        hist: deque = deque(maxlen=sessions)
        for d in days:
            acc: dict[int, list] = defaultdict(list)
            for h in hist:
                for i, v in h.items():
                    acc[i].append(v)
            self.by_day[d.day] = {i: statistics.fmean(v) for i, v in acc.items() if len(v) >= min_n}
            base = None
            if d.c5:
                base = d.c5[0].open if ref == "open" else (d.prev[2] if d.prev else None)
            if base:
                hist.append({slot(d, c): abs(c.close - base) for c in d.c5})


def rv_forecast(days: list[rtp.Day], window: int = 120) -> dict[date, float]:
    """Annualised EWMA (0.94) forecast of close-to-close volatility made at the previous close (quant.volatility)."""
    from backtest.quant.volatility import ewma_variance
    out, rets, prev = {}, [], None
    for d in days:
        got = ewma_variance(rets[-window:])
        if got.get("state") == "OK":
            out[d.day] = math.sqrt(got["variance"] * 252)
        close = d.m1[-1].close if d.m1 else None
        if prev and close:
            rets.append(math.log(close / prev))
        prev = close or prev
    return out


def signal_target(t: str) -> str:
    """The grid's exit name -> the runner's target: "em" = the expected-move target; "close" = no target ("none"),
    held with the stop to the F&O close."""
    return "none" if t == "close" else t


def mirror(s: rtp.Signal) -> rtp.Signal:
    return replace(s, rule=s.rule + MIRROR, side="PE" if s.side == "CE" else "CE", invalidation=2 * s.spot - s.invalidation)


def index_rule(k: float, start: str, target: str) -> str:
    return f"CUSTOM_IDX|k={k}|s={start.replace(' ', '')}|t={target}"


def trend_day_trigger(d: rtp.Day, norm: dict, k: float, start: str, agree, end: str = END):
    """The first close in [start, end] where |z| >= k on this and the previous close, the close location is in the
    outer 30 % of the range so far and ``agree(sign, close_at, z)`` holds. -> (candle, sign, z, cl, n) or None."""
    if not d.c5 or not norm:
        return None
    o = d.c5[0].open
    hi = lo = None
    prev_z = None
    t0, t1 = at(start, d.day), at(end, d.day)
    for c in d.c5:
        hi = c.high if hi is None else max(hi, c.high)
        lo = c.low if lo is None else min(lo, c.low)
        n = norm.get(slot(d, c))
        ca = c.at + rtp.STEP
        z = (c.close - o) / n if n else None
        if z is not None and prev_z is not None and t0 <= ca.time() <= t1 and rtp.in_window(d, ca):
            sg = 1 if (z >= k and prev_z >= k) else -1 if (z <= -k and prev_z <= -k) else 0
            if sg:
                cl = (c.close - lo) / (hi - lo) if hi > lo else 0.5
                if (cl >= CL_MIN if sg > 0 else cl <= 1 - CL_MIN) and agree(sg, ca, z):
                    return c, sg, z, cl, n
        prev_z = z
    return None


def custom_index(days, root, trend: rtp.Trend15, norms: SlotNorm, rvf: dict, k: float, start: str, target: str) -> list:
    rule = index_rule(k, start, target)

    def agree(sg, ca, _z):
        g = trend.at(ca).get("ema_gap")
        return g is not None and sg * g > 0
    out = []
    for d in days:
        got = trend_day_trigger(d, norms.by_day.get(d.day), k, start, agree)
        if got is None:
            continue
        c, sg, z, cl, n = got
        o = d.c5[0].open
        out.append(rtp.Signal(rule, root, d.day, c.at + rtp.STEP, "CE" if sg > 0 else "PE", c.close, o + sg * k * n,
                              exit="close", strike="atm", target=signal_target(target), risk_cap=RISK_CAP,
                              tags=(f"z={z:.2f}", f"cl={cl:.2f}", f"rv_fc={rvf.get(d.day)}")))
    return out


def custom_carry(days, root, trend: rtp.Trend15, norms: SlotNorm, rvf: dict, k: float = 1.0) -> list:
    """CUSTOM_CARRY: an index call at the close 30 minutes before the F&O close when the up trend-day test holds there (z >= k on that close and
    the one before, close location >= 0.7, EMA 9 over 20); > 10 sessions left; held overnight."""
    def agree(sg, ca, _z):
        g = trend.at(ca).get("ema_gap")
        return sg > 0 and g is not None and g > 0
    out = []
    for d in days:
        got = trend_day_trigger(d, norms.by_day.get(d.day), k, CARRY_AT, agree, end=CARRY_AT)
        if got is None:
            continue
        c, sg, z, cl, n = got
        out.append(rtp.Signal("CUSTOM_CARRY", root, d.day, c.at + rtp.STEP, "CE", c.close, d.c5[0].open + k * n,
                              exit="overnight", min_sessions=11, tags=(f"z={z:.2f}", f"rv_fc={rvf.get(d.day)}")))
    return out


# -- literature rules (Part 2), stated before any run --
def lit_last30(days, root, prev_norms: SlotNorm, rvf: dict, x: float = 0.7) -> list:
    """Gao et al. 2018 / Baltussen et al. 2021 conditioned: at the close 30 minutes before the F&O close, the move since the previous close is
    >= ``x`` of its own 14-session norm at that slot: ATM in its direction, exit 5 minutes before the F&O close; invalidation 0.25 norm back."""
    out = []
    for d in days:
        nm = prev_norms.by_day.get(d.day) or {}
        if d.prev is None:
            continue
        when = at(LAST30_AT, d.day)
        c = next((c for c in d.c5 if (c.at + rtp.STEP).time() == when), None)
        n = nm.get(slot(d, c)) if c else None
        if not n:
            continue
        r = c.close - d.prev[2]
        if abs(r) >= x * n:
            sg = 1 if r > 0 else -1
            out.append(rtp.Signal("LIT_LAST30", root, d.day, c.at + rtp.STEP, "CE" if sg > 0 else "PE", c.close,
                                  c.close - sg * 0.25 * n, exit=f"t{at(LAST30_EXIT, d.day):%H%M}", strike="atm", target="none",
                                  tags=(f"rv_fc={rvf.get(d.day)}",)))
    return out


def lit_noise_area(days, root, norms: SlotNorm, rvf: dict, k: float = 1.0) -> list:
    """Barbon, Aziz & Zarattini 2024: checked on the half-hour closes from an hour after the open, the first close outside open +- k x
    the slot norm: ATM in its direction, held to the close; invalidation = the band edge."""
    out = []
    for d in days:
        nm = norms.by_day.get(d.day) or {}
        if not d.c5:
            continue
        o = d.c5[0].open
        f = at(NOISE_FIRST, d.day)
        first = d.opened.replace(hour=f.hour, minute=f.minute)
        for c in d.c5:
            ca = c.at + rtp.STEP
            if ca < first or (ca - first) % timedelta(minutes=30) or not rtp.in_window(d, ca):
                continue
            n = nm.get(slot(d, c))
            if n and abs(c.close - o) >= k * n:
                sg = 1 if c.close > o else -1
                out.append(rtp.Signal("LIT_NOISE_AREA", root, d.day, ca, "CE" if sg > 0 else "PE", c.close, o + sg * k * n,
                                      strike="atm", target="none", tags=(f"rv_fc={rvf.get(d.day)}",)))
                break
    return out


def lit_orb5_big(days, root, rvf: dict, mult: float = 1.5, look: int = 20) -> list:
    """Zarattini & Aziz 2023 with a size filter: the first 5-minute candle's direction when its range is > ``mult`` x
    the median first-candle range of the previous ``look`` sessions; entry at its close, invalidation = its other
    extreme, ATM, held to the close."""
    out, hist = [], deque(maxlen=look)
    for d in days:
        if not d.c5 or d.c5[0].at != d.opened:
            continue
        c = d.c5[0]
        rng = c.high - c.low
        if len(hist) >= look // 2 and rng > mult * statistics.median(hist) and c.close != c.open:
            sg = 1 if c.close > c.open else -1
            out.append(rtp.Signal("LIT_ORB5_BIG", root, d.day, c.at + rtp.STEP, "CE" if sg > 0 else "PE", c.close,
                                  c.low if sg > 0 else c.high, strike="atm", target="none", tags=(f"rv_fc={rvf.get(d.day)}",)))
        hist.append(rng)
    return out


def lit_orb60(days, root, rvf: dict, minutes: int = 60) -> list:
    """The ORB60 paper trial's shape (no NIFTY-day / chop filter, no trail): the first 5-minute close beyond the first
    hour's range, ATM, invalidation = the other side, held to the close; one a session."""
    out = []
    n = minutes // 5
    for d in days:
        if len(d.c5) <= n:
            continue
        hi, lo = max(c.high for c in d.c5[:n]), min(c.low for c in d.c5[:n])
        for c in d.c5[n:]:
            sg = 1 if c.close > hi else -1 if c.close < lo else 0
            if sg:
                if rtp.in_window(d, c.at + rtp.STEP):
                    out.append(rtp.Signal("LIT_ORB60", root, d.day, c.at + rtp.STEP, "CE" if sg > 0 else "PE", c.close,
                                          lo if sg > 0 else hi, strike="atm", target="none", tags=(f"rv_fc={rvf.get(d.day)}",)))
                break
    return out


SELECTIONS = ("t", "mean")       # v1 picks by the training t; "mean" (round 1) is kept in the report and the count
SEL_KEY = {"t": "", "mean": "|sel=mean"}
TREND_DAY_RULES = ("LIT_NOISE_AREA", "LIT_ORB60")     # v1: the two published trend-day entries join the index grid


def signals_for_rule(rule: str, days: list, root: str, trend: rtp.Trend15) -> list:
    """One frozen index variant's signals by its rule name (the forward recorder's entry point): a CUSTOM_IDX grid
    rule (k, start anchor, target parsed back from the name) or one of TREND_DAY_RULES."""
    norms, rvf = SlotNorm(days), rv_forecast(days)
    if rule == "LIT_NOISE_AREA":
        return lit_noise_area(days, root, norms, rvf)
    if rule == "LIT_ORB60":
        return lit_orb60(days, root, rvf)
    parts = dict(x.split("=", 1) for x in rule.split("|")[1:])
    start = parts["s"].replace("+", " + ").replace("-", " - ")
    return custom_index(days, root, trend, norms, rvf, float(parts["k"]), start, parts["t"])


def index_signals(root: str, days: list, trend: rtp.Trend15, wanted: set[str]) -> dict[str, list]:
    """The runner's hook: CUSTOM (the grid), CUSTOM_CARRY, LIT (the four literature rules); each with its mirror."""
    out: dict[str, list] = {}
    if not ({"CUSTOM", "CUSTOM_CARRY", "LIT"} & wanted):
        return out
    norms, rvf = SlotNorm(days), rv_forecast(days)
    if "CUSTOM" in wanted:
        for k in GRID_INDEX["k"]:
            for s in GRID_INDEX["start"]:
                for t in GRID_INDEX["target"]:
                    out[index_rule(k, s, t)] = custom_index(days, root, trend, norms, rvf, k, s, t)
    if "CUSTOM_CARRY" in wanted:
        out["CUSTOM_CARRY"] = custom_carry(days, root, trend, norms, rvf)
    if "LIT" in wanted:
        out["LIT_LAST30"] = lit_last30(days, root, SlotNorm(days, ref="prev"), rvf)
        out["LIT_NOISE_AREA"] = lit_noise_area(days, root, norms, rvf)
        out["LIT_ORB5_BIG"] = lit_orb5_big(days, root, rvf)
        out["LIT_ORB60"] = lit_orb60(days, root, rvf)
    for name in [n for n in out if n != "CUSTOM_CARRY"]:
        out[name + MIRROR] = [mirror(s) for s in out[name]]
    return out


# -- stocks --
def stock_rule(k: float, target: str) -> str:
    return f"CUSTOM_STK|k={k}|t={target}"


def stock_triggers(sym: str, days: list, nifty: dict, k: float, start: str = NOISE_FIRST, norms: SlotNorm | None = None,
                   rvf: dict | None = None) -> list[dict]:
    """CUSTOM-STOCK trigger on one stock's 5-minute bars: the trend-day test on its own norm, the stock ahead of
    NIFTY since the open on that side (relative strength) and NIFTY's own day on that side. Score = the relative move
    in units of the stock's own norm (for the per-session ranking)."""
    norms = norms or SlotNorm(days)
    rvf = rv_forecast(days) if rvf is None else rvf
    out = []
    for d in days:
        nd = nifty.get(d.day)
        if nd is None or not d.c5:
            continue
        o = d.c5[0].open
        box = {}

        def agree(sg, ca, z, _nd=nd, _o=o, _box=box):
            mm = rtp.market_move(_nd, ca)
            if mm is None or sg * mm <= 0:
                return False
            c = next(x for x in d.c5 if x.at + rtp.STEP == ca)
            rel = (c.close - _o) / _o * 100 - mm
            _box["rel"] = rel
            return sg * rel > 0
        got = trend_day_trigger(d, norms.by_day.get(d.day), k, start, agree)
        if got is None:
            continue
        c, sg, z, cl, n = got
        norm_pct = n / o * 100
        out.append({"sym": sym, "day": d.day, "close_at": c.at + rtp.STEP, "side": "CE" if sg > 0 else "PE",
                    "spot": c.close, "inv": o + sg * k * n, "k": k, "score": abs(box["rel"]) / norm_pct if norm_pct else 0,
                    "rel": box["rel"], "z": z, "rv_fc": rvf.get(d.day)})
    return out


def stock_groups(ranges: dict[str, float]) -> dict[str, str]:
    """Volatility class by the stock's median daily range % in 2018-2019 (inside every training fold): terciles."""
    names = sorted(ranges, key=ranges.get)
    n = len(names)
    return {s: ("vol_low" if i < n / 3 else "vol_mid" if i < 2 * n / 3 else "vol_high") for i, s in enumerate(names)}


def cash_row(sig: dict, d: rtp.Day, costs) -> dict | None:
    """The stock-buy (cash, intraday) variant of a CE trigger: buy at the trigger close, stop at the band level on the
    5-minute bars (stop first; an open through fills at the open), sell at the last bar's close; Rs 1,00,000; dated
    equity_intraday charges. Spread / slippage are NOT measured for cash here: base = 0.02 % a side, stress = 0.10 % a
    side (labelled assumptions)."""
    import option_charges
    entry, stop = sig["spot"], sig["inv"]
    if not stop < entry:
        return None
    px, res = None, "TIME"
    bars = [b for b in d.m1 if b.ts >= sig["close_at"]]
    for b in bars:
        if b.open <= stop:
            px, res = b.open, "STOP"
            break
        if b.low <= stop:
            px, res = stop, "STOP"
            break
    if px is None:
        if not bars:
            return None
        px = bars[-1].close
    qty = 100000.0 / entry
    block = (option_charges.schedule_for(costs, d.day)[0] or {}).get("equity_intraday")
    fee = option_charges.tariff_round_trip(entry, px, qty, "BUY", block, "equity_intraday")
    if fee is None:
        return None
    gross = (px - entry) * qty - fee["total"]
    return {"state": "PRICED", "base": {"result": res, "net": round(gross - 2 * 20.0, 2)},
            "stress": {"net": round(gross - 2 * 100.0, 2)}, "risk_pct": round((entry - stop) / entry * 100, 2)}


def run_stocks(out: Path, limit: int | None = None, span: tuple[str, str] | None = None) -> dict:
    """CUSTOM-STOCK over the development sessions on today's F&O stocks (survivorship: said on every figure): triggers
    per stock, the STOCK_PER_SIDE largest relative moves per session and side kept per k, each priced as the ATM option
    (em / close targets) with its mirror, and the CE ones also as a cash buy."""
    import option_charges
    from backtest.core import data_root, engine, file_name, load_config
    from backtest.core.data import Cache
    from backtest.tools.index_study_common import development_windows
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    out.mkdir(parents=True, exist_ok=True)
    config = load_config()
    cache = Cache(data_root(config), config)
    ctx = engine.Context(config, cache)
    nifty_m1 = cache.bars("minute", INDEX_SPOT_NAMES["NIFTY"])
    windows = development_windows(sorted({b.ts.date().isoformat() for b in nifty_m1}))
    dev = windows["development"]
    if span:
        dev = {s for s in dev if span[0] <= s <= span[1]}
    calendar = sorted({b.ts.date() for b in nifty_m1})
    nifty = {d.day: d for d in rtp.build_days(nifty_m1, dev)}
    del nifty_m1
    indices = set(INDEX_SPOT_NAMES) | set(INDEX_SPOT_NAMES.values())
    folder = Path(data_root(config)) / "backtest" / "5minute"
    have5 = {p.name for p in folder.iterdir()} if folder.is_dir() else set()
    fo = [u for u in sorted(u for u in cache.contracts() if u not in indices) if file_name(u) in have5][:limit]
    cands, ranges = [], {}
    for i, sym in enumerate(fo):
        days = rtp.stock_days(cache.bars("5minute", sym), dev)
        early = [(max(b.high for b in d.m1) - min(b.low for b in d.m1)) / d.m1[0].open * 100
                 for d in days if d.day.year in (2018, 2019) and d.m1 and d.m1[0].open]
        if len(early) >= 200:
            ranges[sym] = statistics.median(early)
        norms, rvf = SlotNorm(days), rv_forecast(days)
        for k in GRID_STOCK["k"]:
            cands += stock_triggers(sym, days, nifty, k, norms=norms, rvf=rvf)
        if i % 25 == 0:
            print("custom stocks", i, sym, len(cands), flush=True)
    groups = stock_groups(ranges)
    by: dict = defaultdict(list)
    for c in cands:
        by[(c["day"], c["side"], c["k"])].append(c)
    chosen = []
    for key in sorted(by):
        chosen += sorted(by[key], key=lambda c: -c["score"])[:STOCK_PER_SIDE]
    per_sym: dict = defaultdict(list)
    for c in chosen:
        per_sym[c["sym"]].append(c)
    costs = option_charges.load_costs()
    n = 0
    with (out / "signals_priced.jsonl").open("a", encoding="utf-8") as sink:
        for sym, items in sorted(per_sym.items()):
            days = {d.day: d for d in rtp.stock_days(cache.bars("5minute", sym), dev)}
            group = groups.get(sym, "late_listed")
            try:
                model = rtp.OptionModel(ctx, sym, sym, calendar)
            except Exception as exc:  # noqa: BLE001 - recorded, never silent
                for c in items:
                    sink.write(json.dumps({"rule": stock_rule(c["k"], "em"), "root": "STOCK", "symbol": sym,
                                           "session": c["day"].isoformat(), "side": c["side"], "state": "UNPRICED",
                                           "group": group, "why": f"{type(exc).__name__}: {exc}"[:200]}) + "\n")
                continue
            for c in items:
                tags = (f"z={c['z']:.2f}", f"rv_fc={c['rv_fc']}", f"group={group}", f"rel={c['rel']:.2f}")
                for t in GRID_STOCK["target"]:
                    sig = rtp.Signal(stock_rule(c["k"], t), sym, c["day"], c["close_at"], c["side"], c["spot"], c["inv"],
                                     strike="atm", target=signal_target(t), risk_cap=RISK_CAP, tags=tags)
                    for s in (sig, mirror(sig)):
                        row = model.price(s, days[c["day"]], models=("base", "stress"))
                        row.pop("exits", None)
                        row.pop("limit_retrace", None)
                        row.update({"rule": s.rule, "root": "STOCK", "symbol": sym, "group": group,
                                    "session": c["day"].isoformat(), "side": s.side, "close_at": c["close_at"].isoformat()})
                        sink.write(json.dumps(row, default=str) + "\n")
                        n += 1
                if c["side"] == "CE":
                    cr = cash_row(c, days[c["day"]], costs)
                    if cr:
                        sink.write(json.dumps({**cr, "rule": f"CUSTOM_STK_CASH|k={c['k']}", "root": "STOCK", "symbol": sym,
                                               "group": group, "session": c["day"].isoformat(), "side": "BUY",
                                               "close_at": c["close_at"].isoformat(), "tags": list(tags)}) + "\n")
                        n += 1
    facts = {"label": LABEL + "; stocks: today's F&O list (survivorship)", "fo_stocks": len(fo), "candidates": len(cands),
             "chosen": len(chosen), "rows": n, "groups": {g: sum(1 for v in groups.values() if v == g) for g in set(groups.values())}}
    (out / "run_facts_custom_stocks.json").write_text(json.dumps(facts, indent=1, default=str), encoding="utf-8")
    return facts


# -- walk-forward analysis --
def tag(row: dict, key: str):
    for t in row.get("tags") or []:
        if isinstance(t, str) and t.startswith(key + "="):
            v = t.split("=", 1)[1]
            try:
                return float(v)
            except ValueError:
                return v
    return None


def iv_ok(row: dict, mode: str) -> bool:
    if mode == "any":
        return True
    iv, fc = row.get("iv"), tag(row, "rv_fc")
    return iv is not None and isinstance(fc, float) and fc > 0 and iv / fc <= IV_RATIO_MAX


def priced(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("state") == "PRICED" and (r.get("base") or {}).get("net") is not None]


def variants(grid: dict, rule_of) -> list[tuple[str, str, str]]:
    """[(name, rule, iv mode)] for a grid; ``rule_of(**grid values except iv)`` -> the signal rule."""
    keys = [k for k in grid if k != "iv"]
    out = []

    def rec(i, chosen):
        if i == len(keys):
            for iv in grid["iv"]:
                r = rule_of(**chosen)
                out.append((f"{r}|iv={iv}", r, iv))
            return
        for v in grid[keys[i]]:
            rec(i + 1, {**chosen, keys[i]: v})
    rec(0, {})
    return out


def folds(sessions: list[str], first_test: str = "2020-01-01", step: int = 250, embargo: int = 2) -> list[tuple]:
    """Expanding purged walk-forward on the development sessions (backtest.splits.walk_forward): the first test
    session is ``first_test``; each fold tests ``step`` sessions; ``embargo`` sessions dropped before each test."""
    from backtest.splits import walk_forward
    dev = sorted(set(sessions))
    start = next((i for i, s in enumerate(dev) if s >= first_test), len(dev))
    return walk_forward(dev, min_train=start, step=step, exclude_holdout=False, embargo=embargo)


def walk_cell(rows_by_rule: dict, vs: list[tuple], sessions: list[str], keep, criterion: str = "t") -> dict:
    """One cell (``keep(row)`` selects its rows): per fold choose the variant with the best TRAIN score (``criterion``
    "t" = the session-clustered t of the base net, v1; "mean" = the mean base net, round 1, which chased thin
    high-mean variants) among those with >= TRAIN_MIN_TRADES trades and a positive mean (none = the cell abstains that
    fold), apply it to TEST. Returns the
    out-of-sample rows, the paired mirror differences and the choices; plus the final choice on all sessions."""
    def rows_of(rule, iv, ss):
        return [r for r in priced(rows_by_rule.get(rule, [])) if keep(r) and r["session"] in ss and iv_ok(r, iv)]

    def choose(train):
        best = None
        for name, rule, iv in vs:
            rr = rows_of(rule, iv, train)
            if len(rr) < TRAIN_MIN_TRADES:
                continue
            m = statistics.fmean(r["base"]["net"] for r in rr)
            score = m if criterion == "mean" else (rtp.clustered_t([r["base"]["net"] for r in rr], [r["session"] for r in rr]) or 0.0)
            if m > 0 and (best is None or score > best[5]):
                best = (m, name, rule, iv, len(rr), score)
        return best
    oos, diffs, dsess, picks = [], [], [], []
    for train, test in folds(sessions):
        tr, te = set(train), set(test)
        best = choose(tr)
        if best is None or best[0] <= 0:
            picks.append({"test_from": test[0], "test_to": test[-1], "choice": None,
                          "train_mean": None if best is None else round(best[0], 1)})
            continue
        _, name, rule, iv, n, _score = best
        got = rows_of(rule, iv, te)
        oos += got
        mir = {(r.get("symbol") or r["root"], r["session"], r.get("close_at")): r for r in priced(rows_by_rule.get(rule + MIRROR, []))}
        for r in got:
            m = mir.get((r.get("symbol") or r["root"], r["session"], r.get("close_at")))
            if m is not None:
                diffs.append(r["base"]["net"] - m["base"]["net"])
                dsess.append(r["session"])
        picks.append({"test_from": test[0], "test_to": test[-1], "choice": name, "train_mean": round(best[0], 1),
                      "train_n": n, "test_n": len(got)})
    final = choose(set(sessions))
    return {"oos": oos, "diffs": diffs, "diff_sessions": dsess, "picks": picks,
            "final": None if final is None else {"variant": final[1], "train_mean_all_dev": round(final[0], 1), "n": final[4]}}


def cell_report(res: dict, capital: float = 200000.0) -> dict:
    from backtest.quant.permutation import sign_flip_test
    st = rtp.stats_of(res["oos"], capital)
    years: dict = defaultdict(list)
    for r in res["oos"]:
        years[r["session"][:4]].append(r["base"]["net"])
    st["by_year"] = {y: {"n": len(v), "mean": round(statistics.fmean(v), 1)} for y, v in sorted(years.items())}
    if len(res["diffs"]) >= 10:
        p = sign_flip_test(res["diffs"], res["diff_sessions"], seed=7)
        st["vs_mirror"] = {"n": len(res["diffs"]), "mean_diff": round(statistics.fmean(res["diffs"]), 1), "p": p.get("p")}
    st["picks"] = res["picks"]
    st["final"] = res["final"]
    return st


def plain_rule_report(rows: list[dict], mirrors: list[dict], capital: float = 200000.0) -> dict:
    """One fixed rule (no tuning): development stats and the mirror permutation."""
    from backtest.quant.permutation import sign_flip_test
    st = rtp.stats_of(rows, capital)
    mir = {(r.get("symbol") or r["root"], r["session"], r.get("close_at")): r for r in priced(mirrors)}
    d, s = [], []
    for r in priced(rows):
        m = mir.get((r.get("symbol") or r["root"], r["session"], r.get("close_at")))
        if m is not None:
            d.append(r["base"]["net"] - m["base"]["net"])
            s.append(r["session"])
    if len(d) >= 10:
        st["vs_mirror"] = {"n": len(d), "mean_diff": round(statistics.fmean(d), 1), "p": sign_flip_test(d, s, seed=7).get("p")}
    return st


def bonferroni_t(cells: int, alpha: float = 0.05) -> float:
    return round(statistics.NormalDist().inv_cdf(1 - alpha / max(cells, 1)), 2)


def read_rows(path: Path, only: set[str] | None = None) -> dict[str, list[dict]]:
    by: dict = defaultdict(list)
    if path.exists():
        with path.open(encoding="utf-8") as f:
            for line in f:
                if only is not None and not any(f'"rule": "{x}"' in line for x in only):
                    continue
                r = json.loads(line)
                if only is None or r["rule"] in only:
                    r.pop("exits", None)
                    r.pop("limit_retrace", None)
                    by[r["rule"]].append(r)
    return by


def analyse(index_dir: Path | None, stocks_dir: Path | None, extra_dir: Path | None = None) -> dict:
    """``extra_dir``: a rules test program run of the same sessions whose lane / candidate rules (EXPANSION_EMTARGET,
    N3, N5, N6) are reported beside the literature rules (read only; no mirror there)."""
    out: dict = {"label": LABEL, "cells": {}, "literature": {}, "carry": {}}
    if index_dir:
        by = read_rows(index_dir / "signals_priced.jsonl")
        if extra_dir:
            lane = ("EXPANSION_EMTARGET", "N3_SHOCK_PULLBACK", "N5_EXPIRY_MOMENTUM", "N6_GAP_FADE")
            more = read_rows(extra_dir / "signals_priced.jsonl", set(lane))
            for rule in lane:
                by[rule] = more.get(rule, [])
        sessions = sorted({r["session"] for rr in by.values() for r in rr})
        roots = sorted({r["root"] for rr in by.values() for r in rr})
        vs = variants(GRID_INDEX, lambda k, start, target: index_rule(k, start, target)) + [
            (f"{r}|iv={iv}", r, iv) for r in TREND_DAY_RULES for iv in GRID_INDEX["iv"]]
        for root in roots:
            for side in ("CE", "PE"):
                for crit in SELECTIONS:
                    res = walk_cell(by, vs, sessions, lambda r, _a=root, _s=side: r["root"] == _a and r["side"] == _s, crit)
                    out["cells"][f"INDEX|{root}|{side}" + SEL_KEY[crit]] = {**cell_report(res), "variants_tried": len(vs)}
            for rule in ("LIT_LAST30", "LIT_NOISE_AREA", "LIT_ORB5_BIG", "LIT_ORB60", "EXPANSION_EMTARGET", "N3_SHOCK_PULLBACK",
                         "N5_EXPIRY_MOMENTUM", "N6_GAP_FADE"):
                rr = [r for r in by.get(rule, []) if r["root"] == root]
                if rr:
                    mm = [r for r in by.get(rule + MIRROR, []) if r["root"] == root]
                    out["literature"][f"{rule}|{root}"] = plain_rule_report(rr, mm)
            carry = [r for r in by.get("CUSTOM_CARRY", []) if r["root"] == root and r.get("state") == "PRICED"]
            if carry:
                block = {}
                for ex in ("next_open", "next_1200", "next_close"):
                    rows = [{**r, "base": {"result": "TIME", "net": r["overnight_exits"][ex]["net_per_lot"]}, "stress": {"net": None}}
                            for r in carry if (r.get("overnight_exits") or {}).get(ex, {}).get("net_per_lot") is not None]
                    block[ex] = rtp.stats_of(rows, 200000.0)
                out["carry"][root] = block
        out["sessions"] = [sessions[0], sessions[-1], len(sessions)] if sessions else None
    if stocks_dir:
        by = read_rows(stocks_dir / "signals_priced.jsonl")
        sessions = sorted({r["session"] for rr in by.values() for r in rr})
        vs = variants(GRID_STOCK, lambda k, start, target: stock_rule(k, target))
        groups = sorted({r.get("group") for rr in by.values() for r in rr if r.get("group")})
        for g in groups:
            for side in ("CE", "PE"):
                for crit in SELECTIONS:
                    res = walk_cell(by, vs, sessions, lambda r, _g=g, _s=side: r.get("group") == _g and r["side"] == _s, crit)
                    out["cells"][f"STOCK|{g}|{side}" + SEL_KEY[crit]] = {**cell_report(res), "variants_tried": len(vs)}
            cv = [(f"CUSTOM_STK_CASH|k={k}|iv={iv}", f"CUSTOM_STK_CASH|k={k}", iv) for k in GRID_STOCK["k"] for iv in ("any",)]
            res = walk_cell(by, cv, sessions, lambda r, _g=g: r.get("group") == _g)
            out["cells"][f"CASH|{g}|BUY"] = {**cell_report(res), "variants_tried": len(cv)}
        out["stock_sessions"] = [sessions[0], sessions[-1], len(sessions)] if sessions else None
    n_cells = len(out["cells"]) + len(out["literature"]) + sum(len(v) for v in out["carry"].values())
    bar = bonferroni_t(n_cells)
    out["multiple_testing"] = {"cells_tested": n_cells, "bonferroni_t_5pct_one_sided": bar,
                               "variants_tried_total": sum(c["variants_tried"] for c in out["cells"].values())
                               + len(out["literature"]) + sum(len(v) for v in out["carry"].values())}
    for c in out["cells"].values():
        t = c.get("t_clustered")
        c["survives_bonferroni"] = bool(t is not None and t >= bar and c.get("net_base_mean", 0) > 0)
    return out


# -- tuning log (owner: "keep tuning it" back and forth without losing the count of tries) --
TUNING_KEYS = ("version", "date", "cell", "what_changed", "why", "hypothesis", "variants_tried_this_round", "data",
               "baseline", "result_base", "result_stress", "grade", "decision")


def append_tuning(path: Path, entry: dict) -> dict:
    """Append one tuning round. Every key of TUNING_KEYS is required; the cumulative count of variants tried is kept by
    the log itself (never reset), so the multiple-testing bar always uses every try. Returns the written row."""
    missing = [k for k in TUNING_KEYS if k not in entry]
    if missing:
        raise ValueError(f"tuning entry is missing {missing}")
    if "holdout" in json.dumps(entry.get("data", "")).lower() and not entry.get("holdout_read_approved_by_owner"):
        raise ValueError("a tuning round never reads the frozen holdout (16-27 Nov 2026) without the owner's approval")
    path = Path(path)
    prev = 0
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                prev = max(prev, int(json.loads(line).get("variants_tried_cumulative", 0)))
    row = {**entry, "variants_tried_cumulative": prev + int(entry["variants_tried_this_round"])}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m backtest.tools.custom_family")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stocks")
    s.add_argument("--out", required=True)
    s.add_argument("--limit", type=int, default=None)
    s.add_argument("--span", default=None)
    a = sub.add_parser("analyse")
    a.add_argument("--index", default=None)
    a.add_argument("--stocks", default=None)
    a.add_argument("--extra", default=None, help="a rules test program run dir (EXPANSION_EMTARGET, N3, N5, N6)")
    a.add_argument("--out", required=True)
    ns = ap.parse_args(argv)
    if ns.cmd == "stocks":
        print(json.dumps(run_stocks(Path(ns.out), ns.limit, tuple(ns.span.split(",")) if ns.span else None)))
    else:
        res = analyse(Path(ns.index) if ns.index else None, Path(ns.stocks) if ns.stocks else None,
                      Path(ns.extra) if ns.extra else None)
        Path(ns.out).write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
        print(json.dumps(res["multiple_testing"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
