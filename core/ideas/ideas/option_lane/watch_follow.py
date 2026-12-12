"""Owner 11 Dec 2026 ("updates must be provided so the user is always informed"): what happens to a stock watch notice's
cash price plan (paper.watch_plan) after it was sent. Every close, each of the session's STOCK_WATCH notices is walked on
the stock's own closed 1-minute bars: target 1 (the stop then moves to the entry), target 2, target 3, the stop, or the
time exit at the F&O close (the session owner's). One inbox row per event, with a fixed event id and a payload fixed by the bar, so the walk may run
every close and the second run adds nothing. A stop and a target in one minute: the stop counts first. Quiet rows (no sound):
the plan is information, never a buy call. Never reads a quote, never places an order."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

import shared.session
from ideas.clock import IST
from ideas.ideas import paper_only
from ideas.ideas.lifecycle import stable_id
from ideas.inbox import ALERT_ONLY

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
ONE_MINUTE = timedelta(minutes=1)


def walk(plan: dict, bars: list, entry_at: datetime, at: datetime, close: datetime) -> list[tuple[str, float, datetime, str]]:
    """The events of ``plan`` on the closed 1-minute ``bars`` from ``entry_at`` up to ``at``: (type, price, bar time, words),
    in order, ending with the first of the stop, target 3 and the time exit at ``close``. Pure."""
    sign = 1 if plan["side"] == "BUY" else -1
    entry, stop, targets = plan["entry"], plan["stop"], plan["targets"]
    out, hit = [], 0
    for bar in bars:
        if bar.ts < entry_at or bar.ts + ONE_MINUTE > at:
            continue
        end = bar.ts + ONE_MINUTE
        if (bar.low <= stop) if sign > 0 else (bar.high >= stop):
            at_cost = hit > 0
            out.append(("STOP_HIT", stop, end, "back at its entry after target 1: no loss, no gain" if at_cost
                        else f"hit its stop at {stop:,.2f}"))
            return out
        while hit < len(targets) and ((bar.high >= targets[hit]) if sign > 0 else (bar.low <= targets[hit])):
            hit += 1
            out.append((f"TARGET_{hit}_HIT", targets[hit - 1], end, f"reached target {hit} at {targets[hit - 1]:,.2f}"))
            if hit == 1:
                stop = entry
                out.append(("STOP_TRAILED", entry, end, f"stop moved to the entry {entry:,.2f}"))
        if hit == len(targets):
            return out
        if end >= close:
            out.append(("TIME_EXIT", bar.close, end, f"session over at {bar.close:,.2f}: the plan ends"))
            return out
    return out


async def run(deps, day, at: datetime) -> None:
    """Walk today's stock watch notices and write the events not yet written. A notice whose bars cannot be read waits
    for the next close; nothing here ever stops the lane."""
    store = getattr(deps.recorder, "store", None)
    if store is None:
        return
    for item in store.inbox.items(category="STOCK_IDEA", limit=200):
        pay = item.get("payload") or {}
        plan = (pay.get("detail") or {}).get("plan")
        if pay.get("event_type") != paper_only.WATCH_EVENT or not plan or not item.get("event_at"):
            continue
        entry_at = datetime.fromisoformat(item["event_at"])
        close_t = shared.session.load().close_time(day, "FO")
        close = shared.session.load().at(day, close_t) if close_t is not None else None
        token = deps.tokens.get(item["symbol"])
        if entry_at.astimezone(IST).date() != day or token is None or close is None:
            continue
        try:
            bars = await deps.bars(token, "1m", entry_at)
        except Exception as exc:   # one series that cannot be read: its notice waits for a later close
            _log.warning("stock_watch_bars_unreadable symbol=%s error=%s", item["symbol"], type(exc).__name__)
            continue
        for kind, price, when, words in walk(plan, bars, entry_at, at, close):
            title = f"{paper_only.WATCH_LABEL} · {item['symbol']} {words}"
            try:
                with store.connect() as conn:
                    store.inbox.accept_in(
                        conn, event_id=stable_id(pay["idea_id"], "watch_follow", kind), source="IDEAS",
                        category="STOCK_IDEA", title=title, message=f"{title}\nDecision support only: MarketMind places no order.",
                        payload={"idea_id": pay["idea_id"], "event_type": kind, "mode": "ALERT", "kind": "EQUITY",
                                 "symbol": item["symbol"], "side": plan["side"], "price": price,
                                 "detail": {"plan": plan, "bar_time": when.isoformat(), "label": paper_only.WATCH_LABEL}},
                        symbol=item["symbol"], event_at=when.isoformat(), status=ALERT_ONLY)
            except ValueError as exc:   # the same event with a different body (restated bars): the first stands
                _log.warning("stock_watch_event_conflict symbol=%s event=%s error=%s", item["symbol"], kind, exc)
