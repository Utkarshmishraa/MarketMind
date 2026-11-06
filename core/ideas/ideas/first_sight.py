"""Alert review 6 Nov 2026 (findings 1, 2, 3 and 9): what the live staged pass knows at the first sight of a setup, none of
which needs an option quote or changes a trading rule. Live pass only: nothing here is imported by the backtest
(backtest.core.engine), so its code fingerprint and every replay number stay as they are.

* ``first_sight_latency`` (finding 9): bar close -> first saved, from idea_events.detected_at for every first-sight event,
  routed to the Desk or not. The Desk latency cannot see the worst lateness: an entry too late to offer leaves its entry
  group as ENTRY_MISSED, so failing closed improved the number (6 Nov: 92.9 % within target against 77.8 % here).
* ``strike_pending_idea`` (finding 1): a formed setup needs only the underlying, yet nothing was saved until a strike passed
  a live quote check, and only a stored idea is promoted to the armed lane, so a setup waited in the screen lane (RVNL's
  10:02 bar saved 14:53). It is now saved at first sight, with no contract and no price, saying plainly why, and arms its
  symbol; the entry still needs a strike that passed the quote check. Same idea id as cycle 1, so the later derivation
  with a contract grows this idea.
* ``stamp_posting_verdict`` (finding 2): the loss filters answer at activation, but the answer is usually known when the
  idea is posted, so ideas were raised and cancelled in the same minute and DIVISLAB's card stayed pending 10:01 to 14:25 on
  a cost share that cannot change. The same verdicts are now stored at posting; a failing idea reaches no inbox row and
  reads "Not taken: <why>". Activation is untouched: if the market turns before it, the idea still comes.
* ``level_broken`` (finding 3): the first close beyond the level, as information. The hold and the entry rule are unchanged
  (changing them is a pre-registered study). Its own inbox row: a notice about an underlying has no contract and no idea.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any

from ideas.ideas import loss_filters
from ideas.ideas.lifecycle import Idea, stable_id
from ideas.ideas.messages import DERIVATION_KEY, FOOTER, NO_TRADE_YET, TEST_LABEL
from ideas.ideas.params import staged_time
from ideas.ideas.series import IST, Bar
from ideas.ideas.staged import NO_LIQUID_STRIKE, QUOTE_PENDING, first_stage, is_index_symbol, watch_near_miss

# A setup's first sight on the immediate "at" path, which has no WATCHLIST stage. A notice stage (store.NOTICE_STAGES), so
# the later derivation's IDEA is the same lifecycle.
SETUP_SEEN = "SETUP_SEEN"
LEVEL_BROKEN = "LEVEL_BROKEN"
STRIKE_PENDING_KEY = "strike_pending"     # event detail: why this first sight has no contract
FIRST_SIGHT_ENTRY_TYPES = ("IDEA", "NEW_IDEA")
FIRST_SIGHT_NOTICE_TYPES = ("WATCHLIST", "APPROACHING", SETUP_SEEN)
POSTING_KEY = "loss_filters_at_posting"   # IDEA event detail: the verdicts as of the posting bar
NOT_TAKEN = "not_taken"                   # silent_reasons key and reason code; the Desk reads its ``why``
QUIET_WHEN_NOT_TAKEN = ("IDEA", "IDEA_CANCELLED", "IDEA_EXPIRED")


# ── finding 9: the first-sight measure ───────────────────────────────────────────────────────────────────────────────
def first_sight_rows(conn: sqlite3.Connection, session: str, mode: str) -> list[dict]:
    """Every first-sight event of the session's ideas with its bar close and detection time, in the row shape
    ``inbox.latency_summary`` reads, whether or not it reached the inbox. An event re-simulated into a live day (T-365
    provenance) is not a detection and is left out."""
    types = (*FIRST_SIGHT_ENTRY_TYPES, *FIRST_SIGHT_NOTICE_TYPES)
    rows = conn.execute(
        "SELECT e.event_id, e.type AS event_type, e.bar_time AS event_at, e.detected_at AS received_at, i.symbol,"
        " i.family, i.kind FROM idea_events e JOIN ideas i ON i.idea_id = e.idea_id WHERE i.opened_session = ?"
        f" AND i.mode = ? AND e.provenance IS NULL AND e.detected_at IS NOT NULL AND e.type IN ({','.join('?' * len(types))})",
        (session, mode, *types)).fetchall()
    return [{**dict(r), "category": "STOCK_IDEA" if r["kind"] == "EQUITY" else "OPTION_IDEA"} for r in rows]


def first_sight_latency(rows: list[dict], target_s: float, worst: int = 5) -> dict:
    """Pure: ``inbox.latency_summary`` (one formula) over ``first_sight_rows``, plus the entry events per idea family (6
    Nov: STAGED_BREAKOUT p90 65 s, STAGED_BREAKDOWN p90 2 h). ``groups.entry`` is the figure to read beside the Desk's."""
    from ideas.inbox import latency_summary
    out = latency_summary(rows, target_s, worst)
    out["reference"] = "idea_events.detected_at - bar close, every first-sight event, shown on the Desk or not"
    entries = [r for r in rows if r["event_type"] in FIRST_SIGHT_ENTRY_TYPES]
    out["entry_by_family"] = {family: latency_summary([r for r in entries if r.get("family") == family], target_s)["all"]
                              for family in sorted({str(r.get("family")) for r in entries})}
    return out


