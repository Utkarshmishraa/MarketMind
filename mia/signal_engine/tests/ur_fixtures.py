"""Builders for the T-643 user-rule tests (not a test module). Hand-built bars on real session dates (CAS era:
the INDEX / CM_CAS continuous session is 09:15-15:15 from config/session_schedule.yaml)."""
from __future__ import annotations

import copy
from datetime import date, datetime, timedelta, timezone

import yaml

from signal_engine.config import MIA_ROOT
from signal_engine.types import Bar
from signal_engine.user_rules import loader

IST = timezone(timedelta(hours=5, minutes=30), "IST")
DAY = date(2026, 10, 6)                                   # Tuesday
HIST_DAYS = [date(2026, 9, 23), date(2026, 9, 24), date(2026, 9, 25), date(2026, 9, 28), date(2026, 9, 29),
             date(2026, 9, 30), date(2026, 10, 1), date(2026, 10, 5)]     # 8 sessions x 24 = 192 fifteen-minute candles


def t(day: date, hh: int, mm: int) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def committed_raw() -> dict:
    return yaml.safe_load((MIA_ROOT / "config" / "user_rules.yaml").read_text(encoding="utf-8"))


def ruleset(instrument: str = "NIFTY 50", segment: str = "INDEX", enabled: bool = True, **rule_overrides):
    """The committed V1-V3 with the switch and instrument replaced (and optional per-rule key overrides)."""
    raw = copy.deepcopy(committed_raw())
    raw["user_rules"]["enabled"] = enabled
    for r in raw["rules"]:
        r["instrument"] = instrument
        r["session_segment"] = segment
        for k, v in rule_overrides.items():
            r[k] = v
    return loader.parse(raw)


def bar15(day: date, hh: int, mm: int, o: float, h: float, l: float, c: float, sym: str = "NIFTY 50") -> Bar:  # noqa: E741
    return Bar(sym, "15m", t(day, hh, mm), o, h, l, c, 0, "TICKS", 0)


def history15(slope: float = 0.05, start: float = 100.0, sym: str = "NIFTY 50") -> list[Bar]:
    """A steady up (slope > 0) or down (slope < 0) trend with small candles: ATR about 0.2-0.3."""
    out, px = [], start
    for d in HIST_DAYS:
        for k in range(24):
            ts = t(d, 9, 15) + timedelta(minutes=15 * k)
            o, c = px, px + slope
            out.append(Bar(sym, "15m", ts, o, max(o, c) + 0.1, min(o, c) - 0.1, c, 0, "HIST", 0))
            px = c
    return out


def minutes(day: date, start: datetime, closes: list[float], sym: str = "NIFTY 50", wick: float = 0.02,
            first_open: float | None = None) -> list[Bar]:
    """Consecutive 1m bars from ``start``: open = previous close, high/low = body +/- wick."""
    out, prev = [], first_open if first_open is not None else closes[0]
    for i, c in enumerate(closes):
        ts = start + timedelta(minutes=i)
        out.append(Bar(sym, "1m", ts, prev, max(prev, c) + wick, min(prev, c) - wick, c, 0, "TICKS", 0))
        prev = c
    return out


def history_1m(start: float = 90.0, slope: float = 0.01, sym: str = "NIFTY 50") -> list[Bar]:
    out, px = [], start
    for d in HIST_DAYS:
        closes = [px + slope * (i + 1) for i in range(360)]
        out.extend(minutes(d, t(d, 9, 15), closes, sym, first_open=px))
        px = closes[-1]
    return out
