"""T-2686 (user review 2 Nov 2026: "alerts are late; stock selection is delayed; first a scanner that filters the stocks,
then analyse only those"): stage 1 of the ideas funnel, the scanner shortlist. Pure ranking, no I/O.

Every fast pass (each minute in session) the ideas service already reads ONE batch quote of the whole F&O universe
(``IdeasService._hot_symbols``). This module ranks that universe on cheap filters from data already in hand:

- gap: today's open vs the previous close (quote ``open`` / ``close``)
- volume vs average: the collector's time-of-day relative volume when its scanner row has it, else today's volume
  against the 20-session average daily volume paced by the share of the session gone (``elapsed``)
- previous-day high / low break: the live price beyond PDH / PDL (the ideas service's own previous-day context), or the
  collector's BREAKOUT_PDH / BREAKDOWN_PDL tag (a CLOSED 5-minute bar beyond it, collector/scanner.py)
- relative strength: the stock's change minus NIFTY 50's change, both from the same batch quote
- VWAP side: the price above / below the day's average price (the quote's ``average_price``, else the closed 1-minute
  bars the service already holds), counted only when it agrees with the day's move
- near a trigger: within the quote screen's ``hot_atr`` of the previous-day level (the old hot rule, kept as a reason)

The top ``top_n`` by score are the shortlist, each with the plain-words reasons it was picked. The shortlist only
ORDERS work (stage 2: the fast pass deep-analyses it first and every cycle; the rest of the universe follows with the
leftover budget). It never creates, approves or blocks an idea, and every threshold is UNCALIBRATED (settings registry
ops.ideas_scanner_*). Unknown inputs give no reason (never a guessed number).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Mapping

from ideas.clock import IST

COMPONENT_CAP = 3.0      # one filter alone can add at most this much to a score (a 9 % gap is not 9 reasons)
BREAK_SCORE = 2.0        # live price beyond the previous-day level
CONFIRMED_BREAK_SCORE = 2.5   # the collector's closed 5-minute bar beyond it
VWAP_SCORE = 0.5         # a supporting reason only
NEAR_SCORE = 1.0         # near the previous-day level (the old hot rule)
CONFIRMED_UP, CONFIRMED_DOWN = "BREAKOUT_PDH", "BREAKDOWN_PDL"


@dataclass(frozen=True)
class ShortlistSettings:
    """The env-tuned values (pacing.PassTuning scanner_*; settings registry ops.ideas_scanner_*). UNCALIBRATED."""
    top_n: int = 20
    gap_pct: float = 1.0
    volume_x: float = 1.5
    rs_pct: float = 1.0


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _pct(value: float | None, base: float | None) -> float | None:
    if value is None or base is None or base <= 0:
        return None
    return (value - base) / base * 100.0


def change_pct(quote: Mapping | None) -> float | None:
    """A quote row's change vs the previous close (last_price vs ohlc close), %; None when either is unknown."""
    quote = quote or {}
    return _pct(_num(quote.get("last_price")), _num(quote.get("close")))


def collector_index(payload: Mapping | None) -> dict[str, dict]:
    """{symbol: {"tags": set, "rel_volume": float | None}} from the collector's GET /scanner answer (its top rising /
    falling rows carry tags and relative volume; ``breakouts`` / ``breakdowns`` name every stock with a closed 5-minute
    bar beyond PDH / PDL). A stale or missing payload gives {} (the quote filters still rank)."""
    if not isinstance(payload, Mapping) or payload.get("stale"):
        return {}
    out: dict[str, dict] = {}
    for row in list(payload.get("rising") or []) + list(payload.get("falling") or []):
        if isinstance(row, Mapping) and row.get("symbol"):
            out[str(row["symbol"])] = {"tags": set(row.get("tags") or []), "rel_volume": _num(row.get("rel_volume"))}
    for key, tag in (("breakouts", CONFIRMED_UP), ("breakdowns", CONFIRMED_DOWN)):
        for symbol in payload.get(key) or []:
            out.setdefault(str(symbol), {"tags": set(), "rel_volume": None})["tags"].add(tag)
    return out


def vwap_of(bars: Iterable | None) -> float | None:
    """Session VWAP of closed 1-minute bars (typical price x volume / volume); None without volume."""
    pv = vol = 0.0
    for b in bars or ():
        v = float(getattr(b, "volume", 0) or 0)
        if v > 0:
            pv += (b.high + b.low + b.close) / 3.0 * v
            vol += v
    return pv / vol if vol > 0 else None


def volume_pace(volume: float | None, avg_daily: float | None, elapsed: float | None) -> float | None:
    """Today's volume against the average day's volume scaled to the share of the session gone (0 < elapsed <= 1)."""
    if volume is None or avg_daily is None or avg_daily <= 0 or elapsed is None or elapsed <= 0:
        return None
    return volume / (avg_daily * min(1.0, elapsed))


