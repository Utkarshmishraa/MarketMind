"""T-2687 (owner 2 Nov 2026): the Monitored read, GET /api/ideas/monitored. Every idea the owner approved with "Monitor
this idea" on the Desk (inbox status APPROVED, newest click first, last WINDOW_DAYS days) with what happened after it.

Read only; nothing here approves, sizes, alerts or orders. One owner per number, nothing computed twice:
* the outcome so far is the idea's own lifecycle row of the session outcomes read model (session_outcomes.build_row:
  idea events + idea_outcomes; which came first of target 1 / stop / time exit / expiry, with times);
* the paper result is the paper ledger's row (paper_ledger.paper_row: its fill and cost rules), entered at the quote
  the owner saw when clicking (the approval's decision snapshot, basis CLICK_QUOTE) when it was recorded; an idea
  still open in session is marked at the live best bid (basis LIVE_BID, "if closed now");
* the live premium comes from the Desk's own quote read (liquidity.prefetch_contract_quotes without waiting, valued by
  liquidity.exit_value) and only while prices can move (liquidity.quiet_since); off-market it is None with the reason.
Every row is labelled PAPER: it is an idea MarketMind followed, not the owner's trade (no position, take or P&L of the
owner is read or returned)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Query

from shared.contracts.event_kinds import STOP_HIT_KINDS
from ideas import clock as clk
from ideas.ideas.evidence import OTHER_EXIT_TYPES
from ideas.ideas.lifecycle import TRACKING_ENDED
from ideas.ideas.series import IST

_log = logging.getLogger(__name__)

SCHEMA = "monitored/1"
LABEL = "PAPER · not your trade"
NOTE = ("Ideas you chose to monitor on the Desk. Recorded only: nothing was ordered. The outcome is the idea's own "
        "lifecycle; the paper result is 1 lot under the paper ledger's fill and cost rules, entered at the price you saw "
        "when you clicked. It is not your trade.")
WINDOW_DAYS = 30
MAX_DAYS = 90
# the lifecycle events a monitored idea shows, in the order they happened
END_TYPES = frozenset({TRACKING_ENDED, "IDEA_EXPIRED", "IDEA_CANCELLED", "IDEA_WITHDRAWN"})
FIRST_WORDS = {"T1": "Target 1 first", "STOP": "Stop first", "TIME_EXIT": "Time exit first", "EXPIRY": "Expiry first",
               "ENDED": "Ended without target or stop", "OPEN": "Still open", "NOT_ENTERED": "Entry never triggered"}
ACT_NOW, WATCH, INFO = "act", "watch", "info"


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _at(value) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=IST)


def milestone(kind: str) -> bool:
    return (kind.startswith("TARGET_") and kind.endswith("_HIT")) or kind in STOP_HIT_KINDS \
        or kind in OTHER_EXIT_TYPES or kind in END_TYPES


def first_of(row: dict) -> str:
    """Which came first, from the session outcomes label (session_outcomes.classify) and the idea's closing event."""
    label = row.get("outcome")
    if label == "T1_BEFORE_STOP":
        return "T1"
    if label == "STOP_FIRST":
        return "STOP"
    if label == "EXPIRED":
        return {"TIME_EXIT": "TIME_EXIT", "EXPIRY_EXIT": "EXPIRY"}.get(row.get("exit_type"), "ENDED")
    return "NOT_ENTERED" if label == "NOT_ENTERED" else "OPEN"


def levels(item: dict, row: dict | None) -> dict:
    """Entry / T1 / T2 / stop as the card showed them when clicked (decision snapshot), else the idea's own."""
    shown = ((item.get("decision_snapshot") or {}).get("levels") or {}) or (item.get("payload") or {})
    targets = shown.get("targets") if isinstance(shown.get("targets"), list) else None
    if targets is None:
        targets = [shown.get("target_1") or shown.get("target"), shown.get("target_2")]
    targets = [_num(t) for t in targets if _num(t) is not None] or [_num(t) for t in (row or {}).get("targets") or []]
    entry = _num(shown.get("entry")) or _num(shown.get("price")) or _num((row or {}).get("entry"))
    stop = _num(shown.get("stop")) or _num(shown.get("stop_loss")) or _num((row or {}).get("stop"))
    return {"entry": entry, "t1": targets[0] if targets else None, "t2": targets[1] if len(targets) > 1 else None,
            "stop": stop}


def click_quote(item: dict) -> dict | None:
    """The live quote the approval judged with (decision snapshot schema 2), or None when none was recorded."""
    quote = (item.get("decision_snapshot") or {}).get("quote")
    if not isinstance(quote, dict) or not (_num(quote.get("ask")) or 0) > 0:
        return None
    return {"ask": _num(quote["ask"]), "bid": _num(quote.get("bid")), "ltp": _num(quote.get("ltp")),
            "quote_as_of": quote.get("as_of")}


