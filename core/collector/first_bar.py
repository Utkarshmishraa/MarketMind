"""T-3593: a stock's first 1-minute bar from Kite's SETTLED candle, never the tick-built one, once Kite has it final.

Measured 2-12 Nov 2026 (backtest/tools/bar_parity.py, T-3371): the collector's tick-built first bar of a stock differs from
Kite's candle of the same minute on 46.5 % of stock-days (opening-range low -11.3 bp mean: the opening auction's prints
reach Kite's candle, not the stream's snapshots); later bars ~1 %. Every live rule that reads the first bar's high / low
reads it from the engine's one 1-minute series: the scanner's opening range and day high / low (DayTracker: the ORB_UP /
ORB_DOWN tags the 44 EMA pullback's pre-filter reads), the S01_ORB research family (strategy_lab on the 5-minute bars), and
the decisions' opening-range checks (confirmation, the options lane) through GET /bars (bar_source ``engine``). So the
engine replaces that one bar in its series, as a gap refill does (service._merge_reconciled), and every reader follows.

* When: the first bar counts as final at Kite at ``shared.session.first_bar_final_at`` (its end + BAR_SETTLE_SECONDS, the one
  bar-finality bound); the read waits for it.
* How: ONE read of that minute per stock through market-data (its one Kite history gateway and limiter), caller tag
  ``FIRST_BAR_CALLER``: not in market-data's Kite limiter urgent or bulk caller list, so the NORMAL lane (behind the urgent gap
  refills, ahead of the bulk back-fills). A stock Kite has no candle for yet, or a failed read, is asked again after
  ``RETRY_S`` up to ``ATTEMPTS`` times; then it stays provisional, said.
* Until then the level is labelled ``PROVISIONAL`` ("provisional (live ticks)"): on the scanner row's opening range, on
  GET /bars, and on every stock signal sent before it (data_quality ``first_bar`` and a condition line).
* No-retract (T-3549): a signal already sent is never changed. A later correction that moves the first bar's high or low
  after a signal of that stock was sent is kept as a NOTE (``record.note``) beside the level, naming the old and the new
  value; the signal keeps the level it was sent with.

Pure: no I/O, no clock of its own (the engine passes ``now``).
"""
from __future__ import annotations

import dataclasses
from datetime import datetime, timedelta
from typing import Optional

from shared.contracts.engine_bars import FIRST_BAR_PROVISIONAL

from .types import Bar, Condition, Signal

PROVISIONAL = FIRST_BAR_PROVISIONAL   # the words of the /bars contract (shared.contracts.engine_bars)
SETTLED = "Kite settled first candle"
FIRST_BAR_CALLER = "signal-engine-first-bar"   # the Kite limiter's lanes: an unlisted tag is the normal lane
ATTEMPTS = 5          # UNCALIBRATED: reads per stock and day before the first bar stays provisional (said on the row)
RETRY_S = 60.0        # UNCALIBRATED: the wait before a stock without a Kite candle yet is asked again
STOCK = "STOCK"
NO_CANDLE = "LookupError"   # the reason of a read that answered without the first minute's candle
# the failed reads' reasons (exception type names in the records) in the owner's words; others keep their type name
REASON_WORDS = {NO_CANDLE: "no Kite candle yet", "HistoricalFetchError": "history read failed",
                "TimeoutError": "history read timed out"}


def read_window(opened: datetime) -> tuple[datetime, datetime]:
    """T-3860: the [from, to] of the first-bar read: from the open to 59 s after it, so exactly one minute candle.
    Primary source: Kite Connect v3, "Historical candle data", https://kite.trade/docs/connect/v3/historical/ (retrieved
    17 Nov 2026): ``from`` / ``to`` are "yyyy-mm-dd hh:mm:ss" start and end of the records, and its example
    from 09:15:00 to 09:20:00 answers the minute candles opening 09:15 ... 09:20; the page states no rule for a window
    with from == to. Measured live 16 and 17 Nov 2026: the read [09:15:00, 09:15:00] answered 0 candles on all 1,101
    reads (every stock, 5 tries each), so no first bar was ever settled. A ``to`` strictly inside the minute is also
    market-data's clear-edge window (market_data/history_days.edges_are_clear: 'every bar with from <= open <= to'
    whatever Kite's edge rule), served from its candle cache like every other minute read."""
    return opened, opened + timedelta(seconds=59)


