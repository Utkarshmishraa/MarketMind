"""Scanner, per-stock indicator view and price-action pre-filter (R-088, T-310 / T-311 / T-312).

Design: docs/designs/T-310-scanner.md. Everything here is DISPLAY / OBSERVE ONLY: nothing sends an alert, creates an approvable
item or places an order. Every threshold is a key of the ``scanner:`` block of ``core/config/signal_engine.yaml``; every default
there is UNCALIBRATED. Unknown values are ``None`` (never 0) and an unknown pre-filter input fails closed.

Pure, unit-testable parts: ``pct`` / ``classify`` / ``gap_tag`` / ``DayTracker`` / ``tags_for`` / ``prefilter_for`` /
``prev_day_levels`` / ``build_rvol_profile`` / ``rank_rows``. ``SymbolScan`` and ``ScannerState`` are the incremental state the
service updates from live ticks and CLOSED bars (O(1) per tick/bar, O(universe) per refresh; the payload is cached for
``scanner.refresh_min_interval_s``).

Definitions (industry standard, see the design): change vs the previous close (PDC); gap = today's open vs PDC; PDH/PDL = previous
session high/low; breakout/breakdown = a CLOSED 5m bar beyond PDH/PDL (``confirm_on_close``) else the live price beyond it;
opening-range breakout (ORB) over the first ``orb_minutes`` of closed 1m bars; time-of-day relative volume over the last
``rvol_sessions`` sessions.
"""
from __future__ import annotations

import time as _time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Optional, Sequence

from .bars import aggregate, in_session, session_open_at, to_ist
from .first_bar import view as first_bar_view
from .types import Bar

# The session open is the schedule's (bars.session_open_at; Muhurat 8 Nov 2026 opens at 14:20): opening range, minute
# offsets and relative volume are measured from it, never from a fixed 09:15 (time-awareness audit #24).
SESSION_MINUTES = 375                       # CAPACITY, intentionally fixed (T-360): >= the longest continuous session of
                                            # every schedule era (375 pre-CAS, 360 CAS era; test_t360 checks it). Minutes a
                                            # day does not trade simply stay empty; in_session() decides what is trading.
UP_TAGS = ("BREAKOUT_PDH", "ORB_UP")
DOWN_TAGS = ("BREAKDOWN_PDL", "ORB_DOWN")
PRIMARY_ORDER = ("BREAKOUT_PDH", "BREAKDOWN_PDL", "ORB_UP", "ORB_DOWN", "INSIDE")
LABEL = "UNPROVEN · watch only · not alerts"


# --- pure helpers -----------------------------------------------------------------------------------------------------
def pct(value: Optional[float], base: Optional[float]) -> Optional[float]:
    """(value - base) / base * 100; None when either is unknown or the base is not positive."""
    if value is None or base is None or base <= 0:
        return None
    return (value - base) / base * 100.0


def r2(x: Optional[float], d: int = 2) -> Optional[float]:
    return None if x is None else round(float(x), d)


def classify(change_pct: Optional[float], min_move_pct: float, strong_move_pct: float) -> tuple[Optional[str], bool]:
    """('RISING' | 'FALLING' | 'FLAT' | None when unknown, strong). Boundaries are inclusive (>= min_move / <= -min_move)."""
    if change_pct is None:
        return None, False
    strong = abs(change_pct) >= strong_move_pct
    if change_pct >= min_move_pct:
        return "RISING", strong
    if change_pct <= -min_move_pct:
        return "FALLING", strong
    return "FLAT", strong


def gap_tag(gap_pct: Optional[float], gap_min_pct: float) -> Optional[str]:
    if gap_pct is None:
        return None
    if gap_pct >= gap_min_pct:
        return "GAP_UP"
    if gap_pct <= -gap_min_pct:
        return "GAP_DOWN"
    return None


def orb_end(day: date, orb_minutes: int) -> Optional[datetime]:
    """End of the opening range: the schedule's open of ``day`` + ``orb_minutes``; None when no era covers the day
    (no opening range: fail closed)."""
    opened = session_open_at(day)
    return opened + timedelta(minutes=int(orb_minutes)) if opened else None


