"""T-3704 (owner 16 Nov 2026): a breakout or breakdown in ANY F&O stock reaches the owner, not only the evening list's.

12 Nov 2026 PAGEIND fell from 36,335 to 33,640 in the 14:30-14:35 candle (to 32,915 by 14:37, then flat at its band)
with NIFTY +0.2 %, and nothing fired: the lane watched only the evening list, the index roots and My strategies. This
is the lane's row source ``shock`` ("F&O breakout/breakdown", EXPERIMENTAL): every F&O stock the Next up scanner
already scans (ideas/ideas/next_up.py: the collector's 1-minute bars of all F&O stocks, resampled to 5-minute candles,
no Kite call) is judged at each of its 5-minute closes by ``detect``; the lane (runner.py) turns the session's shocks
into triggers (``triggers``) that go through the same contract choice, quote checks, quality filters, open cap and
Desk confirmation as an evening-list row.

The trigger, PE (CE is the mirror), on the newest closed 5-minute candle, from ``start_after_minutes`` after the open:

* the close is under at least one level of ``levels``: the previous session's low, the session low before this candle,
  the opening-range low (the first ``opening_range_minutes``; only once that range is complete) or the ``n_day`` low
  (stored day candles); the row's level is the lowest one broken (its invalidation: a close back above it);
* expansion: the candle's range at least ``min_range_x`` x the median 5-minute range and its volume at least
  ``min_volume_x`` x the median 5-minute volume (the earlier sessions' candles the service holds, at most
  ``baseline_sessions``, plus today's earlier candles; at least ``min_baseline_candles`` of them, else no trigger);
* the close in the bottom ``max_close_pct_of_range`` % of the candle (no long-tail reversal);
* relative weakness: the stock's move since today's open at least ``min_rs_pct`` % under NIFTY's (fails closed
  without NIFTY). A stock breaking down against a flat or rising NIFTY is the point, so this source is never refused
  for NIFTY's regime or for "NIFTY agrees" and has no 15-minute ADX / average check (those lag a one-candle shock):
  its own rule above is its qualification; NIFTY's regime is recorded as a label (and the "against the market" line).

Then, per close: when more than ``market_wide_names`` names shock on one side it is the market, not a stock: only the
``market_wide_keep`` with the largest relative move stay; the rest are ranked by range_x x volume_x x |relative move|
and at most ``max_per_close`` reach the quote read; at most ``max_per_session`` shock alerts a session; one trigger per
stock and side a session plus ``retries`` retry after a selection or system refusal (RETRY_AFTER). A price band:
while the newest ``band_flat_minutes`` 1-minute bars are flat at the session extreme on the side, the row is held (no
trigger); it is judged on the first 1-minute close after trading resumes. Every value is UNCALIBRATED (config/ideas.yaml
option_lane.shock, registry row rules.option_lane_shock). Pure: candles, bars and decisions are passed in.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from ideas.ideas.lifecycle import stable_id
from ideas.ideas.option_lane.check import SPREAD
from ideas.ideas.option_lane.fire import RETRIED_AFTER, TAKEN, Trigger, Window
from ideas.ideas.option_lane.watch import MODES, SHOCK, source_mode

CANDLE = timedelta(minutes=5)          # the scanner's candle (next_up.CANDLE_MINUTES); config candle_minutes must say 5
ONE_MINUTE = timedelta(minutes=1)
FAMILY = {"CE": "FNO_BREAKOUT", "PE": "FNO_BREAKDOWN"}
SIGN = {"CE": 1, "PE": -1}
LEVEL_KINDS = ("previous_day", "session", "opening_range", "n_day")
LEVEL_WORDS = {"previous_day": "previous day", "session": "session", "opening_range": "opening range",
               "n_day": "N-day"}
MATURITIES = ("experimental", "shadow-validated", "approved")
MATURITY_WORDS = {"experimental": "EXPERIMENTAL", "shadow-validated": "SHADOW-VALIDATED", "approved": ""}
# a shock refused for a selection check or a failed read is tried again once (owner 16 Nov 2026 review: spreads widen
# right after a shock and settle within minutes, so a spread refusal is retried too); every other refusal ends it
RETRY_AFTER = RETRIED_AFTER | {SPREAD}
QUALIFIED_SCORE = 3.0   # its qualification score in the close's ordering (the baseline's "3 agree"), not the rank below
_NUMBERS = {"candle_minutes": (5, 5), "start_after_minutes": (0, 120), "opening_range_minutes": (1, 60),
            "n_day": (2, 250), "min_range_x": (1, 50), "min_volume_x": (1, 50), "baseline_sessions": (1, 20),
            "min_baseline_candles": (3, 2000), "max_close_pct_of_range": (0, 100), "min_rs_pct": (0, 50),
            "market_wide_names": (1, 1000), "market_wide_keep": (1, 50), "max_per_close": (1, 50),
            "max_per_session": (1, 200), "retries": (0, 1), "band_flat_minutes": (1, 30)}
_STRIKES = ("atm", "itm", "first_otm", "otm")


class ShockConfigError(ValueError):
    """option_lane.shock is invalid: the source does nothing and says why (fails closed)."""


def settings(params: dict) -> dict | None:
    """``option_lane.shock`` checked; None when absent or ``enabled: false`` (the lane exactly as before)."""
    block = ((params or {}).get("option_lane") or {}).get("shock")
    if block is None:
        return None
    if not isinstance(block, dict) or not isinstance(block.get("enabled"), bool):
        raise ShockConfigError("option_lane shock: enabled true or false")
    if not block["enabled"]:
        return None
    out: dict = {"enabled": True}
    for key, (low, high) in _NUMBERS.items():
        value = block.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                or not low <= value <= high:
            raise ShockConfigError(f"option_lane shock {key}: a number from {low} to {high}")
        out[key] = value
    levels = block.get("levels")
    if not isinstance(levels, list) or not levels or any(k not in LEVEL_KINDS for k in levels):
        raise ShockConfigError(f"option_lane shock levels: some of {', '.join(LEVEL_KINDS)}")
    out["levels"] = tuple(dict.fromkeys(levels))
    if block.get("maturity") not in MATURITIES:
        raise ShockConfigError(f"option_lane shock maturity: one of {', '.join(MATURITIES)}")
    out["maturity"] = block["maturity"]
    if (mode := source_mode(block, SHOCK)) is None:
        raise ShockConfigError(f"option_lane shock mode: one of {', '.join(MODES)}")
    out["mode"] = mode
    rule = block.get("contract")
    if not isinstance(rule, dict) or rule.get("expiry") not in ("nearest", "next") or rule.get("strike") not in _STRIKES \
            or isinstance(rule.get("steps", 1), bool) or not isinstance(rule.get("steps", 1), int) \
            or not 0 <= rule.get("steps", 1) <= 5:
        raise ShockConfigError("option_lane shock contract: expiry nearest/next, strike atm/itm/first_otm/otm, steps 0-5")
    out["contract"] = dict(rule)
    return out


def label(cfg: dict) -> str:
    """'EXPERIMENTAL' / 'SHADOW-VALIDATED' / '' (approved): the word a shock alert carries."""
    return MATURITY_WORDS[cfg["maturity"]]


@dataclass(frozen=True)
class Shock:
    """One stock's shock on one side at one 5-minute close (what ``detect`` found)."""
    symbol: str
    token: int
    side: str
    level: float               # the level broken (the lowest broken low for PE, the highest broken high for CE)
    level_kind: str
    close_at: datetime         # the shock candle's close
    close: float
    high: float
    low: float
    range_x: float
    volume_x: float
    close_pct: float           # where the close sits in the candle, % from the extreme on the side (0 = at it)
    rs_pct: float              # the stock's move since the open minus NIFTY's, signed with the side (> 0 = with it)
    score: float               # range_x x volume_x x |rs_pct|: the close's ranking

    def facts(self) -> dict:
        return {"level": self.level, "level_kind": LEVEL_WORDS.get(self.level_kind, self.level_kind),
                "candle_close_at": self.close_at.isoformat(), "close": self.close, "high": self.high, "low": self.low,
                "range_x": round(self.range_x, 2), "volume_x": round(self.volume_x, 2),
                "close_pct_of_range": round(self.close_pct, 1), "relative_pct": round(self.rs_pct, 2),
                "score": round(self.score, 2)}

    def words(self) -> str:
        way = "breakdown" if self.side == "PE" else "breakout"
        than = "weaker" if self.side == "PE" else "stronger"
        return (f"F&O {way} through the {LEVEL_WORDS.get(self.level_kind, self.level_kind)} "
                f"{'low' if self.side == 'PE' else 'high'} {self.level:g}: range {self.range_x:.1f}x, volume "
                f"{self.volume_x:.1f}x, {abs(self.rs_pct):.1f}% {than} than NIFTY")


