"""T-1323 (advisory loss warnings 4/4): GET /api/ideas/personal/day-review?date=YYYY-MM-DD, the evening review.

Owner, 22 Oct 2026 (14 of 15 trades lost): show your own trades of a session next to what core's own ideas did the same
day, so you can see the facts side by side. FACTS, NOT ADVICE: nothing here approves, sizes, places, changes or cancels
anything, no AI reads or writes it, and no figure is recomputed where an owner already computes it.

Readers reused (no second engine):
* Your trades: the Trade Tracker. Today: `/api/trades/personal/positions?status=all` (personal_closed_router.
  fetch_tracker, the read the Review card and risk-day use); a past session: `/api/trades/personal/closed?from=&to=`
  (personal_summary_router.fetch_past_day). The net of a leg is the Tracker's own P&L contract (pnl_contract,
  net since entry after charges, T-620); the reward:risk FAIL is the levels' own `risk_reward` check when the Tracker
  sends it (levels.risk.checks); the linked idea is the Tracker's own idea link (T-1044: linking is not working, so
  most legs say "not linked").
* core's ideas: the paper ledger (ideas/paper_ledger.py, PAPER / SIMULATED, built nightly 16:45 IST). Before the
  night's ledger run, the same session outcomes read model the ledger is built from (ideas/session_outcomes.py),
  labelled as such. LIVE provenance only; REPLAY / SIMULATED / DEMO rows are never counted.

Every part that cannot be read is listed in ``unavailable`` with the reason; it is never shown as 0.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date as Date, datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from fastapi import APIRouter, HTTPException, Query

from ideas import pnl_contract
from shared.contracts import kite_session
from shared.contracts.kite_session import ACCOUNT_CHOICE_PATTERN, account_scope
from shared.contracts.money import rupees

log = logging.getLogger(__name__)
from ideas.clock import IST

LABEL = "Evening review: facts, not advice"
MIA_LABEL = "Paper ideas (simulated fills, not your trades)"
FLIP_WINDOW_DEFAULT = 30          # minutes; owner 22 Oct 2026 (T-1321 / T-1323 brief); guardrails.yaml may override
FLIP_SOURCE_DEFAULT = "30 min (owner preference 22 Oct 2026, T-1323)"
NOT_LINKED = "not linked (the Tracker holds no idea link for this trade; linking is known-broken, T-1044)"
NO_RR_CHECK = "the Tracker did not send the reward:risk check for this trade (levels.risk.checks)"
NET_BASIS = "Trade Tracker P&L contract: net since entry after charges (FIFO fills, config/costs.yaml), never recomputed"
PAPER_BASIS = ("1 lot per idea at the card's entry, stop and targets under the idea's own exit rules; costs from "
               "config/costs.yaml; your figures are your real quantities, so the rupee totals are not like for like")


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _at(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo is not None else None


def _day_of(value: Any) -> str | None:
    moment = _at(value)
    return moment.astimezone(IST).date().isoformat() if moment else None


def _option_type(item: dict) -> str | None:
    kind = str(item.get("option_type") or "").upper()
    if kind in ("CE", "PE"):
        return kind
    symbol = str(item.get("tradingsymbol") or "").upper()
    return symbol[-2:] if symbol[-2:] in ("CE", "PE") else None


def direction(kind: Any, side: Any, option_type: str | None) -> str | None:
    """BULLISH / BEARISH view of a leg: a bought CE or a written PE is bullish, a bought PE or a written CE bearish;
    a non-option leg is bullish when bought, bearish when sold. None when the side is unknown."""
    side = str(side or "").upper()
    if side not in ("BUY", "SELL"):
        return None
    if option_type in ("CE", "PE"):
        up = (option_type == "CE") == (side == "BUY")
    elif str(kind or "").upper() == "OPTION":
        return None
    else:
        up = side == "BUY"
    return "BULLISH" if up else "BEARISH"


def _rr_check(item: dict) -> dict | None:
    """core's own reward:risk check of the entry levels, wherever the Tracker carries it; None when it sends none."""
    levels = item.get("levels") if isinstance(item.get("levels"), dict) else {}
    at_entry = item.get("levels_at_entry") if isinstance(item.get("levels_at_entry"), dict) else {}
    for holder in (levels.get("risk"), item.get("risk"), at_entry.get("risk")):
        checks = holder.get("checks") if isinstance(holder, dict) else None
        for check in checks if isinstance(checks, list) else []:
            if isinstance(check, dict) and check.get("name") == "risk_reward":
                return check
    return None


