"""T-2771 (owner 5 Nov 2026: "when we backtest, is the user shown which stocks got selected in the scan for the next
day market?"): Tomorrow's watchlist. RESEARCH, advisory only: nothing here creates, approves, sizes, routes or orders
anything, and no live rule reads it.

After the close, the F&O stocks and indices are ranked on their CLOSING facts, with no second scanner:
* the live scanner shortlist's scoring (ideas/ideas/scanner_shortlist.score_symbol, T-2686) applied to the day bar:
  the day's gap, its volume against the 20-session average, a close beyond the previous day's high / low and the
  strength against NIFTY 50;
* the daily facts the live list cannot see: a close near the day's high / low (tomorrow's previous-day levels), a
  narrow-range day (NR7 squeeze), the equity families' own setup detectors (ideas/ideas/equity.find_setups: trend
  breakout, trend pullback), the distance to the 52-week high, and results / board meetings / expiries on the next
  session (the market_events downloads, ideas/ideas/event_check.read_day_store).
The top ``top_n`` (config/tomorrow_watchlist.yaml, UNCALIBRATED) are the list. Each pick names the idea type that could
trigger and at what level, and that type's evidence: the backtest family row (ideas/backtest_summary), the paper
record (card_readiness.type_records) and the ONE lifecycle stage (ideas/ideas/type_lifecycle.stage).

Reads attach the GIFT NIFTY implied gap (market-data's one estimate, recorded from 06:30) when it is for the list's
session (``view``); a read never writes. The next session's after-close run records which picks fired (became ideas)
and how those ideas ended (ideas/outcome_records rows), so every list is scored against what happened. T-3098: reads also
show how each pick's share did on its day, from the recorded day candles (ideas/tomorrow_watchlist_result.py). T-3183: each pick
stores how stretched its close is, and a pick stretched the way it points is flagged and stays at its rank (config
stretched_flag_from_ema20_pct, UNCALIBRATED; owner 7 Nov: M&M's run is the target, a stretched pick is never removed).

Store: table ``tomorrow_watchlist`` of the paper-ledger file (written by the jobs container, read only by the ideas
service, as outcome_records / research_loop), one row per target session.

Batch job (config/batches.yaml ``tomorrow_watchlist``, after outcome_records):
    python -m ideas.tomorrow_watchlist night --session YYYY-MM-DD
records the fired picks of the list FOR that session, then builds the list for the next session when none exists
(idempotent: an existing list is never rebuilt; the scheduler's start-up catch-up runs it for a missed session). One-off
(docs/COMMANDS.md): ``python -m ideas.tomorrow_watchlist build`` builds the list for the session after the newest stored
close when none exists (``--force`` rebuilds). Exit 2 = configuration / missing input (not retried); 1 = the session's
day bars are not stored yet (retried by the scheduler's back-off).

T-3190 (owner 7 Nov: everything automatic): the evening's closes are provisional (T-3186), so after ideas' morning re-read the
loop runs ``python -m ideas.tomorrow_watchlist morning`` (jobs/loop.py): once the settled scan is saved the list for the coming
session is rebuilt from the corrected closes, once. Exit 3 = that scan is not saved yet (the loop asks again); 0 otherwise.

Owner 11 Nov 2026: ``python -m ideas.tomorrow_watchlist provisional`` (the jobs loop, about 15:10 IST) builds a PROVISIONAL
list for the next session in session, with this ranking on the day's bars so far (ideas/tomorrow_watchlist_provisional.py).
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

import shared.session
from shared.contracts.indicators import rsi
from ideas import clock as clk
from ideas.clock import IST
from ideas.ideas import scanner_shortlist as shortlist
from ideas.ideas.equity import daily_contexts, find_setups, rolling_extreme
from shared.contracts.daily_context import LONG_HIGH_SESSIONS
from ideas.tomorrow_watchlist_read import ADVISORY, KEY_TO_ROOT, LABEL, pick_names, read, read_rows, view_of
from ideas.tomorrow_watchlist_result import direction as _direction, price as _price

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

SCHEMA = "tomorrow_watchlist/1"
MORNING_WAIT = 3   # T-3190: the settled scan is not saved yet; the loop asks again
CONFIG_FILE = Path(__file__).resolve().parents[1] / "config" / "tomorrow_watchlist.yaml"
TABLE = """
CREATE TABLE IF NOT EXISTS tomorrow_watchlist (
  target_session TEXT PRIMARY KEY, built_from TEXT NOT NULL, built_at TEXT NOT NULL, body_json TEXT NOT NULL,
  fired_json TEXT, tracked_at TEXT);