def paper_since_click(row: dict, item: dict, session: str, costs_cfg: dict | None, mark: float | None) -> dict:
    """The paper ledger row of this idea (paper_ledger.paper_row, its fill and cost rules), entered at the click quote.
    ``mark``: the live best bid of an idea still open in session ("if closed now", basis LIVE_BID)."""
    from ideas import paper_ledger
    quote = click_quote(item)
    base = dict(row)
    if quote is not None:   # the click's quote takes the entry card's place as the paper entry
        base["journal"] = {**(row.get("journal") or {}), "at_alert": quote}
    marked = mark is not None and row.get("outcome") in ("OPEN", "T1_BEFORE_STOP") and not row.get("exit_type")
    if marked:
        base.update(exit_type="LIVE_MARK", outcome="MARK", exit_price=mark, stop_slippage=None)
    paper = paper_ledger.paper_row(base, session, costs_cfg, None)
    fill_basis = paper["entry_fill_basis"]
    if quote is not None and fill_basis == "ALERT_QUOTE":
        fill_basis = "CLICK_QUOTE"
    return {"status": "MARK" if marked else paper["status"], "entry_fill": paper["entry_fill"],
            "entry_fill_basis": fill_basis, "exit_fill": paper["exit_fill"],
            "exit_fill_basis": "LIVE_BID" if marked else paper["exit_fill_basis"],
            "gross_r": paper["gross_r"], "net_r": paper["net_r"], "gross_rupees_1_lot": paper["gross_rupees_1_lot"],
            "costs_rupees_1_lot": paper["costs_rupees_1_lot"], "net_rupees_1_lot": paper["net_rupees_1_lot"],
            "cost_basis": paper["cost_basis"], "lot_size": paper["lot_size"], "label": paper_ledger.LABEL}


def urgency(first: str, events: list[dict], today) -> str:
    """act: a target or the stop was hit (or the idea closed) today; watch: still open; info: everything else."""
    for event in events:
        when = _at(event.get("at"))
        if when is not None and when.astimezone(IST).date() == today and event["type"] not in END_TYPES:
            return ACT_NOW
    return WATCH if first in ("OPEN", "T1") and not any(e.get("closes") for e in events) else INFO


def approved(store, now: datetime, days: int) -> list[dict]:
    """The APPROVED inbox rows clicked in the last ``days`` days, newest click first (test rows left out)."""
    since = now - timedelta(days=days)
    rows = store.inbox.select(statuses=("APPROVED",), oldest_first=False, limit=2000)
    rows = [r for r in rows if not r.get("test") and (_at(r.get("decided_at")) or since) >= since]
    return sorted(rows, key=lambda r: str(_at(r.get("decided_at")) or ""), reverse=True)


def build(store, now: datetime | None = None, costs_cfg: dict | None = None, days: int = WINDOW_DAYS,
          marks: dict[str, float] | None = None) -> dict:
    """The Monitored body (sync, SQLite reads). ``marks``: {tradingsymbol: live best bid} for open ideas in session."""
    from ideas import session_outcomes
    from ideas.ideas import journal as idea_journal
    from ideas.ideas.lifecycle import instant_key
    now = now or clk.now()
    items = approved(store, now, days)
    idea_ids = [(i.get("payload") or {}).get("idea_id") for i in items]
    ideas = {i["idea_id"]: i for i in store.ideas(idea_ids=[x for x in idea_ids if x], limit=max(1, len(items)),
                                                 events="full", include_quarantined=True)} if any(idea_ids) else {}
    journals = idea_journal.load(store, list(ideas), [e.get("event_id") for i in ideas.values()
                                                       for e in i.get("events") or []]) if ideas else {}
    outcome_rows: dict[str, dict] = {}
    plan_exits: dict[str, tuple] = {}
    today = now.astimezone(IST).date()
    out = []
    for item in items:
        idea_id = (item.get("payload") or {}).get("idea_id")
        idea = ideas.get(idea_id)
        clicked = _at(item.get("decided_at"))
        contract = (idea or {}).get("contract") or (item.get("payload") or {}).get("contract") or {}
        entry = {"event_id": item["event_id"], "idea_id": idea_id, "symbol": item.get("symbol") or (idea or {}).get("symbol"),
                 "contract": contract.get("tradingsymbol"), "contract_label": contract.get("label"),
                 "lot_size": _num(contract.get("lot_size")), "title": item.get("title"),
                 "clicked_at": clicked.isoformat() if clicked else item.get("decided_at"), "label": LABEL}
        if idea is None:   # an approved row whose idea is not in this store (an equity hand-off, a trade event)
            out.append({**entry, "levels": levels(item, None), "outcome": None, "events": [], "paper": None,
                        "urgency": INFO, "reason": "no MarketMind idea lifecycle for this row"})
            continue
        session = str(idea.get("opened_session") or "")[:10] or today.isoformat()
        if session not in outcome_rows:
            outcome_rows[session] = {r["idea_id"]: r for r in store.outcomes(session)}
            try:
                plan_exits[session] = session_outcomes.plan_exit_time(datetime.fromisoformat(session).date())
            except ValueError:
                plan_exits[session] = (None, "no session date")
        plan_exit, plan_reason = plan_exits[session]
        row = session_outcomes.build_row(idea, outcome_rows[session].get(idea_id), store.mode, costs_cfg,
                                         journals.get(idea_id), plan_exit, now, None, plan_reason)
        first = first_of(row)
        entry_at = row.get("entry_at")
        events = [{"type": e["type"], "at": e["at"], "price": _num(e.get("price")),
                   "closes": e["at"] == row.get("exit_at") and e["type"] == row.get("exit_type"),
                   "after_click": bool(clicked and _at(e["at"]) and _at(e["at"]) >= clicked)}
                  for e in idea.get("events") or [] if not e.get("void_reason") and milestone(e["type"])
                  and (entry_at is None or instant_key(_at(e["at"])) >= instant_key(_at(entry_at)))]
        mark = (marks or {}).get(str(contract.get("tradingsymbol") or "").upper())
        out.append({**entry, "levels": levels(item, row), "status": row.get("status"),
                    "outcome": {"first": first, "words": FIRST_WORDS[first], "first_at": row.get("outcome_at"),
                                "entry_at": entry_at, "exit_type": row.get("exit_type"), "exit_at": row.get("exit_at"),
                                "exit_price": row.get("exit_price"), "exit_reason": row.get("exit_reason"),
                                "session": session},
                    "events": events,
                    "paper": paper_since_click(row, item, session, costs_cfg, mark),
                    "urgency": urgency(first, events, today)})
    return {"schema": SCHEMA, "as_of": now.isoformat(), "days": days, "label": LABEL, "note": NOTE, "items": out}


