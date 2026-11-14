"""T-3231 published rules, batch 2 (owner 13 Nov 2026 00:40, see backtest/tools/published_rules.py): calendar and session rules with
published evidence, as rows of the nightly research rule library. RESEARCH ONLY, NOT CERTIFIED: no Kite call, never an idea, an alert or an
order; nothing live reads this module.

Each rule is its pre-registration (backtest/studies/t3231_pub_<rule>_preregistration.json, written 13 Nov 2026 before any figure existed);
``RULES`` holds the same values and ``test_t3231_published_rules`` keeps the two equal. The trade path is published_rules' (``walk``, one trade
at a time); this module's rule version includes that module's source (``version_of``).

Time-aware (CLAUDE.md): which day is a session, the session before or after one, a holiday and a full session's length come only from the
one session owner (``RuleInput.schedule``, shared.session: ``is_trading_day``, ``session_minutes``). A day the schedule does not know
(``is_trading_day`` None: before 2017 in today's calendar file) gives no signal (fail closed), and a needed session missing from the stored
bars (a development cut) gives no trade, never a substitute day.

Rules (sources, URLs and retrieved dates in the pre-registrations):
  turn_of_month       long at the close of the session ``entry_before`` sessions before the month's last one (2 = day -2), out at the close
                      of the ``exit_after``-th session of the next month (McConnell and Xu 2008: the last day and the first three).
  pre_holiday         long at the close of the session before the last session ahead of a weekday market holiday, out at that last
                      session's close (Ariel 1990; Lakonishok and Smidt 1988).
  overnight           two lines: ``overnight`` long from a close to the next session's open; ``intraday`` long from an open to the same
                      close (Lou, Polk and Skouras 2019; Cooper, Cliff and Gulen 2008). Neighbours: only after an up close, only after a
                      down close.
  gap_fade            a session opening ``gap`` % or more above (below) the previous close: short (long) at the open, out at the previous
                      close if reached, else at the close (a day trade).
  intraday_momentum   the first half hour's return (previous close to the close of the session's 6th 5-minute candle) sets the side of
                      the last half hour: in at the close of the 7th candle from the end, out at the session's last close (Gao, Han, Li
                      and Zhou 2018). Full sessions only (the schedule's minutes / 5 candles).
  camarilla           the previous session's H, L, C give H3 / L3 = C +/- 1.1 x (H - L) / 4 and H4 / L4 = C +/- 1.1 x (H - L) / 2; a session
                      opening between L3 and H3: ``breakout`` the first candle closing above H4 (under L4): in at the next candle's open,
                      stop H3 (L3); ``fade`` the first candle reaching H3 and closing back under it: short at the next open, stop H4,
                      target L3 (long: the mirror at L3); out at the session's last close at the latest.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import shared.session
from backtest import research_rules as rr
from backtest.tools import published_rules as pub

DAY = "day"
SEGMENT = "CM_CAS"
MAX_GAP_DAYS = 10     # how far the schedule is searched for the session before or after a day (the longest NSE closure is shorter)


@dataclass(frozen=True)
class Rule:
    name: str
    primary: dict
    neighbours: dict
    lines: tuple
    events: object                    # (inp, params, reading) -> list[dict]
    intraday: bool = False
    extra: dict = field(default_factory=dict)


def version_of(row: dict) -> str:
    """The shared trade path lives in published_rules: its source is part of this module's rules (a change there is a new version)."""
    raw = Path(pub.__file__).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()[:12]


# ------------------------------------------------------------------------------------------------- the schedule's sessions

def _step_session(schedule, day: date, step: int) -> date | None:
    """The session ``step`` (+1 / -1) from ``day`` by the schedule; None when a day on the way is unknown."""
    if schedule is None:
        return None
    d = day
    for _ in range(MAX_GAP_DAYS):
        d += timedelta(days=step)
        answer = schedule.is_trading_day(d)
        if answer is None:
            return None
        if answer:
            return d
    return None


def _sessions_from(schedule, day: date, count: int, step: int = 1) -> date | None:
    d = day
    for _ in range(count):
        d = _step_session(schedule, d, step)
        if d is None:
            return None
    return d


def _known(schedule, day: date) -> bool:
    return schedule is not None and schedule.is_trading_day(day) is True


def _index(bars) -> dict:
    return {b.session: i for i, b in enumerate(bars)}


def _event(inp, line: str, reading: str, side: int, signal_day, entry_day, entry: float, exit_price: float | None, outcome: str,
           stop=None, target=None, exit_day=None) -> dict | None:
    if not inp.scored(signal_day):
        return None
    gross = None if exit_price is None else side * (exit_price / entry - 1) * 100
    return rr.event(line, reading, side, signal_day, entry_day, entry, stop, target, gross, outcome, entry, exit_price,
                    exit_day=exit_day if exit_price is not None else None)


# ------------------------------------------------------------------------------------------------- day rules

