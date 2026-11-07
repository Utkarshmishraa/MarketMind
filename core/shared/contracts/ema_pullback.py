"""The one rule of a pullback to the 20 EMA (owner 7 Nov 2026), used live by the trades service, by the replay and by the
after-close scoring job. Pure: no clock of its own, no network, no service imports (shared only).

Definitions are those fixed before any result was read in the 7 Nov review (ema-pullback-stops.txt, section 0):
  * line: EMA20 of closes, run across sessions, value of the last CLOSED candle; ATR: Wilder 14 of the same timeframe;
  * near: |price - line| <= band x ATR;
  * trend the same way (position gains when the underlying rises; mirrored): EMA20 > EMA50 and EMA20 above its value
    five closed candles ago;
  * failure level: line - band x ATR the wrong way: the level that proves the read wrong.
All of it is UNCALIBRATED as a signal: 7.5 years say a touch is no better than a random time. It starts a read of the
facts and nothing else: it is not an entry, an exit or a gate.

Segment-generic: an option bought or sold, a future, a stock, either side. A leg with no known direction gives None.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, NamedTuple

import shared.session
from shared.contracts import indicators
from shared.contracts.engine_bars import group_by_bucket
from shared.contracts.session_date import IST

TIMEFRAME_MINUTES = {"5m": 5, "15m": 15}


class Candle(NamedTuple):
    at: datetime          # open time, aware
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class Settings:
    band_atr: float
    fast: int
    slow: int
    rising_bars: int
    atr_period: int


def settings_of(cfg: dict[str, Any]) -> Settings:
    trend = cfg["trend"]
    return Settings(float(cfg["band_atr"]), int(trend["fast"]), int(trend["slow"]), int(trend["rising_bars"]),
                    int(cfg["atr_period"]))


def gains_when_underlying(pos: dict[str, Any]) -> int | None:
    """+1 when the leg gains as the underlying rises, -1 when it gains as it falls; None when that cannot be said."""
    side = {"BUY": 1, "SELL": -1}.get(str(pos.get("side") or "").upper())
    if side is None:
        return None
    kind = str(pos.get("kind") or "").upper()
    if kind == "OPTION":
        call = {"CE": 1, "PE": -1}.get(str(pos.get("option_type") or "").upper())
        return None if call is None else side * call
    return side if kind in ("FUTURE", "EQUITY") else None


def bucket_open(at: datetime, minutes: int, schedule=None) -> datetime:
    """The open of the candle holding ``at``, on the session's own grid (shared.session.grid_open, 09:15 anchored)."""
    local = at.astimezone(IST)
    anchor = datetime.combine(local.date(), shared.session.grid_open(local.date(), schedule=schedule), IST)
    steps = int((local - anchor).total_seconds() // (minutes * 60))
    return anchor + timedelta(minutes=minutes * steps)


def closed_candles(rows: Iterable[Any], minutes: int, through: datetime, schedule=None) -> list[Candle]:
    """1-minute rows (shared.contracts.engine_bars.MinuteRow or anything with open_time, open, high, low, close, volume)
    into CLOSED candles of ``minutes``: a candle whose end is after ``through`` is still forming and is left out."""
    ordered = sorted(rows, key=lambda r: r.open_time)
    out = []
    for opened, group in group_by_bucket(ordered, lambda r: r.open_time, lambda t: bucket_open(t, minutes, schedule)):
        if opened + timedelta(minutes=minutes) > through:
            continue
        out.append(Candle(opened, group[0].open, max(r.high for r in group), min(r.low for r in group),
                          group[-1].close, float(sum(r.volume for r in group))))
    return out


def line_state(candles: list[Candle], s: Settings) -> dict[str, Any] | None:
    """Line, ATR and trend at the last closed candle. None until the history reaches them (fails closed: no read)."""
    if len(candles) < max(s.slow, s.atr_period) + s.rising_bars:
        return None
    closes = [c.close for c in candles]
    fast, slow = indicators.ema(closes, s.fast), indicators.ema(closes, s.slow)
    atr = indicators.atr([c.high for c in candles], [c.low for c in candles], closes, s.atr_period)
    earlier = fast[-1 - s.rising_bars]
    if fast[-1] is None or slow[-1] is None or atr[-1] is None or earlier is None or atr[-1] <= 0:
        return None
    trend = 1 if fast[-1] > slow[-1] and fast[-1] > earlier else -1 if fast[-1] < slow[-1] and fast[-1] < earlier else 0
    return {"line": fast[-1], "slow": slow[-1], "atr": atr[-1], "trend": trend, "candle": candles[-1]}


def near(state: dict[str, Any] | None, price: float | None, direction: int | None, s: Settings) -> dict[str, Any] | None:
    """The trigger on a known line state: price within the band of the line in a trend the leg's way; None otherwise."""
    if state is None or price is None or direction not in (1, -1) or state["trend"] != direction:
        return None
    distance = price - state["line"]
    if abs(distance) > s.band_atr * state["atr"]:
        return None
    return {**state, "price": price, "direction": direction, "distance_atr": distance / state["atr"],
            "failure_level": state["line"] - direction * s.band_atr * state["atr"]}


def trigger(price: float | None, direction: int | None, candles: list[Candle], s: Settings) -> dict[str, Any] | None:
    return near(line_state(candles, s), price, direction, s)


def score(read: dict[str, Any], session_candles: dict[date, list[Candle]], session_prices: dict[date, float | None],
          sessions: tuple[date, date, date], today: date) -> dict[str, Any]:
    """What happened after a read, as far as ``today`` (a closed session) knows. ``read``: its trigger time, failure level
    and direction; ``sessions``: its day and the next two. Held = no 5-minute close beyond the failure level from the
    trigger on, cumulative: broken on the day stays broken after. A session with no candles stays unknown (None), never
    held. Complete once the second next session has closed; the job then stops asking."""
    trigger_at, level, direction = read["trigger_at"], read["failure_level"], read["direction"]
    out: dict[str, Any] = {"price_at_read": read.get("price_at_read"), "lot_size": read.get("lot_size"),
                           "gains_when_price": read.get("gains_when_price"), "failure_level": level}
    held: bool | None = True
    for key, price_key, session in zip(("held_day", "held_next", "held_second"),
                                       ("price_day_close", "price_next_close", "price_second_close"), sessions):
        if session > today:
            out[key], out[price_key] = None, None
            continue
        candles = [c for c in session_candles.get(session) or [] if c.at >= trigger_at]
        if held is not False:
            if not candles:
                held = None
            elif any(direction * (c.close - level) < 0 for c in candles):
                held = False
        out[key], out[price_key] = held, session_prices.get(session)
    out["complete"] = sessions[2] <= today
    return out