def _trade(item: dict, past: bool) -> dict:
    """One trade in the review shape, from a positions item (today) or a closed-trades item (past session)."""
    status = "CLOSED" if past else str(item.get("status") or "").upper()
    if past:
        net, net_reason = _num(item.get("net_pnl")), item.get("net_pnl_reason")
        opened, closed = item.get("entry_at"), item.get("exit_at")
    else:
        contract = pnl_contract.contract_of(item)
        net, net_reason = _num(contract["net_since_entry"]), contract["net_since_entry_reason"]
        opened, closed = item.get("opened_at"), item.get("closed_at")
    if status != "CLOSED":
        net, net_reason = None, "open: not closed yet"
    elif net is None:
        net_reason = net_reason or "the Tracker reports no net for this leg"
    option_type = _option_type(item)
    check = _rr_check(item)
    status_rr = str((check or {}).get("status") or "").upper()
    weak = True if status_rr == "FAIL" else False if status_rr == "PASS" else None
    link = item.get("idea_link") if isinstance(item.get("idea_link"), dict) else {}
    idea_id = link.get("idea_id") if link.get("idea_id") else None
    return {"symbol": item.get("tradingsymbol"), "name": item.get("name") or item.get("tradingsymbol"),
            "underlying": item.get("underlying"), "kind": item.get("kind"), "option_type": option_type,
            "side": str(item.get("side") or "").upper() or None,
            "direction": direction(item.get("kind"), item.get("side"), option_type),
            "status": status, "opened_at": opened, "closed_at": closed if status == "CLOSED" else None,
            "net": net, "net_reason": None if net is not None else net_reason,
            "weak_entry": weak,
            "weak_entry_detail": ({"value": check.get("value"), "limit": check.get("limit"), "status": status_rr}
                                  if check else None),
            "weak_entry_reason": None if weak is not None else (NO_RR_CHECK if check is None else
                                                                f"reward:risk check status {status_rr or 'unknown'}"),
            "flip": False, "flip_of": None,
            "linked_idea": idea_id, "linked_idea_text": None if idea_id else NOT_LINKED,
            "mia_overlap": []}


def flip_window() -> tuple[float, str]:
    """(minutes, source): guardrails.yaml flip_window_minutes when the owner set one, else the 30-min default."""
    try:
        from ideas import guardrails
        value = _num(guardrails.load().get("flip_window_minutes"))
        if value is not None and value > 0:
            return value, "config/guardrails.yaml flip_window_minutes"
    except Exception as exc:  # noqa: BLE001 - an unreadable file: the stated default
        log.warning("day_review_flip_window_unreadable error=%s", type(exc).__name__)
    return float(FLIP_WINDOW_DEFAULT), FLIP_SOURCE_DEFAULT


def mark_flips(trades: list[dict], window_minutes: float) -> None:
    """A flip: an entry on the same underlying with the opposite direction, opened within ``window_minutes`` after a
    LOSING close (known net < 0) of that underlying."""
    window = timedelta(minutes=window_minutes)
    for trade in trades:
        opened = _at(trade["opened_at"])
        if opened is None or not trade["underlying"] or trade["direction"] is None:
            continue
        for prior in trades:
            closed = _at(prior["closed_at"])
            if (prior is trade or closed is None or prior["underlying"] != trade["underlying"]
                    or prior["direction"] in (None, trade["direction"]) or prior["net"] is None or prior["net"] >= 0):
                continue
            if closed <= opened <= closed + window:
                trade["flip"], trade["flip_of"] = True, prior["symbol"]
                break