def _median(values: list[float]) -> float | None:
    values = [v for v in values if v is not None and v > 0]
    return statistics.median(values) if values else None


def detect(symbol: str, token: int, candles: list, base: list[tuple[float, float]], prev_day: tuple | None,
           n_day: tuple | None, nifty_move_pct: float | None, opened: datetime, cfg: dict) -> list[Shock]:
    """The shocks of the newest of ``candles`` (today's closed 5-minute candles, oldest first: ``at`` = open, open,
    high, low, close, volume). ``base``: (range, volume) of earlier sessions' 5-minute candles; ``prev_day`` and
    ``n_day``: (high, low) or None; ``nifty_move_pct``: NIFTY's move since today's open at that close (None: no shock,
    fails closed)."""
    if not candles or nifty_move_pct is None:
        return []
    last, earlier = candles[-1], candles[:-1]
    close_at = last.at + CANDLE
    if close_at < opened + timedelta(minutes=cfg["start_after_minutes"]):
        return []
    span = float(last.high) - float(last.low)
    first_open = float(candles[0].open)
    if span <= 0 or first_open <= 0:
        return []
    sample = [*base, *((float(c.high) - float(c.low), float(c.volume or 0)) for c in earlier)]
    if len(sample) < cfg["min_baseline_candles"]:
        return []
    med_range, med_volume = _median([r for r, _ in sample]), _median([v for _, v in sample])
    if med_range is None or med_volume is None:
        return []
    range_x, volume_x = span / med_range, float(last.volume or 0) / med_volume
    if range_x < cfg["min_range_x"] or volume_x < cfg["min_volume_x"]:
        return []
    move = (float(last.close) - first_open) / first_open * 100.0 - nifty_move_pct
    or_end = opened + timedelta(minutes=cfg["opening_range_minutes"])
    opening = [c for c in candles if c.at < or_end] if last.at >= or_end else []
    out = []
    for side, d in SIGN.items():
        pick = max if d > 0 else min
        levels = {"previous_day": None if prev_day is None else float(prev_day[0] if d > 0 else prev_day[1]),
                  "session": pick((float(c.high if d > 0 else c.low) for c in earlier), default=None),
                  "opening_range": pick((float(c.high if d > 0 else c.low) for c in opening), default=None),
                  "n_day": None if n_day is None else float(n_day[0] if d > 0 else n_day[1])}
        broken = [(lvl, kind) for kind in cfg["levels"] if (lvl := levels[kind]) is not None
                  and d * (float(last.close) - lvl) > 0]
        if not broken:
            continue
        level, kind = (max if d > 0 else min)(broken)
        close_pct = ((float(last.high) - float(last.close)) if d > 0 else (float(last.close) - float(last.low))) / span * 100
        if close_pct > cfg["max_close_pct_of_range"] or d * move < cfg["min_rs_pct"]:
            continue
        out.append(Shock(symbol, int(token), side, round(level, 2), kind, close_at, float(last.close), float(last.high),
                         float(last.low), range_x, volume_x, close_pct, d * move, range_x * volume_x * abs(move)))
    return out