def turn_of_month(inp: rr.RuleInput, p: dict, reading: str) -> list[dict]:
    bars, at, sch, out = inp.daily, _index(inp.daily), inp.schedule, []
    for i, b in enumerate(bars):
        d = b.session
        if not _known(sch, d):
            continue
        last = _sessions_from(sch, d, p["entry_before"] - 1)       # the month's last session, if d is day -entry_before
        after = _step_session(sch, last, 1) if last else None
        if last is None or after is None or (last.year, last.month) != (d.year, d.month) or after.month == d.month:
            continue
        exit_day = _sessions_from(sch, last, p["exit_after"])
        if exit_day is None:
            continue
        if exit_day not in at:
            if exit_day > bars[-1].session:
                ev = _event(inp, "day|long", reading, 1, d, d, float(b.close), None, "OPEN")
                out += [ev] if ev else []
            continue
        ev = _event(inp, "day|long", reading, 1, d, d, float(b.close), float(bars[at[exit_day]].close), "TIME", exit_day=exit_day)
        out += [ev] if ev else []
    return out


def pre_holiday(inp: rr.RuleInput, p: dict, reading: str) -> list[dict]:
    bars, at, sch, out = inp.daily, _index(inp.daily), inp.schedule, []
    for b in bars:
        d = b.session
        if not _known(sch, d):
            continue
        nxt = d + timedelta(days=1)
        while sch.day_state(nxt) == shared.session.WEEKEND:
            nxt += timedelta(days=1)
        if sch.day_state(nxt) != shared.session.HOLIDAY:   # the next non-weekend day is a session (or unknown): not a pre-holiday
            continue
        before = _step_session(sch, d, -1)
        if before is None or before not in at:
            continue
        exit_day = d if p["hold"] == "pre_holiday" else _step_session(sch, d, 1)
        if exit_day is None:
            continue
        entry = float(bars[at[before]].close)
        if exit_day not in at:
            if exit_day > bars[-1].session:
                ev = _event(inp, "day|long", reading, 1, before, before, entry, None, "OPEN")
                out += [ev] if ev else []
            continue
        ev = _event(inp, "day|long", reading, 1, before, before, entry, float(bars[at[exit_day]].close), "TIME", exit_day=exit_day)
        out += [ev] if ev else []
    return out


def overnight(inp: rr.RuleInput, p: dict, reading: str) -> list[dict]:
    bars, sch, out = inp.daily, inp.schedule, []
    for i, b in enumerate(bars):
        d = b.session
        prev_ok = i >= 1 and _step_session(sch, d, -1) == bars[i - 1].session
        if p["after"] != "any":
            if not prev_ok:
                continue
            up = float(b.close) > float(bars[i - 1].close)
            if (p["after"] == "up") != up:
                continue
        if i + 1 < len(bars) and _step_session(sch, d, 1) == bars[i + 1].session:
            ev = _event(inp, "day|overnight", reading, 1, d, d, float(b.close), float(bars[i + 1].open), "OPEN_NEXT",
                        exit_day=bars[i + 1].session)
            out += [ev] if ev else []
        if p["after"] == "any" or prev_ok:
            if _known(sch, d):
                ev = _event(inp, "day|intraday", reading, 1, d, d, float(b.open), float(b.close), "CLOSE", exit_day=d)
                out += [ev] if ev else []
    return out


def gap_fade(inp: rr.RuleInput, p: dict, reading: str) -> list[dict]:
    bars, sch, out = inp.daily, inp.schedule, []
    for i in range(1, len(bars)):
        b, prev = bars[i], bars[i - 1]
        if _step_session(sch, b.session, -1) != prev.session:
            continue
        o, pc = float(b.open), float(prev.close)
        gap = (o / pc - 1) * 100
        if abs(gap) < p["gap"]:
            continue
        side = -1 if gap > 0 else 1
        reached = float(b.low) <= pc if side < 0 else float(b.high) >= pc
        ev = _event(inp, f"day|{pub.SIDES[side]}", reading, side, b.session, b.session, o, pc if reached else float(b.close),
                    "TARGET" if reached else "CLOSE", target=pc, exit_day=b.session)
        out += [ev] if ev else []
    return out


# ------------------------------------------------------------------------------------------------- intraday rules

def _full(sch, day: date, bars, minutes: int) -> bool:
    try:
        total = sch.session_minutes(day, SEGMENT) if sch is not None else None
    except Exception:  # noqa: BLE001 - an unknown day is no full session (fail closed)
        return False
    return bool(total) and len(bars) == total // minutes