def your_trades(body: Any, day: str, past: bool, window: tuple[float, str]) -> tuple[dict | None, list[dict]]:
    """(yours block, unavailable parts). Today: legs closed on ``day`` plus legs still open; a past day: its closed
    legs. Pure; tested directly."""
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        return None, [{"part": "yours", "reason": "unexpected Trade Tracker response"}]
    trades = []
    for item in body["items"]:
        if not isinstance(item, dict):
            continue
        status = "CLOSED" if past else str(item.get("status") or "").upper()
        if status == "CLOSED" and _day_of(item.get("exit_at") if past else item.get("closed_at")) != day:
            continue
        if status not in ("CLOSED", "OPEN"):
            continue
        trades.append(_trade(item, past))
    trades.sort(key=lambda t: (str(t["opened_at"] or ""), str(t["symbol"] or "")))
    mark_flips(trades, window[0])
    closed = [t for t in trades if t["status"] == "CLOSED"]
    nets = [t["net"] for t in closed]
    known = [n for n in nets if n is not None]
    unavailable: list[dict] = []
    net = round(sum(known), 2) if closed and len(known) == len(nets) else (0.0 if not closed else None)
    if net is None:
        unavailable.append({"part": "yours.net", "reason": f"{len(nets) - len(known)} of {len(nets)} closed trades have "
                                                           "no Tracker net; the day net is not summed"})
    rr_known = [t for t in trades if t["weak_entry"] is not None]
    weak = sum(1 for t in rr_known if t["weak_entry"]) if rr_known else None
    if trades and not rr_known:
        unavailable.append({"part": "yours.weak_entries", "reason": NO_RR_CHECK + " for any trade of the day"})
    groups: dict[str, dict] = {}
    for t in closed:
        g = groups.setdefault(str(t["underlying"] or "UNKNOWN"), {"underlying": str(t["underlying"] or "UNKNOWN"),
                                                                   "trades": 0, "net": 0.0, "_unknown": 0})
        g["trades"] += 1
        if t["net"] is None:
            g["_unknown"] += 1
        else:
            g["net"] = round(g["net"] + t["net"], 2)
    by_underlying = []
    for g in sorted(groups.values(), key=lambda g: (g["net"] if not g["_unknown"] else 0.0, g["underlying"])):
        unknown = g.pop("_unknown")
        by_underlying.append({**g, "net": None if unknown else g["net"],
                              **({"net_reason": f"{unknown} trade(s) without a Tracker net"} if unknown else {})})
    return {"trades": len(closed), "open": len(trades) - len(closed),
            "wins": sum(1 for n in known if n > 0), "losses": sum(1 for n in known if n < 0),
            "net": net, "net_basis": NET_BASIS,
            "weak_entries": weak, "weak_entries_known": len(rr_known),
            "flips": sum(1 for t in trades if t["flip"]),
            "flip_rule": f"opposite direction on the same underlying opened within {window[0]:g} min of a losing "
                         f"close ({window[1]})",
            "by_underlying": by_underlying, "items": trades,
            "source": ("Trade Tracker closed trades of the session (fills basis), read-only" if past else
                       "Trade Tracker personal positions (fills basis), read-only")}, unavailable


def _ledger_row(r: dict) -> dict:
    return {"idea_id": r.get("idea_id"), "symbol": r.get("symbol"), "tradingsymbol": r.get("tradingsymbol"),
            "family": r.get("family"), "kind": r.get("kind"), "side": r.get("side"), "outcome": r.get("outcome"),
            "status": r.get("status"), "entry_at": r.get("entry_at"), "exit_at": r.get("exit_at"),
            "net_rupees_1_lot": _num(r.get("net_rupees_1_lot")), "option_type": _option_type(r),
            "provenance": r.get("provenance")}


def _outcomes_row(r: dict) -> dict:
    status = "OPEN" if r.get("outcome") == "OPEN" else "CLOSED"
    return {**_ledger_row({**r, "status": status}), "option_type": _option_type(r)}