def _closed(minutes: list, at: datetime) -> list:
    return sorted((b for b in minutes if b.ts + ONE_MINUTE <= at), key=lambda b: b.ts)


def _flat_at_extreme(bar, side: str, extreme: float | None) -> bool:
    return float(bar.high) == float(bar.low) and extreme is not None and float(bar.close) == extreme


def frozen(minutes: list, at: datetime, side: str, flat_minutes: int) -> bool:
    """True while the newest ``flat_minutes`` 1-minute bars closed by ``at`` are flat (high = low) at the session's
    extreme on the side (the low for PE, the high for CE): the stock sits at its price band, nothing trades."""
    rows = _closed(minutes, at)
    if len(rows) < flat_minutes:
        return False
    extreme = (max if side == "CE" else min)(float(b.high if side == "CE" else b.low) for b in rows)
    return all(_flat_at_extreme(b, side, extreme) for b in rows[-int(flat_minutes):])


def resumed_at(minutes: list, after: datetime, at: datetime, side: str, flat_minutes: int) -> datetime | None:
    """The close of the first 1-minute bar that traded again after a band freeze (``flat_minutes`` flat bars at the
    extreme) that began after ``after``; None when there was none, or the freeze still holds at ``at``."""
    rows = _closed(minutes, at)
    run, extreme = 0, None
    for bar in rows:
        value = float(bar.high if side == "CE" else bar.low)
        extreme = value if extreme is None else (max if side == "CE" else min)(extreme, value)
        if bar.ts < after:
            continue
        if _flat_at_extreme(bar, side, extreme):
            run += 1
        elif run >= flat_minutes:
            return bar.ts + ONE_MINUTE
        else:
            run = 0
    return None


