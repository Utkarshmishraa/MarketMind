"""T-4239 / T-3734 (owner 19 Nov 2026: "notify the owner off-screen like Liquide does with its ideas: clean, evidence-first
messages, remove unwanted text"; "i dont want any bot": the delivery is the owner's own browser, never a sender outside the app).

The FACTS an idea alert's message is worded from, stamped on the alert's card (desk_action._alert_card) so the Chrome
notification, the Alert box row and the spoken line all read the same block (web: lib/alert-notice.js is the one place that
words them). Nothing is invented: every figure is read from the Desk row the card is made of (its levels, the stop in force,
the signal's own time, the judged quote, the idea's rule) or from the measured record of alerts of its kind
(ideas/alert_record.py, the same record the Ideas card shows). A fact the row does not hold is left out. The arithmetic
(entry range, move since the signal, the record's 95 % range) is here, never in the browser.

Decision support only: it reads a row, writes nothing, decides nothing and touches no order.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

from ideas import edge_record
from ideas.alert_record import current_cells, kind_key, item_kind
from ideas.alerts.alert_confidence import MIN_ALERTS


def _num(value: Any) -> float | None:
    """A positive finite number, else None (an unset level is stored as 0)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value <= 0:
        return None
    return float(value)


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def entry_top(entry: float | None, chase_pct: Any, tick: Any) -> float | None:
    """The last price still inside the chase limit: the entry plus the one chase limit (risk.yaml entry.max_premium_chase_percent,
    judged by the row's premium_chase check), rounded down to a tick; None without both or when it is not above the entry."""
    limit = _num(chase_pct)
    if entry is None or limit is None:
        return None
    top = entry * (1 + limit / 100)
    step = _num(tick)
    top = int(top / step + 1e-9) * step if step else top
    return round(top, 2) if round(top, 2) > entry else None


def moved_since(entry: float | None, now_price: float | None) -> float | None:
    """How far the contract's price is from the signal's entry price, in % (signed, one decimal); None without both."""
    return round((now_price - entry) / entry * 100, 1) if entry is not None and now_price is not None else None


def record_of(row: dict, lookup: Callable[[str | None], dict | None] | None = None) -> dict:
    """What alerts of this idea's kind did, as the Ideas card's record states it: {state: none | few | rate, n, wins, pct, low,
    high, line, modelled, small, min}. The sent line wins over paper; under the reporting minimum the count only, never a
    rate (a 95 % Wilson range otherwise, the sample flagged small under alert_confidence.MIN_ALERTS)."""
    got = (lookup or current_cells)(item_kind(row))
    line = next((w for w in ("sent", "paper") if (got or {}).get(w)), None)
    if line is None:
        return {"state": "none"}
    cell, floor = got[line], int(got.get("min_n") or 0)
    n, wins = int(cell["n"]), int(cell["t1"])
    base = {"n": n, "wins": wins, "line": line, "min": floor}
    if cell.get("modelled"):
        base["modelled"] = int(cell["modelled"])
    if n < floor:
        return {**base, "state": "few"}
    from ideas.ideas.picks_scoring import wilson
    band = wilson(wins, n)
    out = {**base, "state": "rate", "pct": round(wins / n * 100), "small": n < MIN_ALERTS}
    if band:
        out.update(low=round(band[0] * 100), high=round(band[1] * 100))
    return out


def facts_of(row: dict, now: datetime | None = None, in_session: Callable[[datetime], bool] | None = None,
             lookup: Callable[[str | None], dict | None] | None = None,
             edge: Callable[[], dict | None] | None = None) -> dict:
    """The message facts of one idea's Desk row (keys left out when unknown): ``dir`` +1 / -1, ``rule`` and ``signal`` (the
    owner's own setup line) in words, ``entry`` / ``top`` / ``stop`` / ``stop_note`` / ``targets`` (the stop IN FORCE with
    where it was trailed from), ``at`` the signal's own time, ``since`` the move since it in %, ``record``, ``edge`` (the backtest edge grade and trade count of the setup, ideas/edge_record.py, left out
    without a table row: the full sentence is on the Ideas card) and ``live``: inside
    the session window of the one session owner (shared.session via ideas.market_context), the only time a takeable idea notifies."""
    from ideas.ideas import desk_action
    from ideas.ideas.desk_action import _check, _direction_of, _pay, levels_of, stop_shown
    from ideas.ideas.priority_list import family_of
    pay = _pay(row)
    contract = _dict(pay.get("contract"))
    detail = _dict(pay.get("detail"))
    levels = levels_of(row)
    stop, _, note = stop_shown(row)
    mine = _dict(detail.get("my_strategy") or row.get("my_strategy"))
    family = family_of(row)
    quote = _dict(row.get("liquidity"))
    top = entry_top(levels["entry"], _check(row, "premium_chase") and _check(row, "premium_chase").get("limit"), contract.get("tick_size"))
    targets = [t for t in (_num(x) for x in detail.get("targets") or []) if t is not None]
    since = moved_since(levels["entry"], _num(quote.get("ltp") if quote.get("ltp") is not None else _dict(row.get("equity_quote")).get("ltp")))
    out = {
        "dir": _direction_of(pay, contract),
        "rule": str(mine["name"]) if mine.get("name") else str(family).replace("_", " ").lower().capitalize() if family else None,
        "signal": str(mine["line"]) if mine.get("line") else None,
        "entry": levels["entry"], "top": top, "stop": _num(stop), "stop_note": note or None, "targets": targets or None,
        "at": row.get("event_at"), "since": since, "record": record_of(row, lookup), "edge": edge_record.for_alert(row, edge),
        "live": (in_session or _in_session)(now or desk_action.clk.now()),
    }
    return {k: v for k, v in out.items() if v is not None}


def _in_session(now: datetime) -> bool:
    from ideas import market_context
    return bool(market_context.in_session(now))


__all__ = ["facts_of", "record_of", "entry_top", "moved_since", "kind_key"]