def mia_ideas(rows: list[dict] | None, source: str | None, reason: str | None) -> tuple[dict, list[dict], list[dict]]:
    """(mia block, the LIVE alerted rows, unavailable parts) from paper ledger rows or session-outcome rows already in
    the ledger's row shape. Counts LIVE provenance only. Pure; tested directly."""
    if rows is None:
        return ({"ideas_alerted": None, "t1_before_stop": None, "stopped": None, "open": None, "net_after_costs": None,
                 "source": source, "label": MIA_LABEL, "basis": PAPER_BASIS},
                [], [{"part": "mia", "reason": reason or "The ideas could not be read"}])
    live = [r for r in rows if r.get("provenance") == "LIVE" and r.get("outcome") != "NOT_ENTERED"]
    closed = [r for r in live if r.get("status") == "CLOSED"]
    priced = [r["net_rupees_1_lot"] for r in closed if r.get("net_rupees_1_lot") is not None]
    unavailable = []
    net = round(sum(priced), 2) if priced else (0.0 if not closed else None)
    if closed and not priced:
        unavailable.append({"part": "mia.net_after_costs",
                            "reason": "no closed idea of the day has a rupee figure after costs (cost model not "
                                      "applied: not an option buy, or costs unavailable)"})
    excluded = sum(1 for r in rows if r.get("provenance") != "LIVE")
    return ({"ideas_alerted": len(live), "t1_before_stop": sum(r.get("outcome") == "T1_BEFORE_STOP" for r in live),
             "stopped": sum(r.get("outcome") == "STOP_FIRST" for r in live),
             "expired": sum(r.get("outcome") == "EXPIRED" for r in live),
             "open": sum(r.get("status") == "OPEN" for r in live),
             "net_after_costs": net, "net_known": len(priced), "net_unknown": len(closed) - len(priced),
             "excluded_non_live": excluded, "source": source, "label": MIA_LABEL, "basis": PAPER_BASIS,
             "alerted_basis": "ideas alerted with an entry that day (entered ideas, LIVE provenance)"},
            live, unavailable)


def overlaps(trades: list[dict], ideas: list[dict]) -> list[dict]:
    """Your trades on the same underlying and direction as an alerted core idea of the day (marks each trade too)."""
    out = []
    for trade in trades:
        if not trade["underlying"] or trade["direction"] is None:
            continue
        for idea in ideas:
            if str(idea.get("symbol") or "").upper() != str(trade["underlying"]).upper():
                continue
            if direction(idea.get("kind"), idea.get("side"), idea.get("option_type")) != trade["direction"]:
                continue
            trade["mia_overlap"].append(idea.get("idea_id"))
            out.append({"your_symbol": trade["symbol"], "underlying": trade["underlying"],
                        "direction": trade["direction"], "your_opened_at": trade["opened_at"], "your_net": trade["net"],
                        "idea_id": idea.get("idea_id"), "idea_family": idea.get("family"),
                        "idea_symbol": idea.get("tradingsymbol"), "idea_entry_at": idea.get("entry_at"),
                        "idea_outcome": idea.get("outcome"), "idea_net_rupees_1_lot": idea.get("net_rupees_1_lot"),
                        "idea_label": MIA_LABEL})
    return out


def facts(yours: dict | None, mia: dict, overlap: list[dict]) -> list[str]:
    """Plain-language sentences of what happened; statements of fact only, never a recommendation."""
    out = []
    if yours is not None:
        net = f"; net after charges {rupees(yours['net'])}" if yours["net"] is not None else "; day net unknown"
        out.append(f"You closed {yours['trades']} trade(s): {yours['wins']} won, {yours['losses']} lost{net}.")
        if yours["open"]:
            out.append(f"{yours['open']} of your trade(s) were still open.")
        if yours["weak_entries"] is not None:
            out.append(f"{yours['weak_entries']} of {yours['weak_entries_known']} entries with the reward:risk check "
                       "failed that check at entry.")
        if yours["flips"]:
            out.append(f"{yours['flips']} entr{'y was a flip' if yours['flips'] == 1 else 'ies were flips'} (the "
                       "opposite side on the same underlying soon after a losing close).")
        worst = next((g for g in yours["by_underlying"] if g["net"] is not None and g["net"] < 0), None)
        if worst:
            out.append(f"Your largest loss by underlying: {worst['underlying']}, {worst['trades']} trade(s), "
                       f"{rupees(worst['net'])}.")
    if mia["ideas_alerted"] is not None:
        net = (f"; paper net after costs {rupees(mia['net_after_costs'])} at 1 lot each"
               if mia["net_after_costs"] is not None else "; paper net unknown")
        out.append(f"Alerted {mia['ideas_alerted']} idea(s) (paper, simulated fills): {mia['t1_before_stop']} "
                   f"reached target 1 before the stop, {mia['stopped']} hit the stop first, {mia['open']} still "
                   f"open{net}.")
    if yours is not None and mia["ideas_alerted"] is not None:
        matched = len({o["your_symbol"] + str(o["your_opened_at"]) for o in overlap})
        out.append(f"{matched} of your trade(s) were on the same underlying and side as an alerted idea.")
        out.append("The paper figures are 1 lot per idea; your figures are your real quantities, so the rupee "
                   "totals are not like for like.")
    return out


