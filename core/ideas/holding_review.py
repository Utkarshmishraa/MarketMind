"""T-3427 (owner 13 Nov 2026): the holding review. For every Kite holding of every registered account: its trend, its
support and resistance zones, a stop, targets (break-even first), a horizon and the measured chance of reaching
break-even inside it, one action word with the facts behind it, and "After you exit": up to three researched ideas
that have a measured edge. RESEARCH, not advice: nothing here places, modifies or cancels an order, approves an idea
or gates anything; the owner decides.

Method (every number below the line marked UNCALIBRATED is a chosen setting, not a fitted one, and the read says so):

* Day bars: the backtest's 10-year cash day store (backtest.core.data.Cache.daily, Kite candles adjusted for splits
  and bonuses), joined with the ideas service's stored day bars for any later session; a stock with neither says so.
* Trend: the 20, 50 and 200-day simple averages (shared.contracts.indicators.sma). Up: price above all three and the
  50 above the 200; down: price below the 50 and the 50 below the 200; otherwise mixed.
* Zones: swing lows / highs over the last ``zone_lookback`` sessions (a bar whose low / high is the lowest / highest
  of ``swing_sessions`` bars each side). Swings within ``zone_merge_atr`` x ATR(14) of each other join one zone; a
  zone is the price span of its swings (at least ``zone_min_width_atr`` x ATR wide) and its strength is the number of
  touches and the mean volume of the swing bars against their 20-session average volume. Zones under the price are
  support, above it resistance.
* Stop: under the nearest support zone by ``stop_buffer_atr`` x ATR; with no support zone under the price,
  ``fallback_stop_atr`` x ATR under the price (named "ATR-based").
* Targets: your average cost (break-even) first when the price is under it, then the lower edge of each resistance
  zone above the first target (up to two more).
* Horizon and odds (from history): every past session of this stock with a full ``max_horizon_sessions`` window after
  it is a start; a start "reached" when a later day's high came to the needed rise (first target / price - 1). The
  horizon is the median and 75th percentile of sessions the reached starts took; the odds are the share of all starts
  that reached within that 75th percentile, with the number of starts. Starts overlap (neighbouring days share most of
  their window), so the independent cases are far fewer than the count; the read says so.
* Action word: "Hold to target" when the trend is up or the odds are at least ``hold_odds_min``; the exit case when the
  trend is down and the odds are under ``exit_odds_max``; otherwise "Reduce on strength" (sell part at the resistance
  zones on a rise). The 2-3 facts that decided it are written beside it. T-3929: the exit case's words match the price
  beside them (exit_words): "Stop 252.40: exit if it trades below" while the price is on the safe side of the stop,
  "Through the stop 252.40: exit" only when a believable price is at or past it (side-signed for a short).
* Fundamentals: Kite carries none and no fundamentals source is connected: shown as not available, never invented.
* After you exit: the newest tomorrow's watchlist picks with a stock buy setup (trend breakout / pullback) whose idea
  type has a measured edge in the one grade source (backtest_view_parts.family_grade: PROVEN or SMALL EDGE); entry
  zone = the trigger up to ``max_gap_atr`` x ATR above it (ideas.yaml, the live trigger's own limit), stop and target
  = the Flash idea's own levels (equity.flash_levels), horizon = that idea's holding period (lifecycle), with its
  backtest and paper record.

Batch job (config/batches.yaml ``holding_review``, after tomorrow_watchlist; jobs container):
    python -m ideas.holding_review night --session YYYY-MM-DD
reads every account's holdings from the broker (GET /zerodha/holdings, read-only), computes the review and keeps it in
the paper-ledger file (table ``holding_review``, one row per session). Read: GET /api/ideas/personal/holdings-review
(owner only at the front door). Exit 2 = configuration / database missing; 1 = no account's holdings could be read.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any, Callable, Iterable, Mapping, Sequence

from shared.contracts.indicators import atr as atr_series, sma

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

SCHEMA = "holding_review/1"
LABEL = "Research, not advice — you decide"
ROUTE = "/api/ideas/personal/holdings-review"
TABLE = """
CREATE TABLE IF NOT EXISTS holding_review (
  session TEXT PRIMARY KEY, computed_at TEXT NOT NULL, body_json TEXT NOT NULL);