def open_contracts(body: dict) -> list[dict]:
    """The contracts of the ideas still open, each once (one quote read for all of them)."""
    wanted = {str(i["contract"]).upper(): {"tradingsymbol": str(i["contract"]).upper(), "lot_size": i.get("lot_size")}
              for i in body.get("items") or [] if i.get("contract") and i.get("outcome")
              and i["outcome"]["first"] in ("OPEN", "T1") and not i["outcome"].get("exit_type")}
    return list(wanted.values())


async def live_premiums(contracts: list[dict], now: datetime) -> tuple[dict[str, dict], str | None]:
    """({tradingsymbol: liquidity.exit_value}, None) in session; ({}, reason) when prices cannot move. The Desk's own
    quote read (prefetch_contract_quotes without waiting: the stream, the cache, one background batch)."""
    from ideas.ideas import liquidity
    if liquidity.quiet_since(now) is not None:
        return {}, "market closed: no live premium"
    if not contracts:
        return {}, None
    answers = await liquidity.prefetch_contract_quotes(contracts, wait=False)
    return {c["tradingsymbol"]: liquidity.exit_value({"tradingsymbol": c["tradingsymbol"], "side": "BUY"},
                                                     (answers or {}).get(c["tradingsymbol"]), now)
            for c in contracts}, None


async def read(store, now: datetime | None = None, costs_cfg: dict | None = None, days: int = WINDOW_DAYS) -> dict:
    """The Monitored body with the live premium (in session only) and the paper mark of each open idea."""
    now = now or clk.now()
    first = await asyncio.to_thread(build, store, now, costs_cfg, days)
    premiums, reason = await live_premiums(open_contracts(first), now)
    marks = {s: v["price"] for s, v in premiums.items() if v and v.get("basis") == "BEST_BID" and v.get("price")}
    body = await asyncio.to_thread(build, store, now, costs_cfg, days, marks) if marks else first
    for item in body["items"]:
        live = premiums.get(str(item.get("contract") or "").upper())
        item["live"] = ({k: live.get(k) for k in ("price", "basis", "as_of", "age_s", "reason", "label")}
                        if live else None)
        if live is None:
            item["live_reason"] = reason or ("closed: no live premium needed" if item.get("outcome")
                                             and item["outcome"]["first"] not in ("OPEN", "T1") else
                                             "no live quote for this contract")
    body["in_session"] = reason is None
    return body


def _costs() -> dict | None:
    try:
        from ideas import paper_ledger
        return paper_ledger.load_costs_config()
    except Exception as exc:   # no cost model: rupees stay null rather than guessed
        _log.warning("monitored_cost_config_unavailable error=%s", type(exc).__name__)
        return None


def build_router(store) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ideas/monitored")
    async def monitored(days: int = Query(default=WINDOW_DAYS, ge=1, le=MAX_DAYS)):
        try:
            return await read(store, clk.now(), await asyncio.to_thread(_costs), days)
        except Exception as exc:
            _log.warning("monitored_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Monitored ideas unavailable; check Operations.") from exc

    return router