def _paper_rows(ledger, day: str) -> tuple[list[dict] | None, str | None, str | None]:
    """(rows, source, reason) of the night's paper ledger run for ``day``; (None, None, reason) when it has none."""
    from ideas import paper_scores
    view = paper_scores.session_view(ledger, day)
    if view.get("status") != "OK":
        return None, None, view.get("reason") or "no paper ledger run for this session"
    return ([_ledger_row(r) for r in view.get("items") or []],
            f"paper ledger (PAPER / SIMULATED, nightly run {((view.get('run') or {}).get('built_at')) or 'unknown'})",
            None)


def _outcome_rows(store, day: str) -> tuple[list[dict] | None, str | None, str | None]:
    """Before the night's ledger run: the session outcomes read model the ledger is built from (read only)."""
    from ideas import session_outcomes
    from ideas.session_outcomes_inputs import outcome_costs as _costs
    report = session_outcomes.build(store, Date.fromisoformat(day), _costs(), 2000)
    return ([_outcomes_row(r) for r in report.get("items") or []],
            "session outcomes (the paper ledger's source; tonight's ledger run has not happened yet), PAPER / SIMULATED",
            None)


def read_mia(ledger, store, day: str) -> tuple[list[dict] | None, str | None, str | None]:
    reasons = []
    if ledger is not None:
        try:
            rows, source, reason = _paper_rows(ledger, day)
            if rows is not None:
                return rows, source, None
            reasons.append(f"paper ledger: {reason}")
        except Exception as exc:  # noqa: BLE001 - unknown is stated
            log.warning("day_review_paper_ledger_failed error=%s", type(exc).__name__)
            reasons.append(f"paper ledger unreadable ({type(exc).__name__})")
    if store is not None:
        try:
            return _outcome_rows(store, day)
        except Exception as exc:  # noqa: BLE001 - unknown is stated
            log.warning("day_review_session_outcomes_failed error=%s", type(exc).__name__)
            reasons.append(f"session outcomes unreadable ({type(exc).__name__})")
    return None, None, "; ".join(reasons) or "no idea store configured"


def review(day: str, now: datetime, tracker_body: Any, tracker_reason: str | None, past: bool,
           mia_rows: list[dict] | None, mia_source: str | None, mia_reason: str | None,
           window: tuple[float, str] = (float(FLIP_WINDOW_DEFAULT), FLIP_SOURCE_DEFAULT)) -> dict:
    """The response body. Pure; tested directly."""
    unavailable: list[dict] = []
    if tracker_body is None:
        yours, part = None, [{"part": "yours", "reason": tracker_reason or "Trade Tracker not read"}]
    else:
        yours, part = your_trades(tracker_body, day, past, window)
    unavailable += part
    mia, live, part = mia_ideas(mia_rows, mia_source, mia_reason)
    unavailable += part
    overlap = overlaps(yours["items"], live) if yours is not None and mia_rows is not None else []
    if yours is None or mia_rows is None:
        unavailable.append({"part": "overlap", "reason": "needs both your trades and the ideas of the day"})
    return {"date": day, "as_of": now.astimezone(IST).isoformat(), "label": LABEL, "mode": "READ_ONLY",
            "advice": "none: facts only; MarketMind never places, changes or cancels an order",
            "yours": yours, "mia": mia, "overlap": overlap, "facts": facts(yours, mia, overlap),
            "unavailable": unavailable}