def pass_summary(records: list) -> dict:
    """T-3860: one first-bar pass in counts (one log line, never one per stock): of the stocks not settled, how many had
    no Kite candle yet, how many reads failed, and how many have used all ATTEMPTS (provisional for the day)."""
    failed = [r for r in records if r and r.get("state") != "SETTLED"]
    why: dict[str, int] = {}
    for r in failed:
        words = REASON_WORDS.get(r.get("reason"), str(r.get("reason") or "unknown"))
        why[words] = why.get(words, 0) + 1
    return {"no_candle": sum(1 for r in failed if r.get("reason") == NO_CANDLE),
            "read_failed": sum(1 for r in failed if r.get("reason") != NO_CANDLE),
            "given_up": sum(1 for r in failed if r.get("state") == "GAVE_UP"),
            "reasons": ", ".join(f"{words} {n}" for words, n in sorted(why.items(), key=lambda kv: (-kv[1], kv[0])))}


def _ohlc(b: Optional[Bar]) -> Optional[dict]:
    return None if b is None else {"o": float(b.o), "h": float(b.h), "l": float(b.l), "c": float(b.c)}


def _fmt(x: float) -> str:
    return f"{x:,.2f}"


def settle(live: Optional[Bar], kite: Bar, at: datetime, sent: int = 0) -> dict:
    """The record of one stock's settled first bar: the tick-built bar it replaced (None: the stream had none), Kite's,
    which fields moved, and the note when ``sent`` signals of the stock went out before it and its high or low moved."""
    moved = [] if live is None else [k for k in ("o", "h", "l", "c") if float(getattr(live, k)) != float(getattr(kite, k))]
    note = None
    level_moves = [k for k in moved if k in ("h", "l")]
    if sent and level_moves:
        words = {"h": "high", "l": "low"}
        changes = "; ".join(f"{words[k]} {_fmt(getattr(live, k))} -> {_fmt(getattr(kite, k))}" for k in level_moves)
        note = (f"Kite's settled first candle moved the first bar's {changes} after {sent} alert"
                f"{'' if sent == 1 else 's'} of this stock went out; those alerts keep the levels they were sent with.")
    return {"basis": SETTLED, "state": "SETTLED", "at": at.isoformat(), "provisional": _ohlc(live),
            "settled": _ohlc(kite), "moved": moved, "note": note}


def pending(attempts: int = 0, reason: str | None = None, at: Optional[datetime] = None) -> dict:
    """The record while the first bar is still the tick-built one: after ``attempts`` failed reads (the last at ``at``)
    it is asked again from ``retry_at``; after ATTEMPTS it stays provisional for the day (GAVE_UP, said)."""
    gave_up = attempts >= ATTEMPTS
    return {"basis": PROVISIONAL, "state": "GAVE_UP" if gave_up else "PROVISIONAL", "attempts": attempts,
            "reason": reason, "note": None,
            "retry_at": None if gave_up or at is None else at + timedelta(seconds=RETRY_S)}


def wanted(record: Optional[dict], now: datetime) -> bool:
    """A stock's first bar is read now: never read today, or provisional with its retry time come."""
    if record is None:
        return True
    if record.get("state") != "PROVISIONAL":
        return False
    retry = record.get("retry_at")
    return retry is None or now >= retry


def basis(record: Optional[dict]) -> str:
    return (record or {}).get("basis") or PROVISIONAL


def view(record: Optional[dict]) -> dict:
    """The block a reader shows beside an opening-range or day high / low level (scanner row, GET /bars)."""
    r = record or pending()
    return {"basis": basis(r), "state": r.get("state", "PROVISIONAL"), "note": r.get("note")}


def read_view(record: Optional[dict]) -> dict:
    """GET /bars' block (T-3594): ``view`` plus, once settled, when (``at``) and the first bar's high / low the settled
    candle moved ({"high": [tick-built, settled]}): what the ideas service writes into a sent alert's updates."""
    out = view(record)
    r = record or {}
    if r.get("state") == "SETTLED" and r.get("at"):
        live, kite, moved = r.get("provisional") or {}, r.get("settled") or {}, r.get("moved") or []
        out.update(at=r["at"], moved={w: [live[k], kite[k]] for k, w in (("h", "high"), ("l", "low"))
                                      if k in moved and k in live and k in kite})
    return out


def label_signal(sig: Signal, record: Optional[dict]) -> Signal:
    """A stock signal as sent: ``data_quality.first_bar`` and one condition line say which first bar its levels rest on.
    The levels themselves are untouched."""
    b = basis(record)
    words = ("Opening range and day high / low from Kite's settled first candle" if b == SETTLED
             else "Opening range and day high / low from the provisional first bar (live ticks): Kite's settled candle not read yet")
    cond = Condition(id="first_bar_basis", label=words, ok=True, value=None, threshold=None)
    return dataclasses.replace(sig, conditions=(*sig.conditions, cond),
                               data_quality={**sig.data_quality, "first_bar": view(record)})