"""
HOLD, REDUCE, EXIT = "HOLD", "REDUCE", "EXIT"
ACTION_WORDS = {HOLD: "Hold to target", REDUCE: "Reduce on strength"}   # EXIT is worded by exit_words (T-3929)
FUNDAMENTALS = {"available": False,
                "text": "Fundamentals not available: Kite gives prices only (no RoE, RoCE, growth or P/E), and no "
                        "fundamentals source is connected. Nothing here is a fundamental view."}


@dataclass(frozen=True)
class Settings:
    """UNCALIBRATED: chosen, not fitted (T-3427); every read carries them and says so."""
    history_sessions: int = 2520        # about 10 years of NSE sessions
    zone_lookback: int = 250            # about one year of swings
    swing_sessions: int = 5             # bars each side of a swing low / high
    zone_merge_atr: float = 1.0
    zone_min_width_atr: float = 0.5
    stop_buffer_atr: float = 0.5
    fallback_stop_atr: float = 2.0
    max_horizon_sessions: int = 756     # about 3 years
    year_sessions: int = 252            # the action word reads the chance within about one year
    min_starts: int = 250               # fewer history starts (about a year): no horizon or odds
    hold_odds_min: float = 0.5
    exit_odds_max: float = 0.25
    resistance_targets: int = 2

    def shown(self) -> dict:
        return {**self.__dict__, "status": "UNCALIBRATED"}


def _num(value: Any) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def _r(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def _price(value: float | None) -> str:
    return "—" if value is None else f"{value:,.2f}"


# ── trend ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def trend(closes: Sequence[float], price: float) -> dict:
    """{state: UP | DOWN | MIXED | UNKNOWN, sma20, sma50, sma200, text}. A missing average (short history) is None."""
    last = {p: (sma(closes, p)[-1] if len(closes) >= p else None) for p in (20, 50, 200)}
    s20, s50, s200 = last[20], last[50], last[200]
    if s50 is None or s200 is None:
        state = "UNKNOWN"
    elif price > s50 > s200 and (s20 is None or price > s20):
        state = "UP"
    elif price < s50 < s200:
        state = "DOWN"
    else:
        state = "MIXED"
    if s200 is None:
        text = f"under 200 sessions of history: trend not judged (20-day average {_price(_r(s20))})"
    else:
        side = "above" if price >= s200 else "below"
        text = (f"price {_price(price)} is {side} its 200-day average {_price(s200)}"
                f" (50-day {_price(s50)}, 20-day {_price(s20)})")
    return {"state": state, "sma20": _r(s20), "sma50": _r(s50), "sma200": _r(s200), "text": text}


# ── zones ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def swings(bars: Sequence, k: int) -> tuple[list[int], list[int]]:
    """Indexes of swing lows and swing highs: the lowest low / highest high of ``k`` bars each side (ties: the first)."""
    lows, highs = [], []
    for i in range(k, len(bars) - k):
        window = bars[i - k:i + k + 1]
        if bars[i].low <= min(b.low for b in window) and all(b.low > bars[i].low for b in bars[i - k:i]):
            lows.append(i)
        if bars[i].high >= max(b.high for b in window) and all(b.high < bars[i].high for b in bars[i - k:i]):
            highs.append(i)
    return lows, highs


def _volume_ratio(bars: Sequence, i: int) -> float | None:
    past = [b.volume for b in bars[max(0, i - 20):i] if b.volume]
    return bars[i].volume / (sum(past) / len(past)) if past and bars[i].volume else None


def zones(bars: Sequence, atr_now: float, cfg: Settings) -> list[dict]:
    """Price zones from the swing lows and highs of the last ``zone_lookback`` bars, low to high:
    {low, high, touches, volume_ratio, kinds}."""
    part = list(bars[-cfg.zone_lookback:])
    lo, hi = swings(part, cfg.swing_sessions)
    points = sorted([(part[i].low, i, "low") for i in lo] + [(part[i].high, i, "high") for i in hi])
    groups: list[list[tuple]] = []
    for p in points:
        if groups and p[0] - groups[-1][-1][0] <= cfg.zone_merge_atr * atr_now:
            groups[-1].append(p)
        else:
            groups.append([p])
    out = []
    half = cfg.zone_min_width_atr * atr_now / 2
    for g in groups:
        low, high = g[0][0], g[-1][0]
        if high - low < 2 * half:
            mid = (low + high) / 2
            low, high = mid - half, mid + half
        ratios = [r for r in (_volume_ratio(part, i) for _, i, _ in g) if r is not None]
        out.append({"low": _r(low), "high": _r(high), "touches": len(g),
                    "volume_ratio": _r(sum(ratios) / len(ratios), 2) if ratios else None,
                    "kinds": sorted({kind for _, _, kind in g})})
    return out


def _zone_text(z: Mapping) -> str:
    vol = f", swing-day volume {z['volume_ratio']:.1f}x average" if z.get("volume_ratio") else ""
    return f"{_price(z['low'])}-{_price(z['high'])} ({z['touches']} touch{'es' if z['touches'] != 1 else ''}{vol})"


# ── horizon and odds ─────────────────────────────────────────────────────────────────────────────────────────────────
def _pct(values: list[int], q: float) -> int:
    s = sorted(values)
    return s[min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))]


def trend_states(closes: Sequence[float]) -> list[str]:
    """The trend state (``trend``'s rule) of every session from its own close and averages; UNKNOWN before 200 bars."""
    s20, s50, s200 = sma(closes, 20), sma(closes, 50), sma(closes, 200)
    out = []
    for c, a20, a50, a200 in zip(closes, s20, s50, s200):
        if a50 is None or a200 is None:
            out.append("UNKNOWN")
        elif c > a50 > a200 and c > a20:
            out.append("UP")
        elif c < a50 < a200:
            out.append("DOWN")
        else:
            out.append("MIXED")
    return out


def recovery(bars: Sequence, need: float, cfg: Settings, state: str = "UNKNOWN") -> dict:
    """How long past rises of ``need`` (0.25 = +25%) took on this stock (the horizon: median and 75th percentile of the
    sessions every reached start took) and how often a start in the same trend state as now (``state``) reached it
    within that 75th percentile (the odds, with the number of starts; all starts when fewer than ``min_starts`` share
    the state). State NOT_ENOUGH_HISTORY when too few starts, NOT_SEEN when no start ever reached it."""
    n = len(bars)
    window = min(cfg.max_horizon_sessions, n - 1 - cfg.min_starts)
    if window < 20:
        return {"state": "NOT_ENOUGH_HISTORY", "starts": 0, "sessions_held": n,
                "text": f"only {n} sessions of history: no horizon or odds"}
    highs = [b.high for b in bars]
    starts = n - 1 - window
    hit: list[int | None] = []
    for t in range(starts):
        goal, took = bars[t].close * (1 + need), None
        for k in range(t + 1, t + window + 1):
            if highs[k] >= goal:
                took = k - t
                break
        hit.append(took)
    times = [x for x in hit if x is not None]
    states = trend_states([b.close for b in bars])[:starts]
    same = [i for i in range(starts) if states[i] == state] if state in ("UP", "DOWN", "MIXED") else []
    pool = same if len(same) >= cfg.min_starts else list(range(starts))
    words = {"UP": "uptrend", "DOWN": "downtrend", "MIXED": "mixed trend"}
    pool_words = (f"starts in a {words[state]} like now" if pool is same else "all starts (too few in today's trend state)")
    first, last = bars[0].session.isoformat(), bars[starts - 1].session.isoformat()
    base = {"starts": len(pool), "all_starts": starts, "reached_any": len(times), "window": window,
            "need_pct": _r(100 * need, 1), "from": first, "to": last, "pool": "SAME_TREND" if pool is same else "ALL",
            "separate_windows": round(starts / window, 1),
            "basis": "every past session with a full window after it is a start; neighbouring starts overlap, so the "
                     "independent cases are far fewer than the count; the stock is still listed today, so its own past "
                     "leans towards recoveries (survivorship)"}
    weak = (f" (history holds only about {starts / window:.1f} separate {window}-session windows: weak evidence)"
            if starts / window < 3 else "")
    if not times:
        return {**base, "state": "NOT_SEEN", "median": None, "p75": None, "odds": 0.0, "odds_year": 0.0,
                "text": f"a rise of {100 * need:.1f}% never came within {window} sessions from any of {starts:,} "
                        f"starts ({first} to {last}){weak}"}
    p50, p75 = _pct(times, 0.5), _pct(times, 0.75)
    within = sum(1 for i in pool if hit[i] is not None and hit[i] <= p75)
    odds = within / len(pool)
    year = min(cfg.year_sessions, window)
    in_year = sum(1 for i in pool if hit[i] is not None and hit[i] <= year)
    return {**base, "state": "OK", "median": p50, "p75": p75, "odds": _r(odds, 3), "reached": within,
            "year_sessions": year, "odds_year": _r(in_year / len(pool), 3), "reached_year": in_year,
            "text": f"past rises of {100 * need:.1f}% took a median {p50} sessions (75% within {p75}); from "
                    f"{pool_words}, {within:,} of {len(pool):,} reached it within {p75} sessions ({100 * odds:.0f}%), "
                    f"{in_year:,} within {year} sessions ({100 * in_year / len(pool):.0f}%){weak}"}


# ── one holding ──────────────────────────────────────────────────────────────────────────────────────────────────────
def action(trend_state: str, odds: float | None, cfg: Settings) -> str:
    if trend_state == "UP" or (odds is not None and odds >= cfg.hold_odds_min):
        return HOLD
    if trend_state == "DOWN" and (odds is None or odds < cfg.exit_odds_max):
        return EXIT
    return REDUCE


def exit_words(stop: Any, price: Any, short: bool = False) -> str:
    """T-3929 (17 Nov: "Exit below stop" beside a price 3.8% above the stop read as "exit now"): the exit case in words
    that match the facts beside them. A long's stop is crossed when the price is at or under it, a short's when it is at
    or over it; only then, on a believable price (a finite number above zero), the exit word; otherwise the condition.
    Advisory words only (D-006): nothing here places, modifies or cancels an order."""
    stop_n, price_n = _num(stop), _num(price)
    if stop_n is None:
        return "Exit case: no stop known"
    side = "above" if short else "below"
    crossed = price_n is not None and price_n > 0 and (price_n >= stop_n if short else price_n <= stop_n)
    return f"Through the stop {_price(stop_n)}: exit" if crossed else f"Stop {_price(stop_n)}: exit if it trades {side}"


def action_text(act: str | None, stop: Any, price: Any, quantity: Any = None) -> str | None:
    """The action word of one holding; the exit case through exit_words (a negative quantity is a short)."""
    if act == EXIT:
        q = _num(quantity)
        return exit_words(stop, price, short=q is not None and q < 0)
    return ACTION_WORDS.get(act) if act else None


def review(holding: Mapping, bars: Sequence, cfg: Settings = Settings(), source: str = "") -> dict:
    """One holding's review from its day bars (session order, adjusted) and its Kite row (symbol, quantity,
    avgPrice, ltp, sector). Pure."""
    symbol = str(holding.get("symbol") or holding.get("tradingsymbol") or "").upper()
    avg, ltp = _num(holding.get("avgPrice") or holding.get("average_price")), _num(holding.get("ltp") or holding.get("last_price"))
    bars = list(bars)[-cfg.history_sessions:]
    head = {"symbol": symbol, "exchange": holding.get("exchange") or "NSE", "quantity": _num(holding.get("quantity")),
            "avg_price": _r(avg), "sector": holding.get("sector") or "Sector not known", "fundamentals": FUNDAMENTALS,
            "label": LABEL, "history": {"sessions": len(bars), "source": source,
                                        "from": bars[0].session.isoformat() if bars else None,
                                        "to": bars[-1].session.isoformat() if bars else None}}
    price = ltp if ltp is not None else (bars[-1].close if bars else None)
    head["price"] = _r(price)
    if price is None or len(bars) < max(30, 2 * cfg.swing_sessions + 15):
        return {**head, "state": "NO_HISTORY", "action": None,
                "reasons": [f"{len(bars)} day bars stored for {symbol}: too few to review" if bars
                            else f"no day bars stored for {symbol}"]}
    closes = [b.close for b in bars]
    atr_now = atr_series([b.high for b in bars], [b.low for b in bars], closes, 14)[-1]
    tr = trend(closes, price)
    zs = zones(bars, atr_now, cfg)
    support = [z for z in zs if z["high"] < price]
    resistance = [z for z in zs if z["low"] > price]
    near_support = support[-1] if support else None
    if near_support:
        stop, stop_basis = near_support["low"] - cfg.stop_buffer_atr * atr_now, (
            f"under the support zone {_zone_text(near_support)} by {cfg.stop_buffer_atr} x ATR {atr_now:,.2f}")
    else:
        stop, stop_basis = price - cfg.fallback_stop_atr * atr_now, (
            f"ATR-based: no support zone under the price, so {cfg.fallback_stop_atr} x ATR {atr_now:,.2f} under it")
    stop = max(stop, 0.0)
    targets = []
    if avg is not None and avg > price:
        targets.append({"price": _r(avg), "kind": "BREAK_EVEN", "text": f"break-even (your average cost) {_price(avg)}"})
    floor = targets[0]["price"] if targets else price
    for z in [z for z in resistance if z["low"] > floor][:cfg.resistance_targets]:
        targets.append({"price": z["low"], "kind": "RESISTANCE", "text": f"resistance zone {_zone_text(z)}"})
    first = targets[0]["price"] if targets else None
    rec = recovery(bars, first / price - 1, cfg, tr["state"]) if first else {"state": "NO_TARGET", "text": "no target above the price"}
    odds = rec.get("odds_year") if rec.get("state") in ("OK", "NOT_SEEN") else None
    act = action(tr["state"], odds, cfg)
    need = 100 * (first / price - 1) if first else None
    facts = [tr["text"] + {"UP": " (uptrend)", "DOWN": " (downtrend)", "MIXED": " (mixed trend)"}.get(tr["state"], "")]
    if first:
        facts.append(f"{targets[0]['text']} needs +{need:.1f}%; {rec['text']}")
    facts.append(f"stop {_price(stop)}: {stop_basis}"
                 + (f"; it sits {100 * (price - stop) / price:.1f}% under the price" if price else ""))
    in_profit = avg is not None and price >= avg
    return {**head, "state": "OK", "action": act, "action_text": action_text(act, stop, price, head["quantity"]),
            "in_profit": in_profit, "pnl_pct": _r(100 * (price / avg - 1), 1) if avg else None,
            "atr": _r(atr_now), "trend": tr, "stop": {"price": _r(stop), "basis": stop_basis, "status": "UNCALIBRATED"},
            "targets": targets, "support": list(reversed(support))[:3], "resistance": resistance[:3],
            "horizon": rec, "reasons": facts[:3], "short": short_lines(rec, stop, price, targets)}


def short_lines(rec: Mapping, stop: float, price: float, targets: list[dict]) -> dict:
    """The card's few words, written here so the web shows them as they are (no maths in the web app)."""
    ok = rec.get("state") == "OK"
    horizon = (f"median {rec['median']} sessions, 75% within {rec['p75']}" if ok
               else "not seen in this stock's history" if rec.get("state") == "NOT_SEEN"
               else rec.get("text") or "no horizon")
    odds = (f"{100 * rec['odds_year']:.0f}% within {rec['year_sessions']} sessions ({rec['reached_year']:,} of "
            f"{rec['starts']:,} past starts)" if ok
            else f"0 of {rec['starts']:,} past starts" if rec.get("state") == "NOT_SEEN" else "no measure")
    first = targets[0] if targets else None
    return {"stop": f"{_price(_r(stop))} ({100 * (price - stop) / price:.1f}% under)",
            "target": (f"{_price(first['price'])} ({'break-even' if first['kind'] == 'BREAK_EVEN' else 'resistance'}, "
                       f"+{100 * (first['price'] / price - 1):.1f}%)") if first else "no target above the price",
            "more_targets": ", ".join(_price(t["price"]) for t in targets[1:]),
            "horizon": horizon, "odds": odds}


# ── after you exit ───────────────────────────────────────────────────────────────────────────────────────────────────
EDGE_GRADES = ("PROVEN", "SMALL EDGE")


def after_exit(picks: Iterable[Mapping], grade_of: Callable[[str, str], dict | None],
               levels_of: Callable[[Mapping, Mapping], dict | None], limit: int = 3) -> dict:
    """Up to ``limit`` ideas from tomorrow's watchlist picks: a stock BUY setup whose idea type grades PROVEN or SMALL
    EDGE (``grade_of(family, side)`` -> {grade, basis, ...}); ``levels_of(pick, type)`` -> {entry_low, entry_high, stop,
    target, horizon_sessions} or None. Pure."""
    ideas, skipped = [], 0
    for p in picks:
        for t in p.get("types") or []:
            if t.get("kind") != "EQUITY" or t.get("side") != "BUY":
                continue
            g = grade_of(str(t.get("family")), "BUY")
            if not g or g.get("grade") not in EDGE_GRADES:
                skipped += 1
                continue
            lv = levels_of(p, t)
            if not lv:
                skipped += 1
                continue
            ev = t.get("evidence") or {}
            ideas.append({"symbol": p.get("symbol"), "setup": t.get("words") or t.get("family"), "family": t.get("family"),
                          "grade": g["grade"], "grade_basis": g.get("basis"), **lv,
                          "record": [x for x in (ev.get("backtest_text"), ev.get("paper_text")) if x],
                          "reasons": list(p.get("reasons") or [])[:3], "label": LABEL})
            break
        if len(ideas) >= limit:
            break
    return {"ideas": ideas, "label": LABEL, "skipped_without_edge": skipped,
            "basis": "tomorrow's watchlist picks with a stock buy setup whose idea type has a measured edge (PROVEN or "
                     "SMALL EDGE); entry zone, stop and target are that idea's own rules; research only"}


# ── store ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def write(ledger, body: dict) -> None:
    with ledger.connect() as conn:
        conn.executescript(TABLE)
        conn.execute("INSERT OR REPLACE INTO holding_review (session, computed_at, body_json) VALUES (?,?,?)",
                     (body["session"], body["computed_at"], json.dumps(body, sort_keys=True, default=str)))


def read(ledger) -> dict | None:
    """The newest review, or None. Read only: a GET never creates the file or the table."""
    if not ledger.exists():
        return None
    with ledger.read() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='holding_review'").fetchone():
            return None
        row = conn.execute("SELECT body_json FROM holding_review ORDER BY session DESC LIMIT 1").fetchone()
    return reword(json.loads(row[0])) if row else None


def reword(body: dict) -> dict:
    """T-3929: every stored holding's action words from its own stored facts (action, stop, price), so a review kept
    before this fix reads like a new one ("Stop 252.40: exit if it trades below", not "Exit below stop"). When the
    review is made and what it decided are unchanged."""
    for account in body.get("accounts") or []:
        for h in (account.get("holdings") or []) if isinstance(account, dict) else []:
            if isinstance(h, dict) and h.get("state") == "OK" and h.get("action"):
                h["action_text"] = action_text(h["action"], (h.get("stop") or {}).get("price"), h.get("price"),
                                               h.get("quantity"))
    return body


def view(body: dict | None, account: str | None = None) -> dict:
    """The read's answer: the newest review (one account when asked), or WAITING with the reason."""
    if body is None:
        return {"state": "WAITING", "label": LABEL,
                "reason": "The holding review is computed after the close; none is stored yet."}
    accounts = body.get("accounts") or []
    if account:
        accounts = [a for a in accounts if a.get("account") == account]
    return {**body, "state": "OK", "accounts": accounts}


# ── job inputs (I/O) ─────────────────────────────────────────────────────────────────────────────────────────────────
def server_url() -> str:
    docker = os.getenv("MARKETMIND_DOCKER_NETWORK") == "1"
    return (os.getenv("SERVER_INTERNAL_URL") or ("http://broker:8000" if docker else "http://127.0.0.1:8000")).rstrip("/")


def read_holdings(account: str) -> tuple[list[dict] | None, str | None]:
    """(rows, None) or (None, why): the broker's read-only holdings of one account. The body is never logged."""
    import httpx
    from shared.observability.service_token import service_headers
    try:
        response = httpx.get(f"{server_url()}/zerodha/holdings", params={"account": account}, timeout=60,
                             headers=service_headers())
    except httpx.HTTPError as exc:
        return None, f"broker unreachable ({type(exc).__name__})"
    if response.status_code != 200:
        detail = ""
        try:
            detail = str(response.json().get("detail") or "")
        except ValueError:
            pass
        return None, f"holdings not read (HTTP {response.status_code}{': ' + detail if detail else ''})"
    rows = response.json()
    return (rows, None) if isinstance(rows, list) else (None, "holdings answer was not a list")


def bars_reader(store, long_name: Callable[[str], str] = str) -> Callable[[str], tuple[list, str]]:
    """symbol -> (day bars, source words): the backtest's day store, then the ideas day store for later sessions.
    ``long_name`` gives the backtest store's name of a symbol (an index key NIFTY_50 is "NIFTY 50" there)."""
    cache = None
    try:
        from backtest.core import data_root, load_config
        from backtest.core.data import Cache
        config = load_config()
        root = data_root(config)
        cache = Cache(root, config) if root else None
    except Exception:  # noqa: BLE001 - no backtest store: the ideas day store alone, said per holding
        _log.warning("holding_review_backtest_store_unreadable", exc_info=True)

    def read_one(symbol: str) -> tuple[list, str]:
        long = []
        if cache is not None:
            try:
                long = cache.daily(long_name(symbol))
            except Exception:  # noqa: BLE001 - one unreadable series: the other store, said per holding
                _log.warning("holding_review_day_store_unreadable symbol=%s", symbol, exc_info=True)
        recent = store.daily_bars(symbol) if store is not None else []
        last = long[-1].session if long else None
        joined = list(long) + [b for b in recent if last is None or b.session > last]
        source = ("backtest day store (Kite, adjusted)" if long else "") + (
            (" + " if long else "") + "ideas day store" if len(joined) > len(long) else "")
        return joined, source or "none"
    return read_one


def edge_inputs(trading_db, store, params: dict) -> tuple[list, Callable, Callable]:
    """(newest watchlist picks, grade_of, levels_of) for after_exit; each part degrades to empty when unreadable."""
    from ideas import backtest_view_parts as parts
    from ideas.ideas.equity import daily_contexts, flash_levels, round_level
    from ideas.ideas.lifecycle import time_limit_sessions
    from ideas.paper_ledger import PaperLedger, ledger_path
    from ideas.tomorrow_watchlist_read import read as read_list
    row = read_list(PaperLedger(ledger_path(trading_db)))
    picks = (row or {}).get("body", {}).get("picks") or []
    try:
        from ideas import backtest_summary
        from backtest import research_rules
        summary, research = backtest_summary.page_summary(), research_rules.view()
    except Exception:  # noqa: BLE001 - no backtest read: no idea can show an edge, said on the card
        _log.warning("holding_review_backtest_unreadable", exc_info=True)
        summary, research = {}, None
    recent_ok = ((summary or {}).get("recent") or {}).get("state") == "OK"
    rows = (summary or {}).get("families") or []

    def grade_of(family: str, side: str) -> dict | None:
        best = None
        for f in rows:
            if str(f.get("family")) == family and str(f.get("side")) == side:
                g = parts.family_grade(f, recent_ok, research, rows)
                if best is None or (g["grade"] in EDGE_GRADES and (best["grade"] not in EDGE_GRADES
                                                                    or g["grade"] == EDGE_GRADES[0])):
                    best = g
        return best

    lookback = int(params["equity"]["breakout"]["lookback_sessions"])

    def levels_of(pick: Mapping, t: Mapping) -> dict | None:
        bars = store.daily_bars(pick.get("daily_key") or pick.get("symbol"))
        ctx = daily_contexts(str(pick.get("symbol")), bars, lookback=lookback)[-1] if bars else None
        trigger = _num(t.get("level"))
        if ctx is None or ctx.atr is None or trigger is None:
            return None
        target, stop = flash_levels("BUY", trigger, ctx, params)
        return {"entry_low": trigger, "entry_high": round_level(trigger + params["equity"]["max_gap_atr"] * ctx.atr, ctx),
                "stop": stop, "target": target, "horizon_sessions": time_limit_sessions("FLASH", params),
                "horizon_text": f"up to {time_limit_sessions('FLASH', params)} sessions (the idea's own holding period)"}
    return picks, grade_of, levels_of


def build(session: str, now: datetime, accounts: Sequence, holdings_of: Callable, bars_of: Callable,
          exit_ideas: dict, cfg: Settings = Settings()) -> dict:
    out = []
    for a in accounts:
        rows, why = holdings_of(a.id)
        entry = {"account": a.id, "label": a.label, "role": a.role}
        if rows is None:
            out.append({**entry, "state": "NOT_READ", "reason": why, "holdings": []})
            continue
        reviews = []
        for h in rows:
            symbol = str(h.get("symbol") or h.get("tradingsymbol") or "").upper()
            if not symbol:
                continue
            bars, source = bars_of(symbol)
            reviews.append(review(h, bars, cfg, source))
        out.append({**entry, "state": "OK", "holdings": reviews})
    return {"schema": SCHEMA, "label": LABEL, "session": session, "computed_at": now.isoformat(timespec="seconds"),
            "accounts": out, "after_exit": exit_ideas, "settings": cfg.shown(), "method": __doc__.split("Batch job")[0].strip(),
            "fundamentals": FUNDAMENTALS}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-3427 holding review (RESEARCH, not advice; never an order).")
    parser.add_argument("action", choices=("night", "show"))
    parser.add_argument("--session", default=None, help="IST session date YYYY-MM-DD (default: today IST)")
    parser.add_argument("--db", default=None, help="trading database (default: ORCHESTRATOR_DB_PATH)")
    args = parser.parse_args(argv)
    from ideas import clock as clk
    from ideas.clock import IST
    from ideas.config import trading_db_path
    from shared.contracts.ideas_params import load_params
    from ideas.ideas.store import IdeaStore
    from ideas.paper_ledger import PaperLedger, ledger_path, report_job
    from shared.contracts.kite_session import load_accounts
    db = Path(args.db) if args.db else trading_db_path()
    if not db.is_file():
        print(f"CONFIG: idea database not found: {db}", file=sys.stderr, flush=True)
        return 2
    ledger = PaperLedger(ledger_path(db))
    if args.action == "show":
        print(json.dumps(view(read(ledger)), indent=2, default=str))
        return 0
    now = clk.now()
    session = args.session or now.astimezone(IST).date().isoformat()
    store = IdeaStore(db, "LIVE")   # read use only
    try:
        accounts, params = load_accounts(), load_params()
    except (OSError, ValueError, KeyError) as exc:
        print(f"CONFIG: kite_limits.yaml accounts or ideas.yaml unreadable ({type(exc).__name__}: {exc})",
              file=sys.stderr, flush=True)
        return 2
    try:
        exit_ideas = after_exit(*edge_inputs(db, store, params))
    except Exception as exc:  # noqa: BLE001 - the holdings review still runs; the card says why it has no ideas
        _log.warning("holding_review_after_exit_failed", exc_info=True)
        exit_ideas = {"ideas": [], "label": LABEL, "reason": f"the researched ideas could not be read ({type(exc).__name__})"}
    body = build(session, now, accounts, read_holdings, bars_reader(store), exit_ideas)
    read_ok = [a for a in body["accounts"] if a["state"] == "OK"]
    if not read_ok:
        print("no account's holdings could be read: "
              + "; ".join(f"{a['label']}: {a.get('reason')}" for a in body["accounts"]), file=sys.stderr, flush=True)
        return 1
    write(ledger, body)
    n = sum(len(a["holdings"]) for a in read_ok)
    detail = f"holding review {session}: {n} holdings in {len(read_ok)} account(s), {len(exit_ideas.get('ideas') or [])} after-exit ideas"
    report_job(n, n, n, detail=detail)
    print(detail, flush=True)
    return 0


def build_router(trading_db):
    """GET /api/ideas/personal/holdings-review[?account=]: the newest stored review (owner only at the front door)."""
    from fastapi import APIRouter, Query
    from ideas.paper_ledger import PaperLedger, ledger_path
    router = APIRouter()

    @router.get(ROUTE)
    def holdings_review(account: str | None = Query(default=None, max_length=16, pattern=r"^[a-z][a-z0-9_]*$")) -> dict:
        try:
            return view(read(PaperLedger(ledger_path(trading_db))), account)
        except Exception as exc:  # noqa: BLE001 - display read: unreadable is said, never an empty review
            _log.warning("holding_review_unreadable error=%s", type(exc).__name__)
            return {"state": "UNAVAILABLE", "label": LABEL, "reason": f"the stored review could not be read ({type(exc).__name__})"}
    return router


if __name__ == "__main__":
    sys.exit(main())