# Owner 10 Nov 2026 (Slow pages: Day review p95 654 ms, p50 29 ms): every read fetched your trades from the Trade Tracker
# over HTTP and read the paper ledger again, so a read after a quiet spell paid both. The day's review is now kept: the
# same day's answer is served from memory for KEEP_SECONDS, then served at once while ONE background build replaces it,
# up to STALE_SECONDS; only a first read of a day (or an older answer) builds while the read waits. The evening review
# changes only when a trade or an idea of the day closes, so a minute-old answer is the review.
KEEP_SECONDS = 30.0
STALE_SECONDS = 900.0


def build_router(tracker_url: str | None = None, idea_store=None, trading_db=None,
                 fetch_today: Callable[[str | None], Awaitable[tuple[dict | None, str | None]]] | None = None,
                 fetch_past: Callable[[str | None, str], Awaitable[tuple[dict | None, str | None]]] | None = None,
                 mia_reader: Callable[[str], tuple[list[dict] | None, str | None, str | None]] | None = None,
                 clock: Callable[[], datetime] | None = None, kept_clock: Callable[[], float] | None = None) -> APIRouter:
    import time
    from ideas.read_flights import KeptAnswers
    router = APIRouter()
    now_fn = clock or (lambda: datetime.now(timezone.utc))
    kept = KeptAnswers(kept_clock or time.monotonic, KEEP_SECONDS, STALE_SECONDS,
                       keepable=lambda body: not body.get("unavailable"),   # a part that could not be read is never kept
                       on_error=lambda exc: log.warning("day_review_rebuild_failed error=%s", type(exc).__name__))
    ledger = None
    if trading_db is not None:
        from ideas.paper_ledger import PaperLedger, ledger_path
        ledger = PaperLedger(ledger_path(trading_db))

    @router.get("/api/ideas/personal/day-review")
    async def personal_day_review(date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                                  account: str | None = Query(default=None, pattern=ACCOUNT_CHOICE_PATTERN)):
        """T-3419: ``account`` a | b | both (default the main book's): your side of the review is that account's own
        trades; both = one review per account side by side under ``accounts`` (never one mixed tally)."""
        try:
            ids = account_scope(account)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        today = now_fn().astimezone(IST).date().isoformat()
        day = date or today
        _how, body = await kept.read(f"{day}|{'+'.join(ids)}", today, None, lambda: build(day, today, ids))
        return body

    async def build(day: str, today: str, ids: tuple[str, ...]) -> dict:
        now = now_fn()
        past = day != today
        if past:
            from ideas.personal_summary_router import fetch_past_day
            body, reason = await (fetch_past or fetch_past_day)(tracker_url, day)
        else:
            from ideas.personal_closed_router import fetch_tracker
            body, reason = await (fetch_today or fetch_tracker)(tracker_url)
        if body is None:
            log.warning("day_review_tracker_unavailable reason=%s", reason)
        reader = mia_reader or (lambda d: read_mia(ledger, idea_store, d))
        rows, source, mia_reason = await asyncio.to_thread(reader, day)
        reviews = [review(day, now, account_body(body, a), reason, past, rows, source, mia_reason, flip_window())
                   for a in ids]
        if len(kite_session.ACCOUNTS) > 1:
            reviews = [{**r, "account": kite_session.account_meta(a)} for r, a in zip(reviews, ids)]
        if len(ids) == 1:
            return reviews[0]
        return {"date": day, "label": LABEL, "mode": "READ_ONLY", "accounts": reviews,
                # a part either account could not read keeps the pair out of the kept answers, as one review's would
                "unavailable": [u for r in reviews for u in r.get("unavailable") or []]}

    return router


def account_body(body: Any, account: str) -> Any:
    """T-3419: the Trade Tracker's answer cut to one Kite account's legs (kite_session.item_account: a tracked leg's
    tag, else its position key, else the main book's)."""
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        return body
    return {**body, "items": [i for i in body["items"]
                              if isinstance(i, dict) and kite_session.item_account(i) == account]}