def intraday_momentum(inp: rr.RuleInput, p: dict, reading: str) -> list[dict]:
    days, sch, out = sorted(inp.intraday or {}), inp.schedule, []
    m = inp.bar_minutes or 5
    first_n, last_n = 30 // m, 30 // m
    for k, day in enumerate(days):
        bars = inp.intraday[day]
        if not _full(sch, day, bars, m) or len(bars) <= first_n + last_n:
            continue
        if p["overnight"]:
            if k == 0 or _step_session(sch, day, -1) != days[k - 1]:
                continue
            base = float(inp.intraday[days[k - 1]][-1].close)
        else:
            base = float(bars[0].open)
        r1 = (float(bars[first_n - 1].close) / base - 1) * 100
        if r1 == 0 or abs(r1) < p["min_abs_pct"]:
            continue
        side = 1 if r1 > 0 else -1
        entry, exit_price = float(bars[-last_n - 1].close), float(bars[-1].close)
        ev = _event(inp, f"last30|{pub.SIDES[side]}", reading, side, day, day, entry, exit_price, "CLOSE")
        out += [ev] if ev else []
    return out


def camarilla(inp: rr.RuleInput, p: dict, reading: str) -> list[dict]:
    from backtest.core.data import resample
    daily = _index(inp.daily)
    sch, out = inp.schedule, []
    for day in sorted(inp.intraday or {}):
        before = _step_session(sch, day, -1)
        if before is None or before not in daily:
            continue
        pb = inp.daily[daily[before]]
        rng, c = float(pb.high) - float(pb.low), float(pb.close)
        h3, l3, h4, l4 = c + 1.1 * rng / 4, c - 1.1 * rng / 4, c + 1.1 * rng / 2, c - 1.1 * rng / 2
        bars = inp.intraday[day] if p["candle"] == inp.bar_minutes else resample(inp.intraday[day], p["candle"])
        if not bars or not (l3 < float(bars[0].open) < h3):
            continue
        setups = {("breakout", 1): None, ("breakout", -1): None, ("fade", 1): None, ("fade", -1): None}
        for i, b in enumerate(bars[:-1]):
            close = float(b.close)
            for kind, side in setups:
                if setups[(kind, side)] is not None:
                    continue
                if kind == "breakout" and side * (close - (h4 if side > 0 else l4)) > 0:
                    setups[(kind, side)] = (i, h3 if side > 0 else l3, None)
                elif kind == "fade" and side < 0 and float(b.high) >= h3 and close < h3:
                    setups[(kind, side)] = (i, h4, l3)
                elif kind == "fade" and side > 0 and float(b.low) <= l3 and close > l3:
                    setups[(kind, side)] = (i, l4, h3)
        for (kind, side), hit in setups.items():
            if hit is None:
                continue
            i, stop, target = hit
            sig = pub.Signal(i, i + 1, side, float(bars[i + 1].open), stop=stop if p["stop"] else None, target=target,
                             max_hold=len(bars) - (i + 1))
            j, price, outcome = pub.walk(sig, bars)
            ev = _event(inp, f"{kind}|{pub.SIDES[side]}", reading, side, day, day, sig.price, price, outcome, sig.stop, target)
            out += [ev] if ev else []
    return out


RULES = {r.name: r for r in (
    Rule("turn_of_month", {"entry_before": 2, "exit_after": 3}, {"exit day +2": {"exit_after": 2}, "entry day -3": {"entry_before": 3}},
         ("day|long",), turn_of_month),
    Rule("pre_holiday", {"hold": "pre_holiday"}, {"hold over the holiday": {"hold": "post_holiday"}}, ("day|long",), pre_holiday),
    Rule("overnight", {"after": "any"}, {"after an up close": {"after": "up"}, "after a down close": {"after": "down"}},
         ("day|overnight", "day|intraday"), overnight),
    Rule("gap_fade", {"gap": 0.5}, {"gap 0.3": {"gap": 0.3}, "gap 1.0": {"gap": 1.0}}, ("day|long", "day|short"), gap_fade),
    Rule("intraday_momentum", {"overnight": True, "min_abs_pct": 0.0}, {"no overnight": {"overnight": False},
                                                                       "first half hour 0.5 %+": {"min_abs_pct": 0.5}},
         ("last30|long", "last30|short"), intraday_momentum, intraday=True),
    Rule("camarilla", {"candle": 5, "stop": True}, {"15-min candles": {"candle": 15}, "no stop": {"stop": False}},
         ("breakout|long", "breakout|short", "fade|long", "fade|short"), camarilla, intraday=True),
)}


def run(inp: rr.RuleInput, rule: Rule) -> list[dict]:
    if rule.intraday and not inp.intraday:
        return []
    out = []
    for reading, p in pub.readings(rule, inp.wants).items():
        out += rule.events(inp, p, reading)
    return out


def _detector(rule: Rule):
    def detect(inp: rr.RuleInput) -> list[dict]:
        return run(inp, rule)
    detect.tries = [(line, r) for line in rule.lines for r in (rr.PRIMARY, *rule.neighbours)]
    return detect


# The registry's detectors: ``rule_<name>`` (one per rule; its rows name the universe).
DETECTORS = {f"rule_{r.name}": _detector(r) for r in RULES.values()}
globals().update(DETECTORS)