# ── finding 1: a formed setup is saved at first sight ────────────────────────────────────────────────────────────────
def strike_refusal(strike_liquidity, root: str, side: str) -> dict | None:
    """The chooser's refusal of this side in this pass (staged.StrikeLiquidity.refused), None when no refusal is the reason
    it has no strike (no chain at all: nothing to trade, so nothing is saved)."""
    row = (getattr(strike_liquidity, "refused", None) or {}).get(f"{root} {side}")
    return row if isinstance(row, dict) and row.get("reason") in (QUOTE_PENDING, NO_LIQUID_STRIKE) else None


def _no_strike_text(refusal: dict) -> str:
    if refusal["reason"] == QUOTE_PENDING:
        return "No live option quote yet, so no strike is chosen and no premium is shown"
    return "No strike passed the liquidity check, so no strike is chosen and no premium is shown"


def strike_pending_idea(symbol: str, root: str, prev, bars: list[Bar], side: str, params: dict, at: datetime,
                        profile, refusal: dict) -> Idea | None:
    """The first sight of a side whose strike was refused in this pass: cycle 1's idea, status WATCH_ONLY (an armed
    status), no contract, no price, the underlying's facts and why there is no strike. None when the side has no setup
    by ``at``. The same first stage as simulate_staged, so the setup it saves is the one the next derivation finds."""
    setup, signal = first_stage(symbol, prev, bars, side, params, at, profile)
    if setup is None and signal is None:
        return None
    ce = side == "CE"
    session = bars[0].session
    seen_at, spot = (setup.watch_at, setup.spot_at_watch) if setup else signal
    level = setup.level if setup else round(prev.high if ce else prev.low, 2)
    reasons = list(setup.reasons) if setup else [f"{'above previous-day high' if ce else 'below previous-day low'} {level:,.2f}"]
    pending = {"reason": refusal["reason"], "text": _no_strike_text(refusal), "tried": list(refusal.get("tried") or [])}
    idea = Idea(idea_id=stable_id("STAGED", root, side, session, 1), kind="OPTION", symbol=root, side="BUY",
                family="STAGED_BREAKOUT" if ce else "STAGED_BREAKDOWN", horizon="OPTION", entry=0.0, entry_at=seen_at,
                stop=0.0, targets=[], reasons=[*reasons, pending["text"]], opened_session=session, contract=None,
                underlying_invalidation=None, status="WATCH_ONLY")
    mark = "not_applicable" if is_index_symbol(symbol) else "present" if profile is not None else "absent"
    idea.emit("WATCHLIST" if setup else SETUP_SEEN, seen_at, None, level=level, spot=spot, reasons=reasons,
              option_type=side, **{STRIKE_PENDING_KEY: pending, DERIVATION_KEY: {"rvol_profile": mark}})
    return idea


def stored_without_contract(prior: dict) -> bool:
    """``prior`` (IdeaStore._stored_state) is a strike-pending first sight: stored, but no contract was ever judged for
    it, so the checks made when an idea is first stored still have to run when it gets its contract."""
    if prior.get("status") != "WATCH_ONLY":
        return False
    payload = json.loads(prior.get("payload_json") or "{}")
    return payload.get("kind") == "OPTION" and not payload.get("contract")


def plain_message(idea: Idea, event, test: bool = False) -> str | None:
    """The message of a strike-pending idea's event (messages.render words a contract), None for any other idea."""
    if idea.kind != "OPTION" or idea.contract:
        return None
    d = event.detail
    if event.type in ("WATCHLIST", SETUP_SEEN):
        where = "above previous-day high" if d.get("option_type") == "CE" else "below previous-day low"
        lines = [f"👀 {idea.symbol} {d.get('option_type')} setup seen", "WATCH (rule match, not a validation)",
                 f"{idea.symbol} holding {where} {d.get('level'):,.2f} (spot {d.get('spot'):,.2f}).",
                 f"{d[STRIKE_PENDING_KEY]['text']}.", NO_TRADE_YET]
    else:
        lines = [f"⌛ Setup ended — {idea.symbol}", f"No strike was chosen for this setup. {d.get('reason') or ''}".strip(),
                 "No trade was opened by this plan; the idea is closed."]
    return "\n".join(([TEST_LABEL] if test else []) + lines + [FOOTER])