def minute_offset(ts: datetime) -> Optional[int]:
    """Minutes from the schedule's open of the bar's own day (0 = the first continuous minute); None without an era."""
    ist = to_ist(ts)
    opened = session_open_at(ist.date())
    return int((ist - opened).total_seconds() // 60) if opened else None


def prefilter_min_move(scfg) -> float:
    """``scanner.prefilter.min_move_pct``; null means 'same as scanner.min_move_pct' (design 2)."""
    v = scfg.prefilter.min_move_pct
    return float(scfg.min_move_pct if v is None else v)


# --- per-day tracker (shared by the live service and the replay) ------------------------------------------------------------
class DayTracker:
    """Today's price-action facts of ONE symbol from CLOSED bars: open, high/low, opening range, closed-5m breakout flags,
    cumulative volume. Feed CLOSED 1m bars through ``on_1m`` and CLOSED 5m bars through ``on_5m`` (in that order for a bar)."""

    __slots__ = ("scfg", "day", "pdh", "pdl", "open", "high", "low", "orb_high", "orb_low", "first_ts", "last_end", "cum_vol",
                 "last_offset", "up_pdh", "dn_pdl", "orb_up", "orb_dn", "n_1m")

    def __init__(self, scfg, day: Optional[date] = None, pdh: Optional[float] = None, pdl: Optional[float] = None):
        self.scfg = scfg
        self.reset(day, pdh, pdl)

    def reset(self, day: Optional[date] = None, pdh: Optional[float] = None, pdl: Optional[float] = None) -> None:
        self.day, self.pdh, self.pdl = day, pdh, pdl
        self.open = self.high = self.low = None
        self.orb_high = self.orb_low = None
        self.first_ts: Optional[datetime] = None
        self.last_end: Optional[datetime] = None          # end of the last closed 1m bar
        self.cum_vol = 0
        self.last_offset: Optional[int] = None            # minute offset (0 = the day's open) of the last closed 1m bar
        self.up_pdh = self.dn_pdl = self.orb_up = self.orb_dn = False
        self.n_1m = 0

    def set_levels(self, pdh: Optional[float], pdl: Optional[float]) -> None:
        self.pdh, self.pdl = pdh, pdl

    @property
    def orb_window_end(self) -> Optional[datetime]:
        return orb_end(self.day, self.scfg.orb_minutes) if self.day else None

    @property
    def orb_formed(self) -> bool:
        """The window has ended on CLOSED bars and the first bar of today lies inside it (otherwise the range is incomplete)."""
        end = self.orb_window_end
        return (end is not None and self.first_ts is not None and self.first_ts < end and self.orb_high is not None
                and self.last_end is not None and self.last_end >= end)

    def on_1m(self, bar: Bar) -> None:
        ts = to_ist(bar.ts_open)
        if self.day is None:
            self.day = ts.date()
        if self.last_end is not None and ts + timedelta(minutes=1) <= self.last_end:
            return                                         # duplicate / replayed minute
        if self.first_ts is None:
            self.first_ts, self.open = ts, bar.o
        self.high = bar.h if self.high is None else max(self.high, bar.h)
        self.low = bar.l if self.low is None else min(self.low, bar.l)
        end = self.orb_window_end
        if end is not None and ts < end:
            self.orb_high = bar.h if self.orb_high is None else max(self.orb_high, bar.h)
            self.orb_low = bar.l if self.orb_low is None else min(self.orb_low, bar.l)
        self.cum_vol += int(bar.v or 0)
        self.last_end = ts + timedelta(minutes=1)
        self.last_offset = minute_offset(ts)
        self.n_1m += 1

    def on_5m(self, bar5: Bar) -> None:
        """A CLOSED 5m bar: sticky 'has closed beyond' flags. ORB flags only count bars that opened after the window."""
        c = bar5.c
        if self.pdh is not None and c > self.pdh:
            self.up_pdh = True
        if self.pdl is not None and c < self.pdl:
            self.dn_pdl = True
        end = self.orb_window_end
        if end is not None and self.orb_high is not None and to_ist(bar5.ts_open) >= end and self.first_ts is not None \
                and self.first_ts < end:
            if c > self.orb_high:
                self.orb_up = True
            if c < self.orb_low:
                self.orb_dn = True

    def rebuild(self, bars_1m: Sequence[Bar], day: Optional[date] = None) -> None:
        """Recompute everything from today's CLOSED 1m bars (used after a warm-up/back-fill install)."""
        self.reset(day or self.day, self.pdh, self.pdl)
        ordered = sorted({to_ist(b.ts_open): b for b in bars_1m if in_session(to_ist(b.ts_open))}.values(),
                         key=lambda b: b.ts_open)
        for b in ordered:
            if self.day is None or to_ist(b.ts_open).date() == self.day:
                self.on_1m(b)
        if self.day is None:
            return
        day_bars = [b for b in ordered if to_ist(b.ts_open).date() == self.day]
        # replay the 5m flags with the opening range as it stood (it is final for every bar after the window)
        for b5 in aggregate(day_bars, "5m", include_partial=False):
            self.on_5m(b5)


def level_state(tags: list[str], price: Optional[float], pdh: Optional[float], pdl: Optional[float]) -> dict:
    """T-1116: where the price is NOW against a level the day already broke. With confirm_on_close the BREAKOUT_PDH /
    BREAKDOWN_PDL tag stays for the day (a closed 5m bar broke it; the rules read the tag); the scanner row says
    BROKE_EARLIER once the live price is back inside, so it never reads as "above PDH" while it is below."""
    def state(tag: str, level: Optional[float], beyond) -> Optional[str]:
        if tag not in tags:
            return None
        return "BROKE_EARLIER" if price is not None and level is not None and not beyond(price, level) else "BEYOND"
    return {"pdh": state("BREAKOUT_PDH", pdh, lambda p, lv: p > lv), "pdl": state("BREAKDOWN_PDL", pdl, lambda p, lv: p < lv)}


def tags_for(tr: DayTracker, *, price: Optional[float], pdh: Optional[float], pdl: Optional[float],
             day_high: Optional[float] = None, day_low: Optional[float] = None, gap_pct: Optional[float] = None) -> list[str]:
    """All tags of one symbol (gap tags first). ``price`` is the live LTP (scanner row) or the closed 5m close (pre-filter)."""
    scfg = tr.scfg
    tags: list[str] = []
    g = gap_tag(gap_pct, float(scfg.gap_min_pct))
    if g:
        tags.append(g)
    confirm = bool(scfg.confirm_on_close)
    up = down = False
    if pdh is not None:
        up = tr.up_pdh if confirm else (price is not None and price > pdh)
    if pdl is not None:
        down = tr.dn_pdl if confirm else (price is not None and price < pdl)
    if up:
        tags.append("BREAKOUT_PDH")
    if down:
        tags.append("BREAKDOWN_PDL")
    if tr.orb_formed:
        if tr.orb_up if confirm else (price is not None and tr.orb_high is not None and price > tr.orb_high):
            tags.append("ORB_UP")
        if tr.orb_dn if confirm else (price is not None and tr.orb_low is not None and price < tr.orb_low):
            tags.append("ORB_DOWN")
    hi = tr.high if day_high is None else day_high
    lo = tr.low if day_low is None else day_low
    if (pdh is not None and pdl is not None and hi is not None and lo is not None and hi <= pdh and lo >= pdl
            and not up and not down):
        tags.append("INSIDE")
    return tags


def primary_tag(tags: Sequence[str], change_pct: Optional[float] = None) -> Optional[str]:
    """Single primary tag (BREAKOUT_PDH / BREAKDOWN_PDL, ORB_UP / ORB_DOWN, INSIDE). With both directions present the one
    matching the sign of the move wins; with an unknown move the order of PRIMARY_ORDER applies."""
    present = [t for t in PRIMARY_ORDER if t in tags]
    if not present:
        return None
    if change_pct is not None and change_pct != 0:
        wanted = UP_TAGS if change_pct > 0 else DOWN_TAGS
        for t in present:
            if t in wanted:
                return t
    return present[0]


def prefilter_for(scfg, *, price: Optional[float], pdc: Optional[float], tags: Sequence[str],
                  tags_known: bool) -> dict:
    """The price-action pre-filter of ONE closed bar / row. ``ce`` / ``pe`` are True / False / None (None = an input is unknown,
    which fails closed in the engine). CE needs Rising (change >= min_move); PE Falling (<= -min_move); with ``require_tag`` a
    CE also needs BREAKOUT_PDH or ORB_UP, a PE BREAKDOWN_PDL or ORB_DOWN. ``tags_known`` is False when neither PDH/PDL nor a
    formed opening range exist (a missing tag is then 'unknown', not 'absent')."""
    pf = scfg.prefilter
    min_move = prefilter_min_move(scfg)
    chg = pct(price, pdc)
    out: dict[str, Any] = {"enabled": bool(pf.enabled), "min_move_pct": min_move, "require_tag": bool(pf.require_tag),
                           "change_pct": chg, "tag": primary_tag(tags, chg), "ce": None, "pe": None}
    if chg is None:
        return out
    for side, move_ok, wanted in (("ce", chg >= min_move, UP_TAGS), ("pe", chg <= -min_move, DOWN_TAGS)):
        if not move_ok:
            out[side] = False
        elif not pf.require_tag:
            out[side] = True
        elif any(t in tags for t in wanted):
            out[side] = True
        else:
            out[side] = False if tags_known else None
    return out


# --- previous-session values and the time-of-day volume profile ---------------------------------------------------------------
def prev_day_levels(history: Sequence[Bar], day: date, expected_prev: Optional[date] = None) -> dict:
    """PDH / PDL / close of the latest stored session BEFORE ``day``. When ``expected_prev`` (the previous trading day by the
    calendar) is given and the stored session is another date, the stored history is stale: PDH/PDL are unknown (a wrong
    level is worse than none)."""
    best: Optional[date] = None
    for b in history:
        d = to_ist(b.ts_open).date()
        if d < day and (best is None or d > best):
            best = d
    if best is None:
        return {"date": None, "pdh": None, "pdl": None, "close": None, "stale": False}
    rows = [b for b in history if to_ist(b.ts_open).date() == best]
    stale = expected_prev is not None and best != expected_prev
    last = max(rows, key=lambda b: b.ts_open)
    return {"date": best, "pdh": None if stale else max(b.h for b in rows), "pdl": None if stale else min(b.l for b in rows),
            "close": last.c, "stale": stale}


@dataclass(frozen=True)
class RvolProfile:
    """Average cumulative volume by minute offset (index 0 = the first minute after the open) over the last sessions. ``avg[i]`` is None when
    fewer than ``min_sessions`` sessions had data at or beyond that minute (a half-day never biases a later minute)."""
    avg: tuple
    sessions: int


def build_rvol_profile(history: Sequence[Bar], day: date, sessions: int, min_sessions: int) -> Optional[RvolProfile]:
    """Offsets count from each session's own schedule open. Only sessions that open at the same time as ``day`` are
    comparable: a special session that opens elsewhere (Muhurat 14:20) is left out of a regular day's profile (it
    would add a day of zeros to the morning minutes), and on such a day no regular session compares, so the profile is
    None and relative volume is unknown, never a near-zero ratio. No era for ``day``: None (fail closed)."""
    target = session_open_at(day)
    if target is None:
        return None
    by_day: dict[date, list[Bar]] = {}
    for b in history:
        d = to_ist(b.ts_open).date()
        opened = session_open_at(d) if d < day else None
        if opened is not None and opened.time() == target.time():
            by_day.setdefault(d, []).append(b)
    days = sorted(by_day)[-int(sessions):]
    cums: list[list[Optional[float]]] = []
    for d in days:
        rows = sorted(by_day[d], key=lambda b: b.ts_open)
        if not any((b.v or 0) > 0 for b in rows):
            continue                                                      # no volume known for that session
        open_ts = session_open_at(d)
        per_min = [0] * SESSION_MINUTES
        last = -1
        for b in rows:
            off = int((to_ist(b.ts_open) - open_ts).total_seconds() // 60)
            if 0 <= off < SESSION_MINUTES:
                per_min[off] += int(b.v or 0)
                last = max(last, off)
        cum, acc = [None] * SESSION_MINUTES, 0
        for i in range(last + 1):
            acc += per_min[i]
            cum[i] = float(acc)
        cums.append(cum)
    if len(cums) < int(min_sessions):
        return None
    avg = []
    for i in range(SESSION_MINUTES):
        vals = [c[i] for c in cums if c[i] is not None]
        avg.append(sum(vals) / len(vals) if len(vals) >= int(min_sessions) else None)
    return RvolProfile(tuple(avg), len(cums))


def rel_volume(profile: Optional[RvolProfile], tr: DayTracker) -> Optional[float]:
    if profile is None or tr.last_offset is None or not (0 <= tr.last_offset < SESSION_MINUTES):
        return None
    base = profile.avg[tr.last_offset]
    if base is None or base <= 0:
        return None
    return tr.cum_vol / base


def closed_before(bars_1m: Sequence[Bar], close: datetime) -> list[Bar]:
    """Today's 1m bars that were CLOSED at ``close`` (bar open + 1 minute <= close): no look-ahead."""
    uniq = {to_ist(b.ts_open): b for b in bars_1m if to_ist(b.ts_open) + timedelta(minutes=1) <= close}   # one bar per minute
    return [uniq[k] for k in sorted(uniq)]


def rvol_at(profile: Optional[RvolProfile], closed_1m: Sequence[Bar], close: datetime) -> Optional[float]:
    """Time-of-day relative volume at ``close``: cumulative volume so far / average cumulative volume of the same minute offset."""
    if profile is None or not closed_1m:
        return None
    since_open = minute_offset(close)                    # minutes from the schedule's open of that day (None: no era)
    if since_open is None:
        return None
    offset = since_open - 1                              # last closed minute
    if not (0 <= offset < SESSION_MINUTES):
        return None
    base = profile.avg[offset]
    if base is None or base <= 0:
        return None
    return sum(int(b.v or 0) for b in closed_1m) / base


def vwap_from_bars(bars_1m: Iterable[Bar]) -> Optional[float]:
    """Session VWAP: cumulative typical price x volume over cumulative volume of the stock's own 1m bars; None without volume."""
    pv = vol = 0.0
    for b in bars_1m:
        v = float(b.v or 0)
        if v > 0:
            pv += (b.h + b.l + b.c) / 3.0 * v
            vol += v
    return pv / vol if vol > 0 else None


# --- ranking ----------------------------------------------------------------------------------------------------------------
def rank_rows(rows: Sequence[dict], top_n: int) -> tuple[list[dict], list[dict]]:
    """Rising: change_pct descending; Falling: ascending. Ties (on the 2-decimal value) by higher rel_volume, unknown last, then
    symbol. Rows are the already-classified stock rows (``direction`` key)."""
    def key(sign: int):
        def k(r: dict):
            rv = r["rel_volume"]
            return (-sign * round(r["change_pct"], 2), 1 if rv is None else 0, -(rv or 0.0), r["symbol"])
        return k
    rising = sorted((r for r in rows if r["direction"] == "RISING"), key=key(1))[:int(top_n)]
    falling = sorted((r for r in rows if r["direction"] == "FALLING"), key=key(-1))[:int(top_n)]
    return rising, falling


# --- per-symbol live state --------------------------------------------------------------------------------------------------
class SymbolScan:
    """Scanner state of one symbol. Updated by the engine: ticks (LTP), CLOSED 1m / 5m bars, warm-up installs."""

    __slots__ = ("symbol", "token", "kind", "tracker", "levels", "profile", "pdc", "ltp", "tick_at", "tick_epoch", "tick_high",
                 "tick_low", "first_bar")

    def __init__(self, symbol: str, token: int, kind: str, scfg):
        self.symbol, self.token, self.kind = symbol, token, kind
        self.tracker = DayTracker(scfg)
        self.levels: dict = {"date": None, "pdh": None, "pdl": None, "close": None, "stale": False}
        self.profile: Optional[RvolProfile] = None
        self.pdc: Optional[float] = None
        self.first_bar: Optional[dict] = None    # T-3593: today's first-bar record (collector/first_bar.py); None = provisional
        self.reset_ticks()

    def reset_ticks(self) -> None:
        self.ltp: Optional[float] = None
        self.tick_at: Optional[datetime] = None          # T-2902: the exchange time of the tick that set ``ltp``
        self.tick_epoch: Optional[float] = None
        self.tick_high: Optional[float] = None
        self.tick_low: Optional[float] = None

    def new_session(self, day: date) -> None:
        self.tracker.reset(day)
        self.levels = {"date": None, "pdh": None, "pdl": None, "close": None, "stale": False}
        self.profile, self.pdc = None, None
        self.first_bar = None
        self.reset_ticks()

    def install(self, day: date, levels: Optional[dict], profile: Optional[RvolProfile], pdc: Optional[float],
                today_1m: Sequence[Bar]) -> None:
        """After a warm-up / back-fill build: previous-day values, volume profile, PDC and today's bars (recomputed)."""
        if levels is not None:
            self.levels = levels
        self.profile = profile if self.kind != "INDEX" else None
        if pdc:
            self.pdc = pdc
        self.tracker.set_levels(self.levels.get("pdh"), self.levels.get("pdl"))
        self.tracker.rebuild(today_1m, day)

    def on_tick(self, ltp: float, epoch: float, at: Optional[datetime] = None) -> None:
        self.ltp, self.tick_epoch, self.tick_at = ltp, epoch, at
        if self.tick_high is None or ltp > self.tick_high:
            self.tick_high = ltp
        if self.tick_low is None or ltp < self.tick_low:
            self.tick_low = ltp

    def on_1m(self, bar: Bar) -> None:
        self.tracker.on_1m(bar)

    def on_5m(self, bar5: Bar) -> None:
        self.tracker.on_5m(bar5)

    # -- views --------------------------------------------------------------------------------------------------------------
    def day_high(self) -> Optional[float]:
        vals = [v for v in (self.tracker.high, self.tick_high) if v is not None]
        return max(vals) if vals else None

    def day_low(self) -> Optional[float]:
        vals = [v for v in (self.tracker.low, self.tick_low) if v is not None]
        return min(vals) if vals else None

    def view(self, scfg, now_epoch: float, rel_vol: bool = True) -> dict:
        """The full per-symbol document (a row of the scanner and the ``price`` block of /indicators). Internal key
        ``direction`` is for ranking only."""
        tr = self.tracker
        chg = pct(self.ltp, self.pdc)
        gap = pct(tr.open, self.pdc)
        pdh, pdl = self.levels.get("pdh"), self.levels.get("pdl")
        direction, strong = classify(chg, float(scfg.min_move_pct), float(scfg.strong_move_pct))
        tags = tags_for(tr, price=self.ltp, pdh=pdh, pdl=pdl, day_high=self.day_high(), day_low=self.day_low(), gap_pct=gap)
        tag = primary_tag(tags, chg)
        known = pdh is not None or tr.orb_formed
        pf = prefilter_for(scfg, price=self.ltp, pdc=self.pdc, tags=tags, tags_known=known)
        rv = rel_volume(self.profile, tr) if rel_vol and self.kind != "INDEX" else None
        return {
            "symbol": self.symbol, "instrument_token": self.token, "ltp": self.ltp,
            "ltp_at": self.tick_at.isoformat() if self.tick_at else None, "pdc": self.pdc,
            "change_pct": r2(chg), "change_abs": r2(None if chg is None else self.ltp - self.pdc, 4), "strong": bool(strong),
            "gap_pct": r2(gap), "pdh": pdh, "pdl": pdl, "day_high": self.day_high(), "day_low": self.day_low(),
            "orb": {"formed": tr.orb_formed, "high": tr.orb_high, "low": tr.orb_low,
                    **({"first_bar": first_bar_view(self.first_bar)} if self.kind != "INDEX" else {})}, "rel_volume": r2(rv),
            "tag": tag, "tags": tags, "level_state": level_state(tags, self.ltp, pdh, pdl),
            "prefilter": {"ce": pf["ce"], "pe": pf["pe"]},
            "tick_age_s": None if self.tick_epoch is None else round(max(0.0, now_epoch - self.tick_epoch), 1),
            "direction": direction,
        }


# --- the scanner ------------------------------------------------------------------------------------------------------------
ROW_KEYS = ("symbol", "instrument_token", "ltp", "pdc", "change_pct", "change_abs", "strong", "gap_pct", "pdh", "pdl", "day_high",
            "day_low", "orb", "rel_volume", "tag", "tags", "level_state", "prefilter", "tick_age_s")
# T-772: indices carry their previous-session high/low too (from the stored 1-minute history; index OHLC needs no volume),
# so the pre-market plan no longer says PDH/PDL are "not held for the index".
CONTEXT_KEYS = ("symbol", "ltp", "pdc", "pdh", "pdl", "change_pct", "gap_pct", "tag", "tags")


def thresholds(scfg) -> dict:
    if scfg is None:                      # config could not be loaded: there are no thresholds to report
        return {"min_move_pct": None, "strong_move_pct": None, "gap_min_pct": None, "orb_minutes": None,
                "confirm_on_close": None, "top_n": None, "prefilter": {"enabled": None, "require_tag": None}}
    return {"min_move_pct": scfg.min_move_pct, "strong_move_pct": scfg.strong_move_pct, "gap_min_pct": scfg.gap_min_pct,
            "orb_minutes": scfg.orb_minutes, "confirm_on_close": scfg.confirm_on_close, "top_n": scfg.top_n,
            "prefilter": {"enabled": scfg.prefilter.enabled, "require_tag": scfg.prefilter.require_tag}}


INSTRUMENT_DATA = "INSTRUMENT_DATA: "


WARMUP = "WARMUP: "


def partial_problems(reason) -> tuple[list[str], bool] | None:
    """T-847 / T-862 (live 16 Oct 14:58-15:01: 'INSTRUMENT_DATA: NIFTY 50=STALE; WARMUP: backfilling today' still
    blanked the whole scanner): (stale symbols, warming) when per-instrument data and / or the warm-up are the ONLY
    health problems; None for anything else (WebSocket down, session invalid, clock, ...: the whole payload stays stale).
    During warm-up the engine takes no ticks yet, so every live field is empty, but the stored previous-session levels
    of each instrument already loaded are known and are served."""
    parts = [p.strip() for p in str(reason or "").split(";") if p.strip()]
    if not parts or not all(p.startswith(INSTRUMENT_DATA) or p.startswith(WARMUP) for p in parts):
        return None
    symbols = [item.split("=", 1)[0].strip() for p in parts if p.startswith(INSTRUMENT_DATA)
               for item in p[len(INSTRUMENT_DATA):].split(",") if item.strip()]
    return sorted(set(symbols)), any(p.startswith(WARMUP) for p in parts)


def _levels_only(row: dict) -> dict:
    """T-772 shape: an index context row with only the previous session's levels; every live field empty."""
    return {k: (row.get(k) if k in ("symbol", "pdc", "pdh", "pdl") else ([] if k == "tags" else None)) for k in CONTEXT_KEYS}


def without_symbols(payload: dict, symbols: list[str], *, reason: str) -> dict:
    """A copy of a scanner payload with the named symbols' rows removed from every list and named in
    ``stale_instruments``; the payload is not stale as a whole. T-847: an INDEX context row is never removed: its
    previous-session levels (PDC / PDH / PDL) do not depend on ticks, so it keeps them with every live field empty.
    Pure: the cached payload is never edited."""
    drop = set(symbols)
    out = dict(payload)
    out["context"] = [(_levels_only(r) if isinstance(r, dict) and r.get("symbol") in drop else r)
                      for r in payload.get("context") or []]
    for key in ("rising", "falling", "breakouts", "breakdowns"):
        out[key] = [r for r in payload.get(key) or [] if not (isinstance(r, dict) and r.get("symbol") in drop)]
    out["reason"] = reason
    out["stale_instruments"] = sorted(drop)
    return out


def stale_payload(scfg, *, reason: str, now: datetime, session_open: bool = False, universe: int = 0, mode: str = "observe") -> dict:
    """The 200 answer while the engine is DISABLED / DEGRADED / not warm: stale, a reason and empty lists (never an error)."""
    return {"as_of": to_ist(now).replace(microsecond=0).isoformat(), "session_open": session_open, "mode": mode,
            "thresholds": thresholds(scfg), "universe": universe, "ticking": 0, "stale": True, "reason": reason,
            "context": [], "counts": {"rising": 0, "falling": 0, "flat": 0, "breakout": 0, "breakdown": 0},
            "rising": [], "falling": [], "breakouts": [], "breakdowns": []}


class ScannerState:
    """All symbols' scan state plus the cached ranking (recomputed at most every ``refresh_min_interval_s``)."""

    def __init__(self, scfg, mono: Callable[[], float] = _time.monotonic):
        self.scfg = scfg
        self.symbols: dict[str, SymbolScan] = {}
        self._mono = mono
        self._cache: Optional[dict] = None
        self._cache_at: Optional[float] = None
        self._cache_key: Any = None
        self.refreshes = 0

    def add(self, symbol: str, token: int, kind: str) -> SymbolScan:
        s = SymbolScan(symbol, token, kind, self.scfg)
        self.symbols[symbol] = s
        return s

    def stats(self) -> dict:
        """Coverage counters for /health (what to verify live): how many stocks have PDH/PDL, a volume profile, a formed ORB."""
        stocks = [s for s in self.symbols.values() if s.kind != "INDEX"]
        return {"enabled": bool(self.scfg.enabled), "stocks": len(stocks), "with_pdc": sum(1 for s in stocks if s.pdc),
                "with_pdh_pdl": sum(1 for s in stocks if s.levels.get("pdh") is not None),
                "stale_prev_session": sum(1 for s in stocks if s.levels.get("stale")),
                "with_rvol_profile": sum(1 for s in stocks if s.profile is not None),
                "orb_formed": sum(1 for s in stocks if s.tracker.orb_formed), "refreshes": self.refreshes,
                "prefilter_enabled": bool(self.scfg.prefilter.enabled), "prefilter_require_tag": bool(self.scfg.prefilter.require_tag)}

    def snapshot(self, *, now: datetime, session_open: bool, mode: str = "observe") -> dict:
        key = (session_open, mode)
        t = self._mono()
        if (self._cache is not None and self._cache_key == key and self._cache_at is not None
                and t - self._cache_at < float(self.scfg.refresh_min_interval_s)):
            # T-1771 (review MM-09): a reused payload keeps the time it was computed (as_of / computed_at; its tick
            # ages are as of then); only served_at is this read. Before, a new as_of was stamped on the old values.
            return {**self._cache, "served_at": to_ist(now).replace(microsecond=0).isoformat()}
        payload = self._compute(now, session_open, mode)
        payload["computed_at"] = payload["as_of"]
        self._cache, self._cache_at, self._cache_key = payload, t, key
        self.refreshes += 1
        return {**payload, "served_at": payload["as_of"]}

    def _compute(self, now: datetime, session_open: bool, mode: str) -> dict:
        scfg, epoch = self.scfg, now.timestamp()
        max_age = float(scfg.max_tick_age_s)
        stock_rows: list[dict] = []
        context: list[dict] = []
        universe = ticking = 0
        for s in self.symbols.values():
            if s.kind == "INDEX":
                v = s.view(scfg, epoch, rel_vol=False)
                if v["ltp"] is not None and v["tick_age_s"] is not None and v["tick_age_s"] <= max_age:
                    context.append({k: v[k] for k in CONTEXT_KEYS})
                elif v["pdh"] is not None or v["pdl"] is not None or v["pdc"] is not None:
                    # T-772: before the open (the pre-market plan) and after a restart there are no fresh index ticks,
                    # but the previous session's levels are known from the stored history: send them; every live field
                    # (price, change, gap, tag) stays empty instead of showing a stale number as current.
                    context.append({k: (v[k] if k in ("symbol", "pdc", "pdh", "pdl") else ([] if k == "tags" else None))
                                    for k in CONTEXT_KEYS})
                continue
            universe += 1
            v = s.view(scfg, epoch)
            if v["ltp"] is None or v["tick_age_s"] is None or v["tick_age_s"] > max_age:
                continue
            ticking += 1
            if v["change_pct"] is not None:
                stock_rows.append(v)
        rising, falling = rank_rows(stock_rows, int(scfg.top_n))
        flat = sum(1 for r in stock_rows if r["direction"] == "FLAT")
        n_rising = sum(1 for r in stock_rows if r["direction"] == "RISING")
        n_falling = sum(1 for r in stock_rows if r["direction"] == "FALLING")
        up = sorted((r for r in stock_rows if "BREAKOUT_PDH" in r["tags"]), key=lambda r: (-r["change_pct"], r["symbol"]))
        down = sorted((r for r in stock_rows if "BREAKDOWN_PDL" in r["tags"]), key=lambda r: (r["change_pct"], r["symbol"]))
        context.sort(key=lambda r: r["symbol"])
        strip = lambda r: {k: r[k] for k in ROW_KEYS}
        return {"as_of": to_ist(now).replace(microsecond=0).isoformat(), "session_open": session_open, "mode": mode,
                "thresholds": thresholds(scfg), "universe": universe, "ticking": ticking, "stale": False, "reason": None,
                "context": context,
                "counts": {"rising": n_rising, "falling": n_falling, "flat": flat, "breakout": len(up), "breakdown": len(down)},
                "rising": [strip(r) for r in rising], "falling": [strip(r) for r in falling],
                "breakouts": [r["symbol"] for r in up], "breakdowns": [r["symbol"] for r in down]}