"""
# The previous-day-level option family a close near the day's high (up) / low (down) could trigger: an index's staged
# rule, a stock's intraday rule (one pair per line, never a second copy of lifecycle.STAGED_FAMILIES)
LEVEL_FAMILY = {
    ("INDEX", "up"): "STAGED_BREAKOUT",
    ("INDEX", "down"): "STAGED_BREAKDOWN",
    ("STOCK", "up"): "INTRADAY_BREAKOUT",
    ("STOCK", "down"): "INTRADAY_BREAKDOWN",
}
WON_STATES = ("TARGET_HIT", "MANAGED_PROFIT_EXIT")
LOST_STATES = ("STOP_HIT",)


@dataclass(frozen=True)
class Settings:
    """config/tomorrow_watchlist.yaml (settings registry research.tomorrow_watchlist). UNCALIBRATED."""
    top_n: int = 12
    near_atr: float = 0.3
    narrow_range_sessions: int = 7
    high52_within_pct: float = 3.0
    stretched_flag_from_ema20_pct: float | None = None   # T-3183: None = the list only states the stretch
    scores: dict = field(default_factory=lambda: {"near_level": 1.0, "narrow_range": 1.0, "setup": 1.5, "high52": 1.0,
                                                  "results": 1.0, "expiry": 0.5})


def load_settings(path: Path = CONFIG_FILE) -> Settings:
    """Raises when the file or a key is missing (the job's configuration error)."""
    block = (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {})["tomorrow_watchlist"]
    scores = {k: float(v) for k, v in dict(block["scores"]).items()}
    out = Settings(top_n=int(block["top_n"]), near_atr=float(block["near_atr"]),
                   narrow_range_sessions=int(block["narrow_range_sessions"]),
                   high52_within_pct=float(block["high52_within_pct"]), scores=scores,
                   stretched_flag_from_ema20_pct=float(block["stretched_flag_from_ema20_pct"]))
    if out.top_n < 1 or out.narrow_range_sessions < 2:
        raise ValueError("config/tomorrow_watchlist.yaml: top_n >= 1 and narrow_range_sessions >= 2")
    return out


# ── pure ranking ─────────────────────────────────────────────────────────────────────────────────────────────────
def _pct(value: float | None, base: float | None) -> float | None:
    return None if value is None or not base else (value - base) / base * 100.0


# The live list's words describe a moving price; at the close they describe the day.
_CLOSING_WORDS = {"above yesterday's high": "closed above the previous day's high",
                  "below yesterday's low": "closed below the previous day's low"}


def _closing_reason(reason: str) -> str:
    if reason in _CLOSING_WORDS:
        return _CLOSING_WORDS[reason]
    return f"{reason} today" if reason.startswith(("opened", "volume")) or "than NIFTY" in reason else reason


def display_name(key: str) -> str:
    """The name a trader knows: the option root for an index (NIFTY_50 -> NIFTY), the stock symbol otherwise."""
    return KEY_TO_ROOT.get(key, key)


def _type(family: str, side: str, kind: str, level: float, words: str) -> dict:
    return {"family": family, "side": side, "kind": kind, "level": round(level, 2), "words": words}


def _nearer_high(today) -> bool:
    return (today.high - today.close) <= (today.close - today.low)


def day_direction(today, prev) -> str:
    """T-3104: 'up', 'down' or 'mixed' from what the day did. A close beyond the previous day's high / low decides (the
    level actually broken); otherwise the day's move and where the close sits in the day's range must agree."""
    if today.close > prev.high:
        return "up"
    if today.close < prev.low:
        return "down"
    if today.close > prev.close and _nearer_high(today):
        return "up"
    if today.close < prev.close and not _nearer_high(today):
        return "down"
    return "mixed"


def direction_note(today, prev) -> str | None:
    """The sentence for a mixed day, None when the day has one direction."""
    if day_direction(today, prev) != "mixed":
        return None
    moved = "unchanged" if today.close == prev.close else "up" if today.close > prev.close else "down"
    return (f"Mixed day: {moved} on the day but closed nearer the day's {'high' if _nearer_high(today) else 'low'}, "
            "so it could go either way")


# ── how stretched the close is (T-3183) ────────────────────────────────────────────────────────────────────────────
def _closed_week_rsi(bars: list, next_session: date | None) -> list[float | None]:
    """Per bar, the RSI of the CLOSED weekly candles known at that bar's close (shared.contracts.indicators through
    equity.rsi). A week closes on its last session: the next bar is in a later ISO week; for the last bar that is
    ``next_session`` (the calendar's answer), and without one the forming week is left out (fail closed)."""
    closes, closed_at = [], []
    for i, bar in enumerate(bars):
        after = bars[i + 1].session if i + 1 < len(bars) else next_session
        if after is not None and after.isocalendar()[:2] != bar.session.isocalendar()[:2]:
            closes.append(bar.close)
            closed_at.append(i)
    values = rsi(closes) if closes else []
    out, k = [], -1
    for i in range(len(bars)):
        while k + 1 < len(closed_at) and closed_at[k + 1] <= i:
            k += 1
        out.append(values[k] if k >= 0 else None)
    return out


def _rounded(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(value, digits)


def stretch_series(bars: list, contexts: list, next_session: date | None = None) -> list[dict]:
    """One stretch per closed daily bar, each from that bar and earlier ones: % from EMA 20 and RSI 14 of the day (the
    daily contexts, the one indicator code), RSI 14 of the closed weeks, % from the 252-session high and low (None with
    a shorter history; the same 252 sessions as the 52-week high fact)."""
    weeks = _closed_week_rsi(bars, next_session)
    highs = rolling_extreme([b.high for b in bars], LONG_HIGH_SESSIONS, True)
    lows = rolling_extreme([b.low for b in bars], LONG_HIGH_SESSIONS, False)
    out = []
    for i, ctx in enumerate(contexts):
        year = i + 1 >= LONG_HIGH_SESSIONS
        out.append({"pct_from_ema20": _rounded(_pct(ctx.close, ctx.ema20)), "rsi_day": _rounded(ctx.rsi),
                    "rsi_week": _rounded(weeks[i]), "pct_from_year_high": _rounded(_pct(ctx.close, highs[i])) if year else None,
                    "pct_from_year_low": _rounded(_pct(ctx.close, lows[i])) if year else None})
    return out


def far_from_ema20(way: str, stretch: Mapping, pct: float) -> bool:
    """The close is at least ``pct`` % from EMA 20 on the side the pick points to (under it for 'down', over it for 'up')."""
    value = stretch.get("pct_from_ema20")
    return value is not None and (value <= -pct if way == "down" else value >= pct)


def mark_stretched(picks: list[dict], pct: float | None) -> None:
    """T-3183: each pick says whether it is stretched the way it points. The flag changes no score, rank or place on the list."""
    for p in picks:
        p["stretched"] = bool(pct is not None and p["types"]
                              and far_from_ema20(_direction(p["types"][0]), p.get("stretch") or {}, pct))


# ── one side per pick, and the market's side (T-3215) ─────────────────────────────────────────────────────────────
# T-3215 (owner, list for Sun 8 Nov 2026: HAL "option buy (PE) on a break below 4,828" and "stock buy (trend pullback)
# above 4,998.30" in one pick): the option side followed the day while the equity setup followed the trend, so one pick
# named both sides. ``prefer`` says which decides when they disagree: "setup" (the equity setup's side) or "day" (the
# day's direction; a mixed day takes the setup's side). None = no agreement: the list before T-3215, kept only as the
# control of backtest/tools/tomorrow_watchlist_side_study.py.
# The market's side: the sign of NIFTY 50's day move when it is at least NIFTY_DAY_MIN_PCT. A pick against it is listed after
# the others ("downrank") or left out ("drop").
# Live choice, UNCALIBRATED (no variant passed the pre-registered bar): the study (RECONSTRUCTED, 1,679 development sessions
# 2017-2024, the share's next-session move after futures fees, NOT option results; 14 tries in backtest/research_trials.jsonl,
# config version 173136461b96) measured per list slot against today's list (-0.130 %): one side "day" -0.006 % (t -1.6),
# "setup" -0.006 % (t -1.2), both noise, so "day" keeps the list's own side and drops the setup that disagrees; the market
# by NIFTY's day move, downrank, +0.029 % (t 2.2, below the t 3 bar; both halves and 75 % of years above zero; 3 sessions
# on: -0.021 %); by NIFTY's closed day and week EMA 9/20 trend (the owner's index rule) +0.000 % (t 0.0), so the trend is
# not used. "day" with NIFTY's day move: +0.023 % (t 1.6).
SIDE_PREFERS = ("setup", "day")
SIDE_PREFER = "day"
MARKET_MODES = ("downrank", "drop")
NIFTY_DAY_MIN_PCT = 0.5
MARKET_MODE: str | None = "downrank"
MARKET_WORDS = {1: "up", -1: "down", 0: "not agreed"}


def _setup_way(setup) -> str:
    return "up" if setup.side == "BUY" else "down"


def sides_of(today, prev, setups: list, prefer: str | None) -> tuple[list[str], list]:
    """(the option sides the pick names, first one first; the equity setups it keeps). One side, except a mixed day
    with no setup, which names both with the day's move first (and says so: "could go either way")."""
    way = day_direction(today, prev)
    if way == "mixed":
        up_first = today.close > prev.close or (today.close == prev.close and _nearer_high(today))
        day_ways = ["up", "down"] if up_first else ["down", "up"]
    else:
        day_ways = [way]
    if prefer is None:
        return day_ways, list(setups)
    if prefer not in SIDE_PREFERS:
        raise ValueError(f"prefer: one of {SIDE_PREFERS} or None")
    if not setups:
        return day_ways, []
    side = _setup_way(setups[0]) if prefer == "setup" or way == "mixed" else way
    return [side], [s for s in setups if _setup_way(s) == side]


def market_way(nifty_change: float | None) -> int | None:
    """NIFTY's day move: +1 up, -1 down (at least NIFTY_DAY_MIN_PCT), 0 neither, None not read (weighs nothing)."""
    if nifty_change is None:
        return None
    return 1 if nifty_change >= NIFTY_DAY_MIN_PCT else -1 if nifty_change <= -NIFTY_DAY_MIN_PCT else 0


def against_market(pick: Mapping, market: int | None) -> bool:
    """The pick names one side and it is the other side of a market that has one."""
    from ideas.tomorrow_watchlist_result import ways
    named = ways(pick)
    return bool(market) and len(named) == 1 and (named[0] == "up") != (market > 0)


def market_order(picks: list[dict], market: int | None, mode: str | None) -> list[dict]:
    """Best first with the market weighed: "downrank" lists the picks against it after the rest (each group keeps its
    order), "drop" leaves them out; None, or a market with no side, changes nothing."""
    if mode is None or not market:
        return list(picks)
    if mode == "drop":
        return [p for p in picks if not against_market(p, market)]
    if mode == "downrank":
        return sorted(picks, key=lambda p: against_market(p, market))
    raise ValueError(f"mode: one of {MARKET_MODES} or None")


def candidate_types(key: str, today, prev, setups: Iterable, ways: list[str] | None = None) -> list[dict]:
    """The idea types that could trigger next session and their levels: the previous-day-level option families on
    ``ways`` (sides_of; an index: the staged rule; a stock: the intraday rule), then every equity setup given."""
    segment = "INDEX" if key in KEY_TO_ROOT else "STOCK"
    option = {"up": _type(LEVEL_FAMILY[(segment, "up")], "BUY", "OPTION", today.high,
                          f"option buy (CE) on a break above {_price(today.high)}"),
              "down": _type(LEVEL_FAMILY[(segment, "down")], "BUY", "OPTION", today.low,
                            f"option buy (PE) on a break below {_price(today.low)}")}
    setups = list(setups)
    out = [option[w] for w in (ways if ways is not None else sides_of(today, prev, setups, None)[0])]
    for s in setups:
        verb = "above" if s.side == "BUY" else "below"
        what = "trend pullback" if s.family != "BREAKOUT" else "trend breakout" if s.side == "BUY" else "trend breakdown"
        out.append(_type(s.family, s.side, "EQUITY", s.trigger,
                         f"stock {'buy' if s.side == 'BUY' else 'sell'} ({what}) {verb} {_price(s.trigger)}"))
    return out


def score_close(key: str, bars: list, *, nifty_change: float | None, events: list[dict], params: dict,
                cfg: Settings, shortlist_cfg: shortlist.ShortlistSettings | None = None,
                next_session: date | None = None, prefer: str | None = SIDE_PREFER, keep: bool = False) -> dict | None:
    """One stock's / index's pick from its closed daily bars (the last bar = the session ranked), or None when it has
    too little history or no reason. ``events``: the market_events rows of the NEXT session for this name;
    ``next_session``: the calendar's next session (says whether this week's candle has closed)."""
    if len(bars) < 2:
        return None
    ctxs = daily_contexts(key, list(bars), lookback=int(params["equity"]["breakout"]["lookback_sessions"]))
    return score_day(key, bars, ctxs, len(bars) - 1, stretch_series(bars, ctxs, next_session)[-1],
                     nifty_change=nifty_change, events=events, params=params, cfg=cfg, shortlist_cfg=shortlist_cfg,
                     prefer=prefer, keep=keep)


def score_day(key: str, bars: list, ctxs: list, i: int, stretch: dict, *, nifty_change: float | None, events: list[dict],
              params: dict, cfg: Settings, shortlist_cfg: shortlist.ShortlistSettings | None = None,
              prefer: str | None = SIDE_PREFER, keep: bool = False) -> dict | None:
    """The pick of bar ``i`` from the name's daily contexts: nothing after ``i`` is read (the T-3183 and T-3215 studies
    walk a whole history through this one scoring). ``prefer``: sides_of, one side per pick; a setup on the other side
    is left out with its points. ``keep`` (T-3780, a strong runner): a pick even when no listing reason scored."""
    today, prev = ctxs[i], ctxs[i - 1]
    quote = {"last_price": today.close, "open": today.open, "close": prev.close, "volume": today.volume}
    score, words = shortlist.score_symbol(quote, prev, nifty_change=nifty_change, collector=None, near=None,
                                          hot_atr=0.0, vwap=None, elapsed=1.0,
                                          cfg=shortlist_cfg or shortlist.ShortlistSettings())
    reasons = [_closing_reason(w) for w in words]
    pts = cfg.scores
    if today.atr:
        to_high, to_low = (today.high - today.close) / today.atr, (today.close - today.low) / today.atr
        if min(to_high, to_low) <= cfg.near_atr:
            high = to_high <= to_low
            score += pts["near_level"]
            reasons.append(f"closed near the day's {'high' if high else 'low'} "
                           f"{_price(today.high if high else today.low)} (tomorrow's previous-day level)")
    span = [b.high - b.low for b in bars[max(0, i + 1 - cfg.narrow_range_sessions):i + 1]]
    if len(span) == cfg.narrow_range_sessions and span[-1] < min(span[:-1]):
        score += pts["narrow_range"]
        reasons.append(f"narrowest day range in {cfg.narrow_range_sessions} sessions (a squeeze)")
    ways, setups = sides_of(today, prev, find_setups(today, params), prefer)
    for s in setups:
        score += pts["setup"]
        reasons.append(("trend breakout setup" if s.family == "BREAKOUT" else "trend pullback setup")
                       + f" ({'up' if s.side == 'BUY' else 'down'})")
    if today.hh252_sessions and today.hh252_sessions >= 252 and today.hh252:
        below = (today.hh252 - today.close) / today.hh252 * 100.0
        if below <= cfg.high52_within_pct:
            score += pts["high52"]
            reasons.append("at its 52-week high" if below <= 0 else f"{below:.1f}% below its 52-week high")
    event_words = []
    for e in events:
        kind = e.get("event_type")
        if kind in ("RESULTS", "BOARD_MEETING"):
            score += pts["results"]
            event_words.append("results due next session" if kind == "RESULTS" else "board meeting next session")
        elif kind == "EXPIRY":
            score += pts["expiry"]
            event_words.append("contract expiry next session")
    reasons += sorted(set(event_words))
    if score <= 0 and not keep:
        return None
    return {"symbol": display_name(key), "daily_key": key, "segment": "INDEX" if key in KEY_TO_ROOT else "STOCK",
            "score": round(score, 2), "reasons": reasons, "close": round(today.close, 2),
            "day_high": round(today.high, 2), "day_low": round(today.low, 2), "previous_close": round(prev.close, 2),
            "change_pct": None if _pct(today.close, prev.close) is None else round(_pct(today.close, prev.close), 2),
            "direction_note": direction_note(today, prev), "stretch": stretch,
            "types": candidate_types(key, today, prev, setups, ways)}


# ── strong runners (T-3780) ──────────────────────────────────────────────────────────────────────────────────────
# Owner 7 Nov 2026 ("capture big runners and never filter a strong runner off the watchlist: flag it"; design V-26 of
# local-data/reviews/2026-11-17-product-vision-awareness.md): a name whose day move (close against the previous close,
# the list's own change_pct; up or down, so a put-side runner counts too) is in the day's top STRONG_RUNNER_TOP_PCT % of
# the ranked names stays on the list with a labelled flag, whatever would have removed it (no listing reason scored, the
# market's side in "drop" mode, the top_n cap). The share is the owner's design value, UNCALIBRATED (no study fixes it):
# the flag orders nothing above the list's own picks and never makes an alert, a gate or an order.
STRONG_RUNNER_TOP_PCT = 5.0
RUNNER_FILTERS = {"unscored": "no listing reason scored", "market": "against the market's side today",
                  "cap": "outside the top {top_n}"}


def day_moves(bars_by_key: Mapping[str, list], session: date) -> dict[str, float]:
    """{key: the % day move of ``session``} of every name whose last closed bar is that session (two bars at least)."""
    out = {}
    for key, bars in bars_by_key.items():
        closed = [b for b in bars if b.session <= session]
        if len(closed) >= 2 and closed[-1].session == session:
            move = _pct(closed[-1].close, closed[-2].close)
            if move is not None:
                out[key] = move
    return out


def strong_runners(moves: Mapping[str, float], top_pct: float = STRONG_RUNNER_TOP_PCT) -> set[str]:
    """The names whose absolute day move is in the top ``top_pct`` % of ``moves``: the first floor(n x top_pct / 100)
    by size of move (fewer than 100 / top_pct names: none, a top share of a handful is no share), never a name that did
    not move. Ties by key, so the same bars give the same set."""
    moved = sorted((k for k, v in moves.items() if v), key=lambda k: (-abs(moves[k]), k))
    return set(moved[:math.floor(len(moves) * top_pct / 100.0)])


def mark_runner(pick: dict, move: float, filtered_by: str | None) -> None:
    """The flag and reason of a strong runner: kept on the list, and by which filter it would have gone."""
    pick["strong_runner"] = {"move_pct": round(move, 2), "top_pct": STRONG_RUNNER_TOP_PCT, "filtered_by": filtered_by,
                             "basis": "the day's move against the other ranked names; a flag, never a gate or an alert"}
    way = "up" if move > 0 else "down"
    words = f"strong runner: {way} {abs(move):.1f}% today, in the top {STRONG_RUNNER_TOP_PCT:g}% of the day's moves"
    pick["reasons"].append(words + (f"; kept on the list although {filtered_by}" if filtered_by else ""))


TURN_ROW = "SWING_TURN_STOCKS_DAY"   # T-3344: the research library row of the stock day Dow turn (buy)


def dow_turns(view: dict, session: date) -> tuple[dict | None, str | None]:
    """T-3344: (the research library's Dow turn (buy) of ``session`` {symbols, nightly}, or None with the reason). The
    turn is the library's own forward signal of row SWING_TURN_STOCKS_DAY (its "fired" list: one rule engine, never a
    copy here); the night after the close names it, so the evening list says "not read yet" and the morning rebuild on
    the settled closes carries it."""
    from ideas.ideas.my_strategies import nightly_of
    if view.get("state") != "OK" or view.get("session") != session.isoformat():
        return None, (f"Dow turn (buy) not read yet: the research library last ran for {view.get('session') or 'no session'}, "
                      f"not {session.isoformat()}")
    symbols = {str(f.get("symbol") or "").upper() for f in view.get("fired") or []
               if f.get("rule") == TURN_ROW and f.get("signal_day") == session.isoformat()}
    return {"symbols": symbols, "nightly": nightly_of(TURN_ROW, view)}, None


def mark_dow_turn(pick: dict, turns: dict) -> None:
    """T-3344 (owner 8 Nov 2026: small edges as labelled tilts): a STOCK the library names in today's Dow turn (buy)
    signals (``dow_turns``) gets ``dow_turn`` {label, grade, line, tilt} and a reason with the research library's grade
    and sample (T-3588: the library's grade is the only one; "not graded yet" until it scores the row). ``tilt`` 1 only
    while that grade is Small edge or Proven: an equal-score tie-break, never a gate, never a score, never hides a pick."""
    from ideas.ideas import my_strategies as my
    if pick.get("segment") != "STOCK" or str(pick.get("symbol") or "").upper() not in turns["symbols"]:
        return
    nightly = turns["nightly"] or {}
    graded = my.library_grade(nightly, None)
    line = graded["label"] or f"not graded yet ({nightly.get('reason') or 'the research library has not scored it'})"
    tilt = 1 if graded["word"] and my.edge_rank(graded["word"]) <= 1 else 0
    pick["dow_turn"] = {"label": "Dow turn (buy)", "grade": graded["word"] or my.NOT_GRADED, "line": line, "tilt": tilt,
                        "basis": "a labelled tilt: an equal-score tie-break while the library grades it an edge; never a gate"}
    pick["reasons"].append(f"Dow turn (buy) today: higher low and a close above the last swing high; {line}")


def rank(bars_by_key: Mapping[str, list], session: date, *, events_by_name: Mapping[str, list[dict]], params: dict,
         cfg: Settings, nifty_key: str = "NIFTY_50", prefer: str | None = SIDE_PREFER,
         market_mode: str | None = MARKET_MODE, turns: dict | None = None) -> dict:
    """{picks, universe, skipped, nifty_change_pct, market}: every name whose last stored bar is ``session`` is ranked;
    ties by symbol so the same bars give the same list. T-3215: the market's side is weighed (market_order) before the
    top ``top_n`` are kept, and a kept pick against it says so. T-3344: with ``turns`` (dow_turns) a stock whose day
    candle made a Dow turn (buy) says so with the library's grade and sample (mark_dow_turn), and on an equal score it
    goes first only while that grade is an edge. T-3780: a strong runner (strong_runners) is never filtered off: one
    the list kept is flagged; one a filter would remove follows the kept picks, flagged with that filter."""
    def closed(bars):
        return [b for b in bars if b.session <= session]

    nifty = closed(bars_by_key.get(nifty_key) or [])
    nifty_change = (_pct(nifty[-1].close, nifty[-2].close)
                    if len(nifty) >= 2 and nifty[-1].session == session else None)
    picks, skipped = [], 0
    moves = day_moves(bars_by_key, session)
    runners = strong_runners(moves)
    try:
        after = shared.session.next_session(session)
    except Exception:  # noqa: BLE001 - an unreadable calendar: this week's candle is not called closed (fail closed)
        after = None
    for key in sorted(bars_by_key):
        bars = closed(bars_by_key[key])
        if not bars or bars[-1].session != session:
            skipped += 1
            continue
        pick = score_close(key, bars, nifty_change=nifty_change, params=params, cfg=cfg,
                           events=events_by_name.get(display_name(key).upper()) or [], next_session=after, prefer=prefer,
                           keep=key in runners)
        if pick is not None:
            if turns is not None:
                mark_dow_turn(pick, turns)
            picks.append(pick)
    picks.sort(key=lambda p: (-p["score"], -int((p.get("dow_turn") or {}).get("tilt") or 0), p["symbol"]))
    market = market_way(nifty_change) if market_mode else None
    ordered = market_order(picks, market, market_mode)
    kept = ordered[:cfg.top_n]
    in_order = {p["daily_key"] for p in ordered}
    for p in kept:
        if p["daily_key"] in runners:
            if p["score"] <= 0:
                mark_runner(p, moves[p["daily_key"]], RUNNER_FILTERS["unscored"])
            else:
                mark_runner(p, moves[p["daily_key"]], None)
    held = {p["daily_key"] for p in kept}
    extra = sorted((p for p in picks if p["daily_key"] in runners and p["daily_key"] not in held),
                   key=lambda p: (-abs(moves[p["daily_key"]]), p["symbol"]))
    for p in extra:
        why = ("unscored" if p["score"] <= 0 else "market" if p["daily_key"] not in in_order else "cap")
        mark_runner(p, moves[p["daily_key"]], RUNNER_FILTERS[why].format(top_n=cfg.top_n))
    kept = kept + extra
    mark_stretched(kept, cfg.stretched_flag_from_ema20_pct)
    side = MARKET_WORDS.get(market) if market is not None else None
    for i, p in enumerate(kept, 1):
        p["rank"] = i
        p["against_market"] = against_market(p, market)
        if p["against_market"]:
            p["reasons"].append(f"against the market: NIFTY moved {side} today, so it is listed after the picks with it")
    # T-4086 (5): a candidate scored a listing reason; an unscored strong runner is on the list by its flag only
    return {"picks": kept, "candidates": sum(1 for p in picks if p["score"] > 0), "universe": len(bars_by_key),
            "skipped": skipped,
            "nifty_change_pct": None if nifty_change is None else round(nifty_change, 2),
            "market": {"mode": market_mode, "way": market, "words": side or "not weighed"}}


# ── evidence (pure) ────────────────────────────────────────────────────────────────────────────────────────────────
def evidence(key: tuple, families: list[dict] | None, records: dict | None, rule: dict | None) -> dict:
    """The type's backtest result, paper record and lifecycle stage (type_lifecycle.stage, never a second ladder)."""
    from shared.contracts.money import rupees
    from ideas.ideas.type_lifecycle import stage, type_of_backtest_row
    st = stage(key, families, records, rule)
    rows = [f for f in families or [] if type_of_backtest_row(f) == tuple(key) and int(f.get("trades") or 0) > 0]
    backtest = None
    if rows:
        n = sum(int(f["trades"]) for f in rows)
        exp = [(int(f["trades"]), f.get("expectancy_rs")) for f in rows if f.get("expectancy_rs") is not None]
        mean = round(sum(k * v for k, v in exp) / sum(k for k, _ in exp), 2) if exp else None
        cert = "CERTIFIED" if any(f.get("certification") == "CERTIFIED" for f in rows) else "NOT_CERTIFIED"
        backtest = {"trades": n, "expectancy_rs": mean, "certification": cert,
                    "text": f"Backtest: {n:,} modelled trades"
                            + (f", {rupees(mean)} per trade after costs" if mean is not None else "")
                            + (", certified" if cert == "CERTIFIED" else ", not certified")}
    rec = (records or {}).get(tuple(key)) if records is not None else None
    paper = None if records is None else {
        "n": int((rec or {}).get("n") or 0), "mean_net_rupees": (rec or {}).get("mean_net_rupees"),
        "text": (f"Paper: {int(rec['n'])} idea{'' if int(rec['n']) == 1 else 's'}"
                 + (f", {rupees(float(rec['mean_net_rupees']))} avg" if rec.get("mean_net_rupees") is not None else ""))
                if rec and int(rec.get("n") or 0) else "Paper: no idea yet"}
    return {"label": st["label"], "stage": st["state"], "stage_text": st["text"],
            "backtest": backtest if families is not None else None,
            "backtest_text": (backtest or {}).get("text") or ("Backtest: could not be read" if families is None
                                                              else "Backtest: no modelled trade"),
            "paper": paper, "paper_text": (paper or {}).get("text") or "Paper: could not be read"}


def attach_evidence(picks: list[dict], families: list[dict] | None, records: dict | None, rule: dict | None) -> None:
    from ideas.paper_scores import type_key
    for p in picks:
        for t in p["types"]:
            t["evidence"] = evidence(type_key(t["family"], t["side"], t["kind"]), families, records, rule)


# ── store ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def write(ledger, body: dict) -> None:
    with ledger.connect() as conn:
        conn.executescript(TABLE)
        conn.execute("INSERT OR REPLACE INTO tomorrow_watchlist (target_session, built_from, built_at, body_json, "
                     "fired_json, tracked_at) VALUES (?,?,?,?,NULL,NULL)",
                     (body["target_session"], body["built_from"], body["built_at"],
                      json.dumps(body, sort_keys=True, default=str)))


def save_fired(ledger, target: str, fired: dict, at: str) -> None:
    with ledger.connect() as conn:
        conn.executescript(TABLE)
        conn.execute("UPDATE tomorrow_watchlist SET fired_json=?, tracked_at=? WHERE target_session=?",
                     (json.dumps(fired, sort_keys=True, default=str), at, target))


# ── build (reads the stores) ─────────────────────────────────────────────────────────────────────────────────────────
def _stored_keys(store, session: date) -> list[str]:
    with store.connect() as conn:
        return [r[0] for r in conn.execute("SELECT DISTINCT symbol FROM idea_daily_bars WHERE session=?",
                                           (session.isoformat(),))]


def fno_names() -> set[str] | None:
    """The F&O underlyings of the Kite instrument list (the event check's universe read, one reader of that file);
    None when unreadable."""
    try:
        from ideas.ideas.event_check import shared_inputs
        return shared_inputs()["universe"]
    except Exception:  # noqa: BLE001 - unreadable: every stored name is ranked, stated in the notes
        _log.warning("tomorrow_watchlist_fno_list_unreadable", exc_info=True)
        return None


def universe(keys: Iterable[str], fno: set[str] | None) -> list[str]:
    """F&O stocks and indices among the stored names (India VIX is not tradable: never a pick)."""
    from ideas.ideas.vix_context import DAILY_KEY as VIX_KEY
    out = []
    for key in keys:
        if key == VIX_KEY:
            continue
        if key in KEY_TO_ROOT or fno is None or key.upper() in fno:
            out.append(key)
    return sorted(out)


def next_events(target: date, now: datetime) -> tuple[dict[str, list[dict]], str | None]:
    """{NAME: [rows]} of the market_events downloads dated on ``target`` (as known at ``now``)."""
    from ideas.ideas.event_check import read_day_store
    rows, why = read_day_store(target, now)
    out: dict[str, list[dict]] = {}
    for r in rows or []:
        if str(r.get("date") or "")[:10] == target.isoformat() and r.get("symbol"):
            out.setdefault(str(r["symbol"]).upper(), []).append(r)
    return out, why


def type_evidence_inputs(trading_db) -> tuple[list[dict] | None, dict | None, dict | None]:
    """(backtest family rows, paper type records, proof rule): each None when unreadable (stated on every pick)."""
    from ideas.ideas import card_readiness, type_lifecycle
    try:
        from ideas import backtest_summary
        families = type_lifecycle.families_of(backtest_summary.page_summary())
    except Exception:  # noqa: BLE001 - unreadable backtest: stated on every pick
        _log.warning("tomorrow_watchlist_backtest_unreadable", exc_info=True)
        families = None
    return families, card_readiness.type_records(trading_db), type_lifecycle.rule()


def build(store, session: date, *, now: datetime, cfg: Settings, params: dict, fno: set[str] | None,
          events: tuple[dict, str | None], evidence_inputs: tuple) -> dict:
    """The list for the session after ``session`` from the stored closes of ``session``."""
    target = shared.session.next_session(session)
    keys = universe(_stored_keys(store, session), fno)
    bars = {k: store.daily_bars(k) for k in keys}
    from ideas.ideas.my_strategies import library_view
    turns, turns_unread = dow_turns(library_view(), session)
    ranked = rank(bars, session, events_by_name=events[0], params=params, cfg=cfg, turns=turns)
    attach_evidence(ranked["picks"], *evidence_inputs)
    notes = [ADVISORY, "Scores and cut-offs are UNCALIBRATED (config/tomorrow_watchlist.yaml); each list is scored "
                       "against the next session (which picks became ideas and how they ended)."]
    if fno is None:
        notes.append("The Kite F&O list could not be read: every stored stock was ranked.")
    if events[1]:
        notes.append(f"Events not checked: {events[1]}.")
    if turns_unread:
        notes.append(f"{turns_unread}.")
    return {"schema": SCHEMA, "label": LABEL, "target_session": target.isoformat(), "built_from": session.isoformat(),
            "built_at": now.isoformat(timespec="seconds"), **ranked,
            "settings": {"top_n": cfg.top_n, "near_atr": cfg.near_atr, "narrow_range_sessions": cfg.narrow_range_sessions,
                         "high52_within_pct": cfg.high52_within_pct, "status": "UNCALIBRATED",
                         "stretched_flag_from_ema20_pct": cfg.stretched_flag_from_ema20_pct},
            "notes": notes}


def closes_stored(store, session: date) -> bool:
    """The session's day bars are in the store: the ideas service's daily scan writes NIFTY 50 after every stock."""
    last = store.last_daily_session("NIFTY_50")
    return last is not None and last >= session


def ensure(store, ledger, session: date, *, force: bool = False, **inputs) -> tuple[str, dict | None]:
    """("BUILT", body) or ("KEPT", existing) or ("NO_CLOSES", None). Idempotent: a list that exists is kept."""
    target = shared.session.next_session(session).isoformat()
    have = read(ledger, target)
    if have is not None and not force:
        return "KEPT", have["body"]
    if not closes_stored(store, session):
        return "NO_CLOSES", None
    body = build(store, session, **inputs)
    write(ledger, body)
    return "BUILT", body


def morning_rebuild(store, ledger, now: datetime, build_inputs) -> str:
    """T-3190: "OUTSIDE" (not in shared.session.day_close_reread_due), "WAITING" (ideas' settled scan is not saved yet), "KEPT"
    (already rebuilt from the settled closes) or "BUILT". The saved scan is the record ideas' re-read finished, as
    ideas.service.closes_reread_due reads it; the coming session has not begun, so no fired record is lost."""
    session = shared.session.day_close_reread_due(now)
    if session is None:
        return "OUTSIDE"
    scan = store.latest_scan()
    if not scan or scan.get("as_of") != session.isoformat() or shared.session.day_close_provisional(
            session, datetime.fromisoformat(str(scan.get("created_at")))):
        return "WAITING"
    have = read(ledger, shared.session.next_session(session).isoformat())
    if have is not None and have["body"].get("closes_settled"):
        return "KEPT"
    if not closes_stored(store, session):
        return "WAITING"
    body = build(store, session, **build_inputs(session))
    body["closes_settled"] = True
    body["notes"].append("Rebuilt this morning from the corrected closes.")
    write(ledger, body)
    return "BUILT"


# ── next session: which picks fired ──────────────────────────────────────────────────────────────────────────────────
def score(ideas: Iterable[Mapping], by_id: Mapping) -> dict:
    """One group of ideas on paper: how many, how many made / lost money and their net per lot after costs (the
    outcome records, by idea id). The one counter for a list's picks and, T-3216, for every other idea of its session."""
    won = lost = 0
    net = 0.0
    n = 0
    for i in ideas:
        n += 1
        rec = by_id.get(i.get("idea_id")) or {}
        r = rec.get("net_rupees_1_lot")
        if r is not None:
            net += float(r)
        if rec.get("state") in WON_STATES or (r is not None and r > 0 and rec.get("state") not in LOST_STATES):
            won += 1
        elif rec.get("state") in LOST_STATES or (r is not None and r < 0):
            lost += 1
    return {"n": n, "won": won, "lost": lost, "net_rupees_1_lot": round(net, 2)}


def fired(body: dict, ideas: list[dict], records: list[dict]) -> dict:
    """Which picks of the list became ideas on its session and how those ideas ended (the outcome records, by idea
    id). An idea of a type the pick named is ``matched``; any idea on the name counts as fired. T-3216 ``groups``: the
    ideas on listed names against every other idea of the session, counted the same way (``score``)."""
    from shared.contracts.money import rupees
    by_id = {r.get("idea_id"): r for r in records}
    rows, listed = [], {}
    for p in body.get("picks") or []:
        names = pick_names(p)
        types = {(t["family"], t["side"], t["kind"]) for t in p.get("types") or []}
        hits = []
        for i in ideas:
            if str(i.get("symbol") or "").upper() not in names and str(i.get("underlying") or "").upper() not in names:
                continue
            listed[i.get("idea_id")] = i
            rec = by_id.get(i.get("idea_id")) or {}
            key = (str(i.get("family") or ""), str(i.get("side") or "BUY").upper(), str(rec.get("kind") or i.get("kind") or "").upper())
            hits.append({"idea_id": i.get("idea_id"), "family": key[0], "side": key[1], "kind": key[2],
                         "matched": key in types, "state": rec.get("state"), "net_rupees_1_lot": rec.get("net_rupees_1_lot")})
        rows.append({"symbol": p.get("symbol"), "fired": bool(hits), "ideas": hits})
    on_list = score(listed.values(), by_id)
    rest = score((i for i in ideas if i.get("idea_id") not in listed), by_id)
    won, lost, net = on_list["won"], on_list["lost"], on_list["net_rupees_1_lot"]
    n, k = len(rows), sum(1 for r in rows if r["fired"])
    text = f"{k} of {n} pick{'' if n == 1 else 's'} became ideas"
    if k:
        text += f"; {won} ended in profit, {lost} in a loss" + (f" ({rupees(net)} per lot, paper)" if net else "")
    return {"picks": rows, "count": n, "fired": k, "matched": sum(1 for r in rows if any(h["matched"] for h in r["ideas"])),
            "won": won, "lost": lost, "net_rupees_1_lot": net, "text": text,
            "groups": {"listed": on_list, "rest": rest}}


def track(store, ledger, session: date, now: datetime) -> dict | None:
    """Record the fired picks of the list for ``session``; None when no list was made for it."""
    from ideas import outcome_records
    have = read(ledger, session.isoformat())
    if have is None:
        return None
    ideas = store.ideas(session=session.isoformat(), limit=2000, events="none")
    result = fired(have["body"], ideas, outcome_records.read_records(ledger, [session.isoformat()]))
    save_fired(ledger, session.isoformat(), result, now.isoformat(timespec="seconds"))
    return result


# ── CLI ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _inputs(trading_db, now: datetime) -> dict:
    from shared.contracts.ideas_params import load_params
    return {"now": now, "cfg": load_settings(), "params": load_params(), "fno": fno_names(),
            "evidence_inputs": type_evidence_inputs(trading_db)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-2771 Tomorrow's watchlist (RESEARCH, advisory; never an order).")
    parser.add_argument("action", choices=("night", "build", "show", "morning", "provisional"))
    parser.add_argument("--session", default=None, help="IST session date YYYY-MM-DD whose closes are ranked "
                                                        "(night: the session that just closed; build: default newest stored)")
    parser.add_argument("--force", action="store_true", help="build: rebuild a list that exists")
    parser.add_argument("--db", default=None, help="trading database (default: ORCHESTRATOR_DB_PATH)")
    args = parser.parse_args(argv)
    from ideas.config import trading_db_path
    from ideas.ideas.store import IdeaStore
    from ideas.paper_ledger import PaperLedger, ledger_path, report_job
    db = Path(args.db) if args.db else trading_db_path()
    if not db.is_file():
        print(f"CONFIG: idea database not found: {db}", file=sys.stderr, flush=True)
        return 2
    store, ledger, now = IdeaStore(db, "LIVE"), PaperLedger(ledger_path(db)), clk.now()   # store: read use only
    if args.action == "show":
        print(json.dumps(view_of(read_rows(db, store.daily_bars_since), None, now), indent=2, default=str))
        return 0
    if args.action == "morning":
        try:      # the inputs are read only when a rebuild is due: the loop asks every few minutes until the scan is saved
            state = morning_rebuild(store, ledger, now, lambda s: {
                **_inputs(db, now), "events": next_events(shared.session.next_session(s), now)})
        except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
            print(f"CONFIG: config/tomorrow_watchlist.yaml or ideas.yaml unreadable ({type(exc).__name__}: {exc})",
                  file=sys.stderr, flush=True)
            return 2
        print(f"tomorrow's watchlist, morning rebuild: {state}", flush=True)
        return MORNING_WAIT if state == "WAITING" else 0
    if args.action == "provisional":   # owner 11 Nov 2026: the in-session list (ideas/tomorrow_watchlist_provisional.py)
        from ideas import tomorrow_watchlist_provisional as provisional
        try:
            inputs = _inputs(db, now)
            day = clk.now().astimezone(IST).date()
            inputs["events"] = next_events(shared.session.next_session(day), now)
        except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
            print(f"CONFIG: config/tomorrow_watchlist.yaml or ideas.yaml unreadable ({type(exc).__name__}: {exc})",
                  file=sys.stderr, flush=True)
            return 2
        inputs.pop("now")
        # T-4041: its log lines through the one logging path (plain words on the jobs console, the central copy)
        from shared.observability.client import configure
        telemetry = configure("BATCH_SCHEDULER")
        try:
            return provisional.main(store, ledger, now, inputs)
        finally:
            telemetry.close()
    session = date.fromisoformat(args.session) if args.session else store.last_daily_session("NIFTY_50")
    if session is None:
        print("CONFIG: no stored NIFTY 50 close (the ideas service's daily scan has not run here)", file=sys.stderr)
        return 2
    try:
        inputs = _inputs(db, now)
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        print(f"CONFIG: config/tomorrow_watchlist.yaml or ideas.yaml unreadable ({type(exc).__name__}: {exc})",
              file=sys.stderr, flush=True)
        return 2
    tracked = track(store, ledger, session, now) if args.action == "night" else None
    state, body = ensure(store, ledger, session, force=args.force, events=next_events(
        shared.session.next_session(session), now), **inputs)
    if state == "NO_CLOSES":
        print(f"the {session} day bars are not stored yet (the ideas service's daily scan writes them after the "
              f"close); try again later", file=sys.stderr, flush=True)
        return 1
    detail = (f"tomorrow's watchlist {body['target_session']} from {session} closes: "
              f"{len(body.get('picks') or [])} picks ({'built' if state == 'BUILT' else 'kept, already built'})"
              + (f"; {session} list: {tracked['text']}" if tracked else ""))
    if args.action == "night":
        report_job(1, 1, 1, detail=detail)
    print(detail)
    return 0


if __name__ == "__main__":
    sys.exit(main())