def score_symbol(quote: Mapping, prev, *, nifty_change: float | None, collector: Mapping | None,
                 near: float | None, hot_atr: float, vwap: float | None, elapsed: float | None,
                 cfg: ShortlistSettings) -> tuple[float, list[str]]:
    """(score, reasons in plain words) of one stock. ``quote``: a batch quote row (last_price, open, close = previous
    close, volume, average_price); ``prev``: the previous session's daily context (high, low, close, avg_volume20)."""
    price = _num(quote.get("last_price"))
    pdc = _num(quote.get("close")) or _num(getattr(prev, "close", None))
    change = _pct(price, pdc)
    up = change is None or change >= 0
    score, reasons = 0.0, []

    gap = _pct(_num(quote.get("open")), pdc)
    if gap is not None and abs(gap) >= cfg.gap_pct:
        score += min(COMPONENT_CAP, abs(gap) / cfg.gap_pct)
        reasons.append(f"opened {abs(gap):.1f}% {'higher' if gap > 0 else 'lower'}")

    tags = set((collector or {}).get("tags") or ())
    rel = _num((collector or {}).get("rel_volume"))
    if rel is None:
        rel = volume_pace(_num(quote.get("volume")), _num(getattr(prev, "avg_volume20", None)), elapsed)
    if rel is not None and rel >= cfg.volume_x:
        score += min(COMPONENT_CAP, rel / cfg.volume_x)
        reasons.append(f"volume {rel:.1f}x its usual")

    pdh, pdl = _num(getattr(prev, "high", None)), _num(getattr(prev, "low", None))
    broke = False
    if CONFIRMED_UP in tags or CONFIRMED_DOWN in tags:
        upward = CONFIRMED_UP in tags and (CONFIRMED_DOWN not in tags or up)
        score += CONFIRMED_BREAK_SCORE
        reasons.append("closed above yesterday's high" if upward else "closed below yesterday's low")
        broke = True
    elif price is not None and pdh is not None and price > pdh:
        score += BREAK_SCORE
        reasons.append("above yesterday's high")
        broke = True
    elif price is not None and pdl is not None and price < pdl:
        score += BREAK_SCORE
        reasons.append("below yesterday's low")
        broke = True
    if not broke and near is not None and near <= hot_atr and price is not None and pdh is not None and pdl is not None:
        score += NEAR_SCORE
        reasons.append("near yesterday's high" if abs(pdh - price) <= abs(price - pdl) else "near yesterday's low")

    if change is not None and nifty_change is not None:
        rs = change - nifty_change
        if abs(rs) >= cfg.rs_pct:
            score += min(COMPONENT_CAP, abs(rs) / cfg.rs_pct)
            reasons.append(f"{abs(rs):.1f}% {'stronger' if rs > 0 else 'weaker'} than NIFTY")

    if price is not None and vwap is not None and change is not None and change != 0:
        if (price > vwap) == (change > 0) and price != vwap:
            score += VWAP_SCORE
            reasons.append("above the day's average price (VWAP)" if price > vwap
                           else "below the day's average price (VWAP)")
    return round(score, 2), reasons


def rank(symbols: Iterable[str], quotes: Mapping[str, Mapping], prevs: Mapping[str, Any], *,
         nifty_change: float | None, collector: Mapping[str, Mapping], near: Mapping[str, float | None],
         hot_atr: float, vwaps: Mapping[str, float | None], elapsed: float | None, cfg: ShortlistSettings,
         as_of: datetime, collector_state: str) -> dict:
    """The shortlist block: ``{as_of, picked: [{symbol, reasons, score}], universe, skipped, ...}``. ``universe`` = the
    stocks ranked this minute; ``skipped`` = how many had no live price or no previous-day context (left unranked, never
    guessed). Ties are broken by symbol so the same inputs give the same list."""
    scored, no_price, no_prev, universe = [], 0, 0, 0
    for symbol in symbols:
        universe += 1
        quote = quotes.get(symbol)
        if not quote or _num(quote.get("last_price")) is None:
            no_price += 1
            continue
        prev = prevs.get(symbol)
        if prev is None:
            no_prev += 1
            continue
        score, reasons = score_symbol(quote, prev, nifty_change=nifty_change, collector=collector.get(symbol),
                                      near=near.get(symbol), hot_atr=hot_atr, vwap=vwaps.get(symbol), elapsed=elapsed,
                                      cfg=cfg)
        if score > 0:
            scored.append((score, symbol, reasons))
    scored.sort(key=lambda row: (-row[0], row[1]))
    picked = [{"symbol": s, "reasons": r, "score": sc} for sc, s, r in scored[:max(0, int(cfg.top_n))]]
    return {"as_of": as_of.isoformat(), "picked": picked, "universe": universe,
            "skipped": {"no_price": no_price, "no_previous_day": no_prev, "total": no_price + no_prev},
            "candidates": len(scored), "top_n": int(cfg.top_n), "collector": collector_state,
            "nifty_change_pct": None if nifty_change is None else round(nifty_change, 2),
            "settings": {"top_n": int(cfg.top_n), "gap_pct": cfg.gap_pct, "volume_x": cfg.volume_x,
                         "rs_pct": cfg.rs_pct, "status": "UNCALIBRATED"}}


def view(block: Mapping | None, *, session_open: bool, now: datetime) -> dict:
    """The read-time shape (ideas status, Desk watch): the stored shortlist plus whether the market is in session NOW
    (shared.session), so a closed market is said as 'Closed - last scan 15:29', never shown as a live list."""
    if not isinstance(block, Mapping) or not block.get("as_of"):
        return {"as_of": None, "picked": [], "universe": 0, "skipped": {"no_price": 0, "no_previous_day": 0, "total": 0},
                "session_open": session_open, "state": "NONE",
                "label": "No scan yet today" if session_open else "Closed - no scan yet"}
    out = dict(block)
    out["session_open"] = session_open
    if session_open:
        out["state"] = "LIVE"
        n = len(block.get("picked") or [])
        out["label"] = f"Scanner: {n} stock{'' if n == 1 else 's'} picked"
    else:
        out["state"] = "CLOSED"
        try:
            at = datetime.fromisoformat(str(block["as_of"]))
            stamp = at.astimezone(IST).strftime("%H:%M")
            same_day = at.astimezone(IST).date() == now.astimezone(IST).date()
            out["label"] = f"Closed - last scan {stamp}" if same_day else \
                f"Closed - last scan {at.astimezone(IST).strftime('%d %b %H:%M')}"
        except (TypeError, ValueError):
            out["label"] = "Closed - last scan time unknown"
    return out
