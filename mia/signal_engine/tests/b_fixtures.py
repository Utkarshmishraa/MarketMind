"""Shared builders for the agent-B tests (indicators, rules, state). Not a test module."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

import yaml

from signal_engine.config import DEFAULT_CONFIG, parse_config
from signal_engine.types import Bar, MarketContext, Snapshot

IST = timezone(timedelta(hours=5, minutes=30))
DAY = datetime(2026, 10, 6, tzinfo=IST)           # a Tuesday


def make_cfg(**overrides):
    """The committed signal_engine.yaml with dotted-path overrides, e.g. make_cfg(**{"rules.atr.min_pct_of_price": 9.0})."""
    raw = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))
    for dotted, value in overrides.items():
        node = raw
        parts = dotted.split(".")
        for p in parts[:-1]:
            node = node[p]
        node[parts[-1]] = value
    return parse_config(raw)


def at(hh: int, mm: int, ss: int = 0, day: datetime = DAY) -> datetime:
    return day.replace(hour=hh, minute=mm, second=ss)


# --- a CE-oriented bar description; PE fixtures are produced by mirroring prices through 200 -----------------------
MIRROR_CENTRE = 200.0


def _m(x: Optional[float], mirror: bool) -> Optional[float]:
    return x if (x is None or not mirror) else MIRROR_CENTRE - x


def _mr(x: Optional[float], mirror: bool) -> Optional[float]:
    return x if (x is None or not mirror) else 100.0 - x


def bar_spec(o=105.0, h=106.0, l=104.5, c=105.5, v=1000, rsi=60.0, atr=10.0, ema44=100.0, vol_ma=1000.0) -> dict:
    return dict(o=o, h=h, l=l, c=c, v=v, rsi=rsi, atr=atr, ema44=ema44, vol_ma=vol_ma)


def quiet_bar(**kw) -> dict:
    """Uptrend bar well above EMA44+tolerance (no touch), RSI 60."""
    return bar_spec(**kw)


def trigger_bar(**kw) -> dict:
    """Textbook trigger candle under the default config (ATR 10, EMA44 100): body 0.9 ATR, 82% of range, close at 91%
    of range, 1.1 ATR above EMA44, low touches the EMA, volume 1.7x, RSI crossing up through 50."""
    base = dict(o=102.0, h=112.0, l=101.0, c=111.0, v=1700, rsi=51.0)
    base.update(kw)
    return bar_spec(**base)


def build_ctx(specs: list[dict], ts_close: datetime, *, mirror: bool = False, snap15_ema200: Optional[float] = 90.0,
              snap60_rsi: Optional[float] = 55.0, pdc: Optional[float] = 100.0, gap_open: bool = False,
              volume_known: bool = True, warm: bool = True, symbol: str = "NIFTY", lookback: int = 7) -> MarketContext:
    """Context whose LAST spec is the evaluated bar closing at ``ts_close``; earlier specs are 5 min apart before it."""
    specs = specs[-lookback:]
    n = len(specs)
    bars, snaps = [], []
    for i, sp in enumerate(specs):
        open_ts = ts_close - timedelta(minutes=5 * (n - i))
        h = _m(sp["l"], mirror) if mirror else sp["h"]
        l = _m(sp["h"], mirror) if mirror else sp["l"]
        o, c = _m(sp["o"], mirror), _m(sp["c"], mirror)
        bars.append(Bar(symbol, "5m", open_ts, o, h, l, c, int(sp["v"]), "TICKS", 10))
        snaps.append(Snapshot(ts_open=open_ts, close=c, ema9=None, ema21=None, ema44=_m(sp["ema44"], mirror), ema200=None,
                              rsi14=_mr(sp["rsi"], mirror), atr14=sp["atr"], vol_ma20_prev=sp["vol_ma"], warm=warm))
    last = specs[-1]
    s15 = None if snap15_ema200 is None else Snapshot(ts_close, 0.0, None, None, None, _m(snap15_ema200, mirror), 55.0, 5.0, None, warm)
    s60 = None if snap60_rsi is None else Snapshot(ts_close, 0.0, None, None, None, None, _mr(snap60_rsi, mirror), 20.0, None, warm)
    return MarketContext(symbol=symbol, ts_close=ts_close, bar5=bars[-1], prev5=bars[-2] if n > 1 else None,
                         snaps5=tuple(snaps), snap15=s15, snap60=s60, pdc=_m(pdc, mirror), bars5=tuple(bars),
                         gap_open=gap_open, volume_known=volume_known)


def setup_specs(trigger: Optional[dict] = None, zone_rsi: float = 45.0) -> list[dict]:
    """Six quiet bars, one in-zone RSI bar, then the trigger bar (touch + big candle + cross happen on the last bar)."""
    quiet = [quiet_bar() for _ in range(5)]
    quiet.append(quiet_bar(rsi=zone_rsi, o=104.0, h=105.0, l=103.5, c=104.5))
    return quiet + [trigger or trigger_bar()]


def trigger_ctx(ts_close: datetime, **kw) -> MarketContext:
    return build_ctx(setup_specs(kw.pop("trigger", None)), ts_close, **kw)


def cond(ev, cid: str):
    return next(c for c in ev.conditions if c.id == cid)