# ── finding 2: the loss filters' answer at posting ───────────────────────────────────────────────────────────────────
def stamp_posting_verdict(idea: Idea, guard: dict, market_bars: list[Bar] | None, costs: dict | None,
                          spread_pct: float | None = None) -> None:
    """Store on the IDEA event what ``loss_filters.verdicts`` (the one definition) answers at the posting bar; in enforce
    mode a failing idea then stays out of the inbox (``silence_not_taken``). Nothing about the idea's levels, status or
    activation changes. ``guard``: loss_filters.settings when they apply to this underlying, else {} (nothing stamped)."""
    event = next((e for e in idea.events if e.type == "IDEA"), None)
    contract = idea.contract or {}
    if not guard or event is None or not contract:
        return
    checks = loss_filters.verdicts(guard, at=event.at, direction=loss_filters.exposure(contract.get("option_type"), "BUY"),
                                   entry=event.price, t1=event.detail["targets"][0], lot_size=contract.get("lot_size"),
                                   market_bars=market_bars, costs=costs, exchange=contract.get("exchange"),
                                   symbol=contract.get("tradingsymbol"), tick=contract.get("tick_size"),
                                   spread_pct=spread_pct)
    event.detail[POSTING_KEY] = {"mode": guard["mode"], "failed": loss_filters.failed(checks), "checks": checks,
                                 "why": loss_filters.plain(checks)}
    silence_not_taken(idea)


def silence_not_taken(idea: Idea) -> None:
    """An idea whose IDEA failed at posting and that has not activated: its IDEA and the event that ends it are stored as
    evidence and never routed (the owner was never shown it, so a cancellation means nothing to him). The existing
    silent-event path of save_ideas logs them; an ACTIVATED of a later pass routes as ever (the market turned)."""
    if any(e.type == "ACTIVATED" for e in idea.events):
        return
    verdict = next(((e.detail or {}).get(POSTING_KEY) for e in idea.events if e.type == "IDEA"), None)
    if not isinstance(verdict, dict) or verdict.get("mode") != "enforce" or not verdict.get("failed"):
        return
    why = {"reason": NOT_TAKEN, "cap": None, "why": verdict.get("why")}
    idea.silent_reasons[NOT_TAKEN] = why
    for event in idea.events:
        if event.type in QUIET_WHEN_NOT_TAKEN:
            idea.silent_events.add(event.event_id)
            idea.silent_reasons[event.event_id] = why
    label = f"Not taken: {verdict.get('why')}"
    if label not in idea.reasons and not any(str(r).startswith(f"not taken: {verdict.get('why')}") for r in idea.reasons):
        idea.reasons.append(label)


# ── finding 3: the first close beyond the level ──────────────────────────────────────────────────────────────────────
def level_broken(symbol: str, root: str, prev, bars: list[Bar], side: str, params: dict, at: datetime,
                 max_age_s: float) -> dict | None:
    """The inbox row of the side's first 1-minute close beyond its level, on bars closed by ``at`` (the watch rule's own
    trace, staged.watch_near_miss, so never a second reading of the level), or None: never beyond, a setup can no
    longer form (past staged.latest_watch), or older than ``max_age_s`` (first seen too late to be news: the WATCHLIST
    or the late label says the rest). Information only: no entry, no contract, no price of the option."""
    closed = [b for b in bars if b.ts + timedelta(minutes=1) <= at]
    trace = watch_near_miss(symbol, prev, closed, side, params)
    bar = next((b for b in closed if b.ts.isoformat() == trace.get("first_beyond_at")), None)
    if bar is None:
        return None
    session: date = closed[0].session
    closed_at = bar.ts + timedelta(minutes=1)
    if closed_at.astimezone(IST).time() > staged_time(params, "latest_watch", session):
        return None
    if (at - closed_at).total_seconds() > max_age_s:
        return None
    ce, level = side == "CE", trace["level"]
    daily = level == round(prev.high if ce else prev.low, 2)   # a gap past the level: the watch rule's opening range
    name = f"{'previous-day' if daily else 'opening-range'} {'high' if ce else 'low'}"
    where = "above" if ce else "below"
    hold = params.get("watch_hold_minutes")
    message = (f"{root} closed {where} its {name} {level:,.2f} at {closed_at.astimezone(IST):%H:%M} IST (close "
               f"{bar.close:,.2f}).\nInformation only: no entry yet. A setup forms only if the break holds {hold} "
               f"minutes.\n{FOOTER}")
    return {"event_id": stable_id(LEVEL_BROKEN, root, side, session), "source": "IDEAS", "category": "OPTION_IDEA",
            "title": f"LEVEL BROKEN · {root} {where} {level:,.2f}", "message": message, "symbol": root,
            "event_at": closed_at.isoformat(),
            "payload": {"event_type": LEVEL_BROKEN, "mode": "ALERT", "kind": "OPTION", "symbol": root, "side": "BUY",
                        "price": None, "contract": None,
                        "detail": {"level": level, "spot": bar.close, "option_type": side, "hold_minutes": hold}}}


def level_notice_due(symbol: str, index_symbols: Any, stored_status: str | None) -> bool:
    """Who gets the notice: an index (always in the armed lane, so its minute is on time) and a side whose APPROACHING
    notice is stored (armed too, and the owner was told to watch it). Other stocks first appear with their setup; on a
    strong day ~100 stocks break a level, most never form one, and the screen lane would tell them late anyway."""
    if stored_status is not None:
        return stored_status == "APPROACHING"
    return symbol in index_symbols
