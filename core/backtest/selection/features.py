"""As-of features for one idea at its signal time (T-184).

Leakage rules (tested in ideas/tests/test_selection_pipeline.py):
- intraday bars are used only once complete: a bar opening at ``ts`` is known at ``ts + bar_minutes`` <= signal;
- daily context comes from sessions strictly before the signal session (the signal day's own daily bar is
  never read, because it includes the rest of that day);
- option premiums, universe breadth and sector peers obey the same intraday rule;
- idea fields (entry, stop, T1, contract) are published together with the signal, so they are as-of.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import numpy as np

import shared.session
from shared.contracts.daily_context import DailyContext
from shared.contracts.kite_names import option_is_index
from shared.contracts.option_facts import implied_vol
from shared.session import IST
from shared.contracts.bar import Bar


@dataclass(frozen=True)
class Signal:
    """What the feature layer may know about an idea: everything here is published at ``at``."""
    idea_id: str
    symbol: str               # cache symbol of the underlying (e.g. "NIFTY 50", "AXISBANK")
    family: str
    session: date
    at: datetime              # signal (publication) time, timezone-aware
    direction: int            # +1 bullish (CE / BUY), -1 bearish (PE / SELL)
    entry: float
    stop: float
    t1: float | None
    lot_size: int = 1
    level: float | None = None            # breakout level when the idea recorded one
    contract: dict | None = field(default=None, hash=False)


def known_bars(bars: list[Bar], at: datetime, bar_minutes: int = 1) -> list[Bar]:
    """Bars complete at ``at`` (open + bar length <= at). The only door from bars into features."""
    step = timedelta(minutes=bar_minutes)
    return [b for b in bars if b.ts + step <= at]


def prev_context(contexts: list[DailyContext], session: date) -> DailyContext | None:
    """Daily context of the last session strictly before ``session``."""
    earlier = [c for c in contexts if c.session < session]
    return earlier[-1] if earlier else None


def _segment(config: dict) -> str:
    """Schedule segment whose continuous session the features use (selection.yaml features.session_segment)."""
    return str(config["features"].get("session_segment") or "CM_CAS")


def _session_open(session: date, config: dict) -> datetime:
    """T-492: continuous-session open of ``session`` from config/session_schedule.yaml (was selection.yaml 09:15)."""
    opened = shared.session.session_open_at(session, _segment(config), any_day=True)   # F1: recorded session
    if opened is None:
        raise shared.session.ScheduleError(f"no session schedule row covers {session.isoformat()}")
    return opened.astimezone(IST)


def _session_minutes(session: date, config: dict) -> int:
    """T-492: continuous-session length of ``session`` from the schedule (pre-CAS 375, CAS era from 3 Aug 2026 360
    for CM_CAS; NSE/CMTR/74466). Was the fixed selection.yaml value 375 for every era."""
    minutes = shared.session.load().session_minutes(session, _segment(config), any_day=True)
    if minutes is None:
        raise shared.session.ScheduleError(f"no session schedule row covers {session.isoformat()}")
    return minutes


def price_features(signal: Signal, prev: DailyContext | None, today_known: list[Bar], config: dict) -> dict:
    """Breakout strength, volume, VWAP distance, gap and return since the previous close (direction-signed)."""
    out = dict.fromkeys(("breakout_strength_atr", "volume_pace", "recent_volume_ratio", "vwap_distance_atr",
                         "gap_atr", "ret_since_prev_close_pct", "spot"))
    if prev is None or not today_known or prev.atr is None or prev.atr <= 0:
        return out
    d, atr, last = signal.direction, prev.atr, today_known[-1]
    level = signal.level if signal.level else (prev.high if d > 0 else prev.low)
    out["spot"] = last.close
    out["breakout_strength_atr"] = d * (last.close - level) / atr
    pv = sum((b.high + b.low + b.close) / 3 * b.volume for b in today_known)
    volume = sum(b.volume for b in today_known)
    if volume > 0:
        out["vwap_distance_atr"] = d * (last.close - pv / volume) / atr
    elapsed = (signal.at - _session_open(signal.session, config)).total_seconds() / 60
    if prev.avg_volume20 and elapsed > 0:
        session_minutes = _session_minutes(signal.session, config)
        out["volume_pace"] = volume / (prev.avg_volume20 * min(elapsed, session_minutes) / session_minutes)
    n = config["features"]["recent_volume_minutes"]
    earlier = [b.volume for b in today_known[:-n]]
    if len(today_known) > n and earlier and sum(earlier) > 0:
        out["recent_volume_ratio"] = (sum(b.volume for b in today_known[-n:]) / n) / (sum(earlier) / len(earlier))
    out["gap_atr"] = d * (today_known[0].open - prev.close) / atr
    out["ret_since_prev_close_pct"] = (last.close / prev.close - 1) * 100
    return out


def option_features(signal: Signal, option_known: list[Bar], spot: float | None, config: dict) -> dict:
    """Implied volatility of the last known premium, days to expiry and direction-signed moneyness."""
    out = dict.fromkeys(("option_iv", "days_to_expiry", "moneyness_pct", "premium"))
    contract = signal.contract or {}
    if not contract.get("expiry") or not contract.get("strike"):
        return out
    expiry = date.fromisoformat(str(contract["expiry"])[:10])
    strike = float(contract["strike"])
    out["days_to_expiry"] = (expiry - signal.session).days
    if spot:
        out["moneyness_pct"] = signal.direction * (spot / strike - 1) * 100   # > 0 in the money
    index = option_is_index(contract.get("underlying") or signal.symbol, contract.get("tradingsymbol"))
    if option_known and spot and index is not None:
        premium = option_known[-1].close
        out["premium"] = premium
        # T-360/T-492/T-3597: the session schedule's index or stock option expiry instant, not the cash close
        years = (shared.session.option_expiry_at(expiry, index=index) - signal.at).total_seconds() / (365 * 86400)
        out["option_iv"] = implied_vol(premium, spot, strike, years, config["features"]["risk_free_rate"],
                                       contract.get("option_type") or ("CE" if signal.direction > 0 else "PE"))
    return out


def idea_features(signal: Signal, lots: int, config: dict) -> dict:
    """Reward:risk to T1, rupee risk for the configured lots and minutes since the open."""
    risk = signal.entry - signal.stop
    return {"reward_risk_t1": (signal.t1 - signal.entry) / risk if signal.t1 and risk > 0 else None,
            "risk_rupees": risk * signal.lot_size * lots if risk > 0 else None,
            "minutes_since_open": (signal.at - _session_open(signal.session, config)).total_seconds() / 60}


class UniverseSession:
    """Per-minute close/VWAP grid of every universe symbol for one session (breadth and sector peers).

    Cell ``[symbol, m]`` holds the bar opening ``m`` minutes after the open; ``snapshot(at)`` reads only
    cells whose bar is complete at ``at`` and forward-fills the last known value.
    """

    def __init__(self, session: date, minutes: dict[str, list[Bar]], prev_close: dict[str, float],
                 config: dict, bar_minutes: int = 1) -> None:
        self.session, self.config, self.bar_minutes = session, config, bar_minutes
        self.open_at = _session_open(session, config)
        width = _session_minutes(session, config) // bar_minutes + 1
        self.symbols = sorted(s for s in minutes if s in prev_close and prev_close[s] > 0)
        self.close = np.full((len(self.symbols), width), np.nan)
        self.vwap = np.full((len(self.symbols), width), np.nan)
        self.prev_close = np.array([prev_close[s] for s in self.symbols], dtype=float)
        for row, symbol in enumerate(self.symbols):
            pv = vol = 0.0
            for bar in minutes[symbol]:
                if bar.session != session:
                    continue
                index = int((bar.ts - self.open_at).total_seconds() // (60 * bar_minutes))
                pv += (bar.high + bar.low + bar.close) / 3 * bar.volume
                vol += bar.volume
                if 0 <= index < width:
                    self.close[row, index] = bar.close
                    self.vwap[row, index] = pv / vol if vol > 0 else bar.close

    def _known(self, grid: np.ndarray, at: datetime) -> np.ndarray:
        complete = int((at - self.open_at).total_seconds() // (60 * self.bar_minutes))  # bars 0..complete-1
        if complete <= 0:
            return np.full(len(self.symbols), np.nan)
        window = grid[:, :min(complete, grid.shape[1])]
        out = np.full(len(self.symbols), np.nan)
        for row in range(len(self.symbols)):
            seen = window[row][~np.isnan(window[row])]
            if seen.size:
                out[row] = seen[-1]
        return out

    def snapshot(self, at: datetime) -> dict:
        close, vwap = self._known(self.close, at), self._known(self.vwap, at)
        ret = (close / self.prev_close - 1) * 100
        return {"symbols": self.symbols, "close": close, "vwap": vwap, "ret_pct": ret}

    def breadth(self, at: datetime) -> dict:
        snap = self.snapshot(at)
        valid = ~np.isnan(snap["close"])
        count = int(valid.sum())
        if count < self.config["features"]["breadth_min_symbols"]:
            return {"breadth_above_vwap": None, "breadth_above_prev_close": None, "breadth_symbols": count,
                    "breadth_source": "UNAVAILABLE"}
        close, vwap = snap["close"][valid], snap["vwap"][valid]
        return {"breadth_above_vwap": float(np.mean(close >= vwap)),
                "breadth_above_prev_close": float(np.mean(snap["ret_pct"][valid] > 0)),
                "breadth_symbols": count, "breadth_source": "INTRADAY"}

    def sector_return(self, at: datetime, symbol: str, peers: set[str]) -> tuple[float | None, int]:
        """Median return since the previous close of ``peers`` (excluding ``symbol``) known at ``at``."""
        snap = self.snapshot(at)
        values = [r for s, r in zip(snap["symbols"], snap["ret_pct"]) if s in peers and s != symbol
                  and not math.isnan(r)]
        if len(values) < self.config["features"]["sector_min_peers"]:
            return None, len(values)
        return float(np.median(values)), len(values)


def relative_strength(signal: Signal, own_ret: float | None, benchmark_ret: float | None,
                      sector_ret: float | None) -> dict:
    """Direction-signed outperformance (percentage points) vs NIFTY and vs the sector median."""
    d = signal.direction
    return {"rs_vs_nifty_pct": d * (own_ret - benchmark_ret) if own_ret is not None and benchmark_ret is not None
            else None,
            "rs_vs_sector_pct": d * (own_ret - sector_ret) if own_ret is not None and sector_ret is not None
            else None}