def trigger_id(session: date, symbol: str, side: str, retry: int = 0) -> str:
    parts = ("option_lane", session.isoformat(), SHOCK, FAMILY[side], symbol, side)
    return stable_id(*parts) if not retry else stable_id(*parts, "retry", retry)


def _trigger(s: Shock, tid: str, close_at: datetime, spot: float, cfg: dict, held_from: datetime | None) -> Trigger:
    signal = {"token": s.token, "shock": {**s.facts(), **({"band_held_until": close_at.isoformat()} if held_from else {})},
              "maturity": cfg["maturity"], "words": s.words()}
    return Trigger(tid, s.symbol, s.side, FAMILY[s.side], SHOCK, s.level, close_at, spot, s.level, "Not graded",
                   None, signal)


def rank(shocks: list[Shock], cfg: dict) -> list[Shock]:
    """A side with more than ``market_wide_names`` shocks keeps its ``market_wide_keep`` largest relative moves; the
    rest best score first."""
    kept = []
    for side in SIGN:
        on_side = [s for s in shocks if s.side == side]
        if len(on_side) > cfg["market_wide_names"]:
            on_side = sorted(on_side, key=lambda s: -abs(s.rs_pct))[:int(cfg["market_wide_keep"])]
        kept += on_side
    return sorted(kept, key=lambda s: (-s.score, s.symbol, s.side))


def triggers(shocks: dict, minutes_of: dict, decided: dict, session: date, at: datetime, win: Window,
             cfg: dict) -> tuple[list[Trigger], list[str]]:
    """(this close's shock triggers, the names held at their price band). ``shocks``: {(symbol, side): [Shock, oldest
    first]} of the session; ``minutes_of``: {token: today's 1-minute bars}; ``decided``: record.decided_ids.

    A (symbol, side) gives its first shock's trigger once; after a RETRY_AFTER refusal, up to ``retries`` more, each on
    the first moment after the previous one that a newer shock closed or trading resumed after a band freeze. Inside
    the window only; while the stock is frozen at its band nothing (held); after a freeze the trigger's close is the
    first traded minute. At most ``max_per_session`` alerts (ALERTED in ``decided``) and ``max_per_close`` triggers."""
    flat = int(cfg["band_flat_minutes"])
    alerted = sum(1 for (symbol, side) in shocks for n in range(int(cfg["retries"]) + 1)
                  if decided.get(trigger_id(session, symbol, side, n)) in TAKEN)
    room = min(int(cfg["max_per_close"]), int(cfg["max_per_session"]) - alerted)
    candidates, held = [], []
    for (symbol, side), seen in shocks.items():
        seen = sorted(seen, key=lambda s: s.close_at)
        if not seen:
            continue
        minutes = minutes_of.get(seen[0].token) or []
        n, since = 0, None
        while trigger_id(session, symbol, side, n) in decided:   # the decided ones of this stock and side
            if decided[trigger_id(session, symbol, side, n)] not in RETRY_AFTER or n >= int(cfg["retries"]):
                n = None
                break
            n += 1
        if n is None:
            continue
        shock, close_at, held_from = seen[0], seen[0].close_at, None
        if n:   # a retry: the newest shock after the first, or the first traded minute after a freeze since it
            since = seen[0].close_at
            newer = [s for s in seen if s.close_at > since]
            back = resumed_at(minutes, since, at, side, flat)
            moments = [(s.close_at, s, None) for s in newer[-1:]] + ([(back, seen[-1], since)] if back else [])
            if not moments:
                continue
            close_at, shock, held_from = min(moments, key=lambda m: m[0])
        else:
            back = resumed_at(minutes, shock.close_at - ONE_MINUTE, at, side, flat)
            if back is not None:
                close_at, held_from = back, shock.close_at
        if not win.start <= close_at <= win.end or close_at > at:
            continue
        if frozen(minutes, at, side, flat):
            held.append(f"{symbol} {side}")
            continue
        traded = [b for b in _closed(minutes, close_at)]
        spot = float(traded[-1].close) if held_from is not None and traded else shock.close
        candidates.append((_trigger(shock, trigger_id(session, symbol, side, n), close_at, spot, cfg, held_from),
                           shock))
    if room <= 0 or not candidates:
        return [], held
    order = {id(s): i for i, s in enumerate(rank([s for _, s in candidates], cfg))}
    chosen = sorted((c for c in candidates if id(c[1]) in order), key=lambda c: order[id(c[1])])
    return [t for t, _ in chosen[:room]], held
