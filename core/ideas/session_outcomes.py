"""Session outcomes read model (T-236, R-082): every idea core triggered on one IST session, with how it ended.

Read only. Built from the stored idea events and the WS-C ``idea_outcomes`` rows (T-252); it never re-simulates an idea,
never approves, alerts or orders anything, and never invents a number: anything that cannot be computed from the stored
evidence is ``None`` (rupees without a lot size or an exit price, R without a stop, and so on).

T-558 (review 9 Oct, F5): R and rupees are the ACTUAL result, from the idea's own closing event (a T1 touch moves the
stop to cost and books nothing, so "T1 then trailed at cost" is about 0 R, said in ``exit_reason``). The replay labeller's
policy (``backtest.outcomes``: the whole position leaves at the first of target 1 / stop) is reported beside it as
``counterfactual_t1_exit_*``, labelled COUNTERFACTUAL and never added to a live total. R is measured on the idea's own
traded price (option premium for option ideas, share price for equity ideas), signed by side. Rupees after costs are computed for option ideas only (``config/costs.yaml`` is a long-premium
option cost model) with the fallback slippage, because no quote spread is stored per idea.

Rows whose provenance is not LIVE (REPLAY / SIMULATED / DEMO) are listed, marked, and excluded from every live total.

T-494 (05 §11.3-5, §12, §14; 06 §6.4; panel Q1): each row also carries its journal (when the card was put up and first
shown, the idea price and live bid / ask at that moment, when it was approved or rejected, an override and its reason,
the user's own take from the idea-position link, the user's process notes) and its carry measurement: open at the plan
exit (early_exit.yaml time_stop.last_exit_ist), carried overnight, the plan-exit result beside the horizon result, and
the COUNTERFACTUAL carry (next open, next plan exit, gap through the stop). Recording and reporting only.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from collections import OrderedDict
from datetime import date, datetime, time, timedelta
from pathlib import Path

from shared.contracts.event_kinds import STOP_HIT_KINDS, closes_idea
from ideas import regime_vocab, rule_version
from ideas.ideas import journal as idea_journal
from ideas.ideas import personal_match
from shared.contracts import nearby_strike
from ideas.ideas.evidence import (COUNTERFACTUAL_T1_LABEL, OTHER_EXIT_TYPES, compute_outcome,
                                         entry_event, exit_reason)
from ideas.ideas.level_check import levels_issue, stop_pair
from ideas.ideas.lifecycle import STAGED_FAMILIES
from shared.session import IST
from ideas import clock as clk
from shared.contracts.numeric import to_float
from ideas.clock import parse_aware

_log = logging.getLogger(__name__)
SCHEMA = "session_outcomes/1"
LIVE = "LIVE"
REFUSED_PAPER = "REFUSED_PAPER"   # T-4012: a setup the options lane refused, measured as paper (never in a live total)
OUTCOMES = ("T1_BEFORE_STOP", "STOP_FIRST", "EXPIRED", "OPEN", "NOT_ENTERED")
NOTE = ("Decision support, not orders. Outcome = first of target 1 / stop after the entry alert. R and rupees are the ACTUAL "
        "result at the idea's own exit (a T1 touch moves the stop to cost and books nothing), on the traded price; rupees "
        "are for 1 lot after costs (option ideas only, fallback slippage) and null where the evidence is missing. "
        "'If booked at T1' figures are COUNTERFACTUAL and never part of a total of what happened.")
_FLAG_KEYS = ("simulated", "demo", "mock", "replay", "test")
_NO_MONEY = {"gross_rupees_1_lot": None, "costs_rupees_1_lot": None, "net_rupees_1_lot": None}
# T-494: the carry measurement covers ideas planned to exit the same session (D-001 OPTION, T-514 INTRADAY cash short);
# FLASH / SHORT_TERM equity ideas are POSITIONAL by design (lifecycle.HORIZONS) and are not part of it.
CARRY_SCOPE_HORIZONS = ("OPTION", "INTRADAY")
CARRY_LABEL = ("COUNTERFACTUAL carry: the idea's own price at the next open / next plan exit, as if held overnight; "
               "never a result that happened, never part of a live total")
PLAN_EXIT_SOURCE = "config/early_exit.yaml time_stop.last_exit_ist"
_END_TYPES = {"IDEA_EXPIRED", "IDEA_CANCELLED", "IDEA_WITHDRAWN"}
_UNSET = object()
# T-859: stop slippage. TAPE only when a recorded quote of the contract lies within this many seconds of the stop bar
# (the STOP_HIT event time, the bar's close); else CANDLE (the candle model's fill: the stop, or the bar open on a gap).
STOP_TAPE_WINDOW_S = 60
STOP_SLIPPAGE_LABEL = ("RESEARCH: R and rupees (1 lot) the stop exit filled beyond the planned stop. TAPE = the recorded "
                       "bid (ask for a short) nearest the stop bar within 60 s; CANDLE = the candle model's fill. Report "
                       "only: no stop rule is changed by it")
# T-860: staged ideas (lifecycle.STAGED_FAMILIES); the level cross is the hold start the staged engine writes in its
# reason ("above previous-day high 846.05 since 13:25 IST", ideas/ideas/staged.find_watch)
_SINCE = re.compile(r"(?:above|below) [^\d]*([\d,]+(?:\.\d+)?) since (\d{1,2}):(\d{2}) IST")


def today_ist() -> date:
    return clk.now(IST).date()


def provenance(idea: dict, store_mode: str, outcome_row: dict | None) -> str:
    """LIVE only when the store is the live one and nothing on the idea or its outcome row says otherwise."""
    names = {"REPLAY": "REPLAY", "TEST": "REPLAY", "SIMULATED": "SIMULATED", "MOCK": "SIMULATED", "DEMO": "DEMO"}
    for source in (store_mode, (outcome_row or {}).get("mode"), idea.get("mode")):
        found = names.get(str(source or "").upper())
        if found:
            return found
    for key in _FLAG_KEYS:
        if idea.get(key) is True:
            return names[key.upper()]
    from ideas.ideas import paper_only
    return REFUSED_PAPER if paper_only.refused_paper(idea) else LIVE


def refused_of(idea: dict) -> dict:
    """T-4012: {refused_check, refused_reason} of a refused-paper idea (the lane's check that refused it and its words, from
    the idea's silent reason and its first event's lane facts), else both None."""
    none = {"refused_check": None, "refused_reason": None}
    from ideas.ideas import paper_only
    if not paper_only.refused_paper(idea):
        return none
    lane = next((e["detail"]["option_lane"] for e in idea.get("events") or []
                 if isinstance((e.get("detail") or {}).get("option_lane"), dict)), {})
    return {"refused_check": (lane.get("refused_paper") or {}).get("failed_check"),
            "refused_reason": idea["silent_reasons"]["*"].get("why")}


def _json(text):
    try:
        return json.loads(text) if isinstance(text, str) else text
    except ValueError:
        return None


def _gate_verdict(gate) -> dict | None:
    if not isinstance(gate, dict):
        return None
    return {"verdict": gate.get("verdict"), "code": gate.get("code"), "mode": gate.get("mode"), "reason": gate.get("reason")}


def _first_detail(events: list[dict], key: str):
    for event in events:
        value = (event.get("detail") or {}).get(key)
        if value is not None:
            return value
    return None


def classify(first_outcome: str, entered: bool, closed: bool) -> str:
    if not entered:
        return "NOT_ENTERED"
    if first_outcome == "T1":
        return "T1_BEFORE_STOP"
    if first_outcome == "STOP":
        return "STOP_FIRST"
    if first_outcome == "EXIT_OTHER" or closed:
        return "EXPIRED"
    return "OPEN"


def _exit_event(events: list[dict], first_outcome: str, entry_at) -> dict | None:
    wanted = {"T1": lambda t: t in ("TARGET_1_HIT", "TARGET_HIT"), "STOP": lambda t: t in STOP_HIT_KINDS,
              "EXIT_OTHER": lambda t: t in OTHER_EXIT_TYPES}.get(first_outcome)
    if wanted is None:
        return None
    return next((e for e in events if wanted(e["type"]) and e["at"] >= entry_at), None)


def _closing_event(events: list[dict], entry_at) -> dict | None:
    """The event that closed the position (stop, trailing stop, time / expiry exit, final target)."""
    return next((e for e in events if e["at"] >= entry_at
                 and closes_idea(e["type"], (e.get("detail") or {}).get("final"))), None)


def _fail_reason(label: str, exit_event: dict | None, events: list[dict], outcome: dict) -> tuple[str | None, str | None]:
    """(code, plain text) for a failed or expired idea; None for a win, an open idea or one never entered."""
    if label not in ("STOP_FIRST", "EXPIRED"):
        return None, None
    if exit_event is None:
        code = "IDEA_EXPIRED" if any(e["type"] == "IDEA_EXPIRED" for e in events) else "CLOSED_WITHOUT_EXIT_EVENT"
        return code, "the idea closed without reaching target 1 or the stop"
    detail = exit_event.get("detail") or {}
    parts = []
    minutes = to_float(outcome.get("minutes_to_outcome"))
    if minutes is not None:
        parts.append(f"{'stop' if label == 'STOP_FIRST' else 'exit'} {minutes:g} min after the entry alert")
    mfe = to_float(outcome.get("mfe_r"))
    if mfe is not None:
        parts.append(f"best excursion {mfe:+.2f}R before it")
    if detail.get("reason"):
        parts.append(str(detail["reason"]).replace("_", " ").lower())
    return exit_event["type"], "; ".join(parts) or exit_event["type"].replace("_", " ").lower()


def _rupees(kind, entry, exit_price, side, lot_size, costs_cfg, symbol=None, base=None, entry_quoted=False,
            exit_quoted=False, at_entry=None, at_exit=None) -> dict:
    """T-3132 (finding 5): the one net of a trade (paper_ledger.net_of -> option_charges.trade_net) on the session's base."""
    entry, exit_price, lot = to_float(entry), to_float(exit_price), to_float(lot_size)
    if kind != "OPTION" or costs_cfg is None or entry is None or exit_price is None or not lot or lot <= 0:
        return dict(_NO_MONEY)
    from ideas.paper_ledger import net_of, priced_side
    if not priced_side(kind, side, base):   # T-3370: a written option from the base with option_sell (paper_costs/4)
        return dict(_NO_MONEY)
    try:
        money = net_of(entry, exit_price, lot, costs_cfg, base, entry_quoted, exit_quoted, symbol, None, at_entry, at_exit,
                       side=str(side or "BUY").upper())
    except Exception as exc:   # a missing / broken cost file must not fake a rupee figure
        _log.warning("session_outcomes_costs_unavailable error=%s", type(exc).__name__)
        return dict(_NO_MONEY)
    if money["net_rupees"] is None:   # T-955: a missing rate is UNAVAILABLE, never 0
        return dict(_NO_MONEY)
    return {"gross_rupees_1_lot": money["gross_rupees"], "costs_rupees_1_lot": money["costs_rupees"],
            "net_rupees_1_lot": money["net_rupees"]}


def _session_base(entry_at) -> dict | None:
    """The paper cost base of the session a trade entered in (paper_ledger.cost_base), so old sessions stay on their own."""
    from ideas.paper_ledger import cost_base
    moment = parse_aware(entry_at)
    return cost_base(moment.astimezone(IST).date().isoformat()) if moment is not None else None


def carry_state(events: list[dict], entry_ev: dict | None, close_ev: dict | None, plan_exit: time | None,
                now: datetime) -> dict:
    """T-494: for an entered idea, whether it ended by the plan exit, was still open at it, and was carried overnight
    (None = not known yet, or not measurable)."""
    out = {"closed_by_plan_exit": None, "open_at_plan_exit": None, "carried_overnight": None}
    entry_at = parse_aware(entry_ev["at"]) if entry_ev else None
    if entry_at is None:
        return out
    day = entry_at.astimezone(IST).date()
    today = now.astimezone(IST).date()
    end = close_ev or next((e for e in events if e["type"] in _END_TYPES and e["at"] >= entry_ev["at"]), None)
    end_at = parse_aware(end["at"]) if end else None
    out["carried_overnight"] = end_at.astimezone(IST).date() > day if end_at else (True if today > day else None)
    if plan_exit is None:
        return out
    cutoff = datetime.combine(day, plan_exit, IST)
    if entry_at >= cutoff:   # entered after the plan exit (a late entry): neither ended by it nor open at it
        out["closed_by_plan_exit"] = out["open_at_plan_exit"] = False
    elif end_at is not None:
        out["closed_by_plan_exit"], out["open_at_plan_exit"] = end_at <= cutoff, end_at > cutoff
    elif now >= cutoff:
        out["closed_by_plan_exit"], out["open_at_plan_exit"] = False, True
    return out


def _carry(state: dict, marks: dict, plan_exit: time | None, entry_ev: dict | None, r_at, r_multiple, settled: bool,
           valid: bool, stop, side: str, money_at) -> dict:
    """T-494 (panel Q1): the plan-exit result beside the horizon result and the COUNTERFACTUAL carry from the
    recorded marks (journal.idea_marks). Nothing is interpolated: a missing mark is a null with its reason."""
    def price(kind):
        return to_float((marks.get(kind) or {}).get("price"))

    plan_r = plan_basis = None
    if valid and state["closed_by_plan_exit"] and settled:
        plan_r, plan_basis = r_multiple, "ACTUAL_EXIT_BY_PLAN_EXIT"
    elif valid and state["open_at_plan_exit"] and price("PLAN_EXIT") is not None:
        plan_r, plan_basis = r_at(price("PLAN_EXIT")), "PLAN_EXIT_MARK"
    held = bool(state["open_at_plan_exit"]) and valid       # the counterfactual: held past the plan exit
    next_open, next_plan = price("NEXT_OPEN"), price("NEXT_PLAN_EXIT")
    gap = None
    if held and next_open is not None and stop is not None:
        gap = next_open <= stop if side == "BUY" else next_open >= stop
    night = None
    next_session = (marks.get("NEXT_OPEN") or {}).get("session")
    if held and next_session and entry_ev is not None:
        days = (date.fromisoformat(next_session) - parse_aware(entry_ev["at"]).astimezone(IST).date()).days
        night = "WEEKNIGHT" if days == 1 else "PRE_WEEKEND_OR_HOLIDAY"
    return {**state, "plan_exit_ist": plan_exit.strftime("%H:%M") if plan_exit else None,
            "plan_exit_r": plan_r, "plan_exit_basis": plan_basis,
            "plan_exit_missing_reason": ("no closed bar ending at the plan exit was recorded (idea_marks PLAN_EXIT)"
                                         if held and plan_r is None else None),
            "horizon_r": r_multiple,
            "counterfactual_next_open_r": r_at(next_open) if held else None,
            "counterfactual_next_plan_exit_r": r_at(next_plan) if held else None,
            "counterfactual_next_plan_exit_net_rupees_1_lot": (money_at(next_plan)["net_rupees_1_lot"]
                                                               if held and next_plan is not None else None),
            "gap_through_stop": gap, "night": night, "label": CARRY_LABEL if held else None}


def _record(journal: dict | None, entry_ev: dict | None) -> dict:
    """T-494: the journal of one idea as a row field (entry card first; every card kept in ``cards``)."""
    jr = journal or {}
    cards = jr.get("cards") or []
    card = next((c for c in cards if entry_ev is not None and c.get("event_id") == entry_ev.get("event_id")), None)
    card = card or {}
    return {"received_at": card.get("received_at"), "first_shown_at": card.get("first_shown_at"),
            "shown_after_received_s": card.get("shown_after_received_s"), "at_alert": card.get("at_alert"),
            "decision": card.get("status"), "acted_at": card.get("acted_at"), "minutes_to_act": card.get("minutes_to_act"),
            "override": bool(jr.get("override")),
            "override_reason": next((c["override_reason"] for c in cards if c.get("override")), None),
            "link": jr.get("link"), "taken": idea_journal.taken(jr),
            "process": (jr.get("process") or [None])[-1], "process_entries": len(jr.get("process") or []),
            "cards": cards}


def regime_label(regime: dict | None) -> str:
    """T-861: the canonical (backtest-gate vocabulary) regime of an entered idea. LIVE ideas carry the
    regime_vocab.evidence_regime block (canonical / native / source / as_of / confidence); the old code read a
    'market_regime' key no LIVE idea has, so every idea was UNKNOWN. A legacy block with only market_regime is mapped
    through the same vocabulary; no block is UNAVAILABLE (never guessed). Confidence is context only, never a bucket."""
    if not isinstance(regime, dict):
        return "UNAVAILABLE"
    if regime.get("canonical"):
        return str(regime["canonical"])
    if regime.get("market_regime"):
        return regime_vocab.to_canonical(regime["market_regime"], "BACKTEST_GATE")["canonical"]
    return "UNAVAILABLE"


def _sell_key(side: str) -> str:
    return "bidprice" if side == "BUY" else "askPrice"


def _stop_touch(tape, symbol: str | None, level: float | None, at: datetime | None, side: str,
                bar_minutes: int = 1) -> tuple[dict | None, str | None]:
    """T-3132 (finding 7): (quote, None) for the first recorded quote showing the stop broken, from the start of the stop's
    bar (``bar_minutes`` long, T-3893) to STOP_TAPE_WINDOW_S after it: its exit-side price or last trade at or beyond
    ``level``, as a stop order triggers. The fill is that quote's exit-side price, never better than the level (as an entry
    is floored at its trigger). A quote from before the level broke is not a fill. Else (None, why). ``tape`` is a
    quote_tape.TapeReplay."""
    if tape is None:
        return None, "no quote tape recorded for this session"
    if not symbol or at is None or level is None:
        return None, "no contract, level or stop time to look up on the tape"
    key, sign = _sell_key(side), 1 if side == "BUY" else -1
    seen = priced = False
    for quote in tape.quotes_between(symbol, at - timedelta(minutes=bar_minutes),
                                     at + timedelta(seconds=STOP_TAPE_WINDOW_S)):
        seen = True
        price = to_float((quote.get("leg") or {}).get(key))
        if price is None or price <= 0:
            continue
        priced = True
        last = to_float((quote.get("leg") or {}).get("lastPrice"))
        if sign * (level - price) >= 0 or (last is not None and last > 0 and sign * (level - last) >= 0):
            recorded = parse_aware(quote["replay"]["recorded_at"])
            return {"price": min(price, level) if side == "BUY" else max(price, level), "recorded_at": recorded.isoformat(), "gap_s": round(abs((recorded - at).total_seconds()), 1),
                    "price_field": key, "source": quote.get("source")}, None
    if not seen:
        return None, f"no recorded quote within {STOP_TAPE_WINDOW_S} s of the stop bar"
    if not priced:
        return None, f"the recorded quote within {STOP_TAPE_WINDOW_S} s has no {'bid' if side == 'BUY' else 'ask'}"
    return None, f"no recorded {'bid' if side == 'BUY' else 'ask'} reached the stop within {STOP_TAPE_WINDOW_S} s of the stop bar"


def stop_slippage(close_ev: dict | None, stop, entry, risk, side: str, lot_size, symbol: str | None, tape,
                  mae_r=None, bar_minutes: int = 1) -> dict | None:
    """T-859 / T-3132 (finding 7): how far beyond its level a stop exit filled, for an idea closed by its initial stop or a
    trailing stop (not an underlying-invalidation exit, which leaves at the bar close by design). None for every other
    idea. The level of an initial stop is ``stop``; of a trailing stop, the stop it held when hit (the event's own detail,
    else its candle price). ``r_beyond_stop`` > 0 = filled worse than the level. The stop bar's worst point (MAE - 1 R) is
    context: the candle model fills at the stop unless the bar opens through it, so it never shows a gap inside a bar."""
    kind = (close_ev or {}).get("type")
    if close_ev is None or kind not in STOP_HIT_KINDS or not risk or entry is None or stop is None:
        return None
    if (close_ev.get("detail") or {}).get("reason") == "UNDERLYING_INVALIDATION":
        return None
    sign = 1 if side == "BUY" else -1
    candle = to_float(close_ev.get("price"))
    level = stop if kind == "STOP_HIT" else candle
    at = parse_aware(close_ev.get("at"))
    quote, why = _stop_touch(tape, symbol, level, at, side, bar_minutes)
    fill, basis = (quote["price"], "TAPE") if quote else (candle, "CANDLE")
    if fill is None or level is None:
        return None
    beyond = round(sign * (level - fill) / risk, 3) + 0.0   # + 0.0: never a "-0.0" in the report
    lot = to_float(lot_size)
    detected = parse_aware(close_ev.get("detected_at"))
    mae = to_float(mae_r)
    return {"basis": basis, "basis_reason": None if quote else why, "stop_kind": kind, "stop": level, "fill": fill,
            "candle_fill": candle, "r_at_fill": round(sign * (fill - entry) / risk, 3), "r_beyond_stop": beyond,
            "rupees_beyond_stop_1_lot": round(sign * (level - fill) * lot, 2) if lot else None,
            "quote": quote, "stop_bar_at": close_ev.get("at"),
            "stop_bar_worst_r_beyond_stop": round(mae - 1, 3) if mae is not None and mae > 1 and kind == "STOP_HIT" else None,
            "alert_detected_after_s": round((detected - at).total_seconds(), 1) if detected and at else None,
            "label": STOP_SLIPPAGE_LABEL}


TOUCH_NO_QUOTE = "TOUCH_NO_QUOTE"   # the plain label of finding 8: "touch, no quote"


def target_fill(close_ev: dict, side: str, symbol: str | None, tape,
                bar_minutes: int = 1) -> tuple[float | None, str, str | None]:
    """T-3132 (finding 8): (price, basis, label) of a target exit. A target counts at its level only when a recorded bid in
    its bar reached it (TAPE_BID_TOUCH). Quotes in the bar that never bid there: the first bid after the bar, whatever it
    is (TAPE_BID_AFTER, labelled with that quote's time). No quote in the bar, or none after it to price from: the level
    on a candle touch, labelled 'touch, no quote' (TOUCH_NO_QUOTE). Queue position cannot be known from these quotes.
    T-3893 (live 17 Nov 2026: a target hit at 846.4, stamped 10:20, filled 800.1): the event is stamped at the END of the
    bar it was walked on, and that bar is ``bar_minutes`` long (idea_rows.bar_minutes: 5 minutes for a stock-option or My
    strategy idea, 15 for a stock). Only the bar's last minute was read, so a target reached early in a 5-minute bar found
    no bid at its level and took the first bid after the bar, far below. The whole bar is read now."""
    level, at = to_float(close_ev.get("price")), parse_aware(close_ev.get("at"))
    if tape is None or not symbol or level is None or at is None:
        return level, TOUCH_NO_QUOTE, "touch, no quote"
    key, sign = _sell_key(side), 1 if side == "BUY" else -1
    bids = [p for p in (to_float((q.get("leg") or {}).get(key))
                        for q in tape.quotes_between(symbol, at - timedelta(minutes=bar_minutes), at))
            if p is not None and p > 0]
    if not bids:
        return level, TOUCH_NO_QUOTE, "touch, no quote"
    if any(sign * (bid - level) >= 0 for bid in bids):
        return level, "TAPE_BID_TOUCH", None
    for quote in tape.quotes_between(symbol, at, at + timedelta(seconds=STOP_TAPE_WINDOW_S)):
        price = to_float((quote.get("leg") or {}).get(key))
        if price is not None and price > 0:
            recorded = parse_aware((quote.get("replay") or {}).get("recorded_at"))
            when = f" ({recorded.astimezone(IST):%H:%M:%S})" if recorded is not None else ""
            return price, "TAPE_BID_AFTER", f"no recorded bid reached the target in its bar: the first bid after it{when}"
    return level, TOUCH_NO_QUOTE, "touch, no quote"


def exit_fill(close_ev: dict | None, side: str, symbol: str | None, slip: dict | None, tape,
              bar_minutes: int = 1) -> dict:
    """T-3132: the ONE exit price of a closed idea on the recorded quotes: {price, basis, label}. Every screen and the paper
    ledger read this, so one trade has one exit. A stop on the tape, a target by its bid, any other exit at its candle.
    ``bar_minutes``: the length of the bar the closing event was walked on (T-3893)."""
    if close_ev is None:
        return {"price": None, "basis": None, "label": None}
    if slip and slip.get("basis") == "TAPE":
        return {"price": to_float(slip.get("fill")), "basis": "TAPE", "label": None}
    if str(close_ev.get("type") or "").startswith("TARGET"):
        price, basis, label = target_fill(close_ev, side, symbol, tape, bar_minutes)
        return {"price": price, "basis": basis, "label": label}
    return {"price": to_float(close_ev.get("price")), "basis": "CANDLE", "label": None}


def _minutes(a: datetime | None, b: datetime | None) -> float | None:
    return round((b - a).total_seconds() / 60, 1) if a is not None and b is not None else None


def trigger_timing(idea: dict, events: list[dict], plan_exit: time | None, plan_reason: str | None = None
                   ) -> tuple[dict | None, dict | None]:
    """T-860: (trigger_lag, minutes_to_plan_exit) of a staged idea; (None, None) for any other family.

    trigger_lag: underlying level cross -> IDEA -> ACTIVATED in minutes. The cross is the hold start the staged engine
    wrote in the WATCHLIST / IDEA reason ("... since 13:25 IST", the start of the 1-minute bar that began the hold
    beyond the level). minutes_to_plan_exit: from ACTIVATED to the session's plan exit (resolved by plan_exit_time
    through shared.session, never a literal). A missing event makes the field UNAVAILABLE with the reason."""
    if idea.get("family") not in STAGED_FAMILIES:
        return None, None
    idea_ev = next((e for e in events if e["type"] == "IDEA"), None)
    act_ev = next((e for e in events if e["type"] == "ACTIVATED"), None)
    idea_at = parse_aware(idea_ev["at"]) if idea_ev else None
    act_at = parse_aware(act_ev["at"]) if act_ev else None
    level = cross_at = None
    for event in (e for e in events if e["type"] in ("WATCHLIST", "IDEA")):
        for reason in (event.get("detail") or {}).get("reasons") or []:
            match = _SINCE.search(str(reason))
            if match and parse_aware(event["at"]) is not None:
                day = parse_aware(event["at"]).astimezone(IST).date()
                level = to_float(match.group(1).replace(",", ""))
                cross_at = datetime.combine(day, time(int(match.group(2)), int(match.group(3))), IST)
                break
        if cross_at is not None:
            break
    missing = []
    if cross_at is None:
        missing.append("no level-cross time recorded (an immediate 5-minute breakout entry has no WATCHLIST hold)"
                       if idea_ev is not None else "no WATCHLIST / IDEA event with the level-cross time")
    if idea_ev is None:
        missing.append("no IDEA event")
    if act_ev is None:
        missing.append("not ACTIVATED")
    lag = {"status": "OK" if not missing else "UNAVAILABLE", "reason": "; ".join(missing) or None,
           "level": level, "level_cross_at": cross_at.isoformat() if cross_at else None,
           "idea_at": idea_ev["at"] if idea_ev else None, "activated_at": act_ev["at"] if act_ev else None,
           "cross_to_idea_min": _minutes(cross_at, idea_at), "idea_to_activated_min": _minutes(idea_at, act_at),
           "cross_to_activated_min": _minutes(cross_at, act_at),
           "cross_basis": "staged engine reason: start of the 1-minute bar that began the hold beyond the level"}
    left = {"status": "UNAVAILABLE", "value": None, "plan_exit_ist": plan_exit.strftime("%H:%M") if plan_exit else None,
            "activated_at": act_ev["at"] if act_ev else None, "source": PLAN_EXIT_SOURCE, "reason": None}
    if act_at is None:
        left["reason"] = "not ACTIVATED"
    elif plan_exit is None:
        left["reason"] = plan_reason or "plan exit time not resolved"
    else:
        exit_at = datetime.combine(act_at.astimezone(IST).date(), plan_exit, IST)
        left.update(status="OK", value=_minutes(act_at, exit_at))
    return lag, left


def build_row(idea: dict, outcome_row: dict | None, store_mode: str, costs_cfg: dict | None,
              journal: dict | None = None, plan_exit: time | None = None, now: datetime | None = None,
              tape=None, plan_reason: str | None = None) -> dict:
    events = [e for e in idea.get("events") or [] if not e.get("void_reason")]
    entry_ev = entry_event(events)
    computed = compute_outcome(idea, events, ()) if entry_ev else None
    stored = outcome_row or {}
    first = stored.get("first_outcome") or "NONE"
    if first == "NONE" and computed:
        first = computed["first_outcome"]
    closed = bool(stored.get("closed")) or bool((computed or {}).get("closed")) or idea.get("status") in ("CLOSED", "EXPIRED")
    entered = entry_ev is not None
    label = classify(first, entered, closed)
    entry = to_float(stored.get("entry_price")) or to_float((computed or {}).get("entry_price")) or to_float(idea.get("entry"))
    stop = to_float(stored.get("initial_stop"))
    if stop is None:
        stop = to_float((computed or {}).get("initial_stop")) if computed else to_float(idea.get("stop"))
    targets = [t for t in (idea.get("targets") or []) if to_float(t) is not None]
    side = str(idea.get("side") or "BUY").upper()
    # T-335: R and rupees are never computed from incoherent initial levels (stored rows stay as evidence)
    issue = levels_issue(side, entry, stop, targets) if entered else None
    risk = abs(entry - stop) if entry is not None and stop is not None and issue is None else None
    first_ev = _exit_event(events, first, entry_ev["at"]) if entered else None   # first of T1 / stop / other exit
    close_ev = _closing_event(events, entry_ev["at"]) if entered else None       # how the idea actually ended
    exit_price = to_float(close_ev["price"]) if close_ev else None
    first_price = to_float(first_ev["price"]) if first_ev else None
    settled = entered and label != "OPEN"
    sign = 1 if side == "BUY" else -1

    def r_at(price):
        return round(sign * (price - entry) / risk, 3) if price is not None and entry is not None and risk else None

    r_multiple = r_at(exit_price) if settled else None
    # COUNTERFACTUAL (replay labeller policy): out at T1 if T1 traded first, otherwise the recorded exit
    cf_price = first_price if first == "T1" else exit_price
    cf_r = r_at(cf_price) if settled else None
    contract = idea.get("contract") or {}
    lot_size = contract.get("lot_size") or _first_detail(events, "lot_size")
    charge_symbol = contract.get("tradingsymbol") or idea.get("symbol")   # T-955: venue of the charges
    # T-3132 (finding 5): the same fills and the same one net as the paper ledger, on the session's cost base
    record = _record(journal, entry_ev)
    from ideas.paper_ledger import QUOTED_ENTRY, QUOTED_EXIT, entry_fill, lane_ask_entry
    from ideas.ideas.lifecycle import OVERNIGHT_GAP_ENTRY   # T-2802: the next open a multi-day last-bar card fills at
    gap_entry = (idea.get("exit_state") or {}).get(OVERNIGHT_GAP_ENTRY) if isinstance(idea.get("exit_state"), dict) else None
    filled, fill_basis, fill_at = entry_fill({"side": side, "journal": record, "entry": entry,
                                              "entry_at": entry_ev["at"] if entry_ev else None,
                                              "tradingsymbol": contract.get("tradingsymbol"), "kind": idea.get("kind"),
                                              "horizon": idea.get("horizon"), OVERNIGHT_GAP_ENTRY: gap_entry,
                                              "lane_ask": lane_ask_entry({"events": events})}, tape)
    in_quoted = fill_basis in QUOTED_ENTRY
    from ideas.ideas.idea_rows import bar_minutes   # T-3893: the bar the idea's events were walked on (1, 5 or 15 min)
    walked = bar_minutes(idea.get("family"), idea.get("kind"))
    slippage = (stop_slippage(close_ev, stop, entry, risk, side, lot_size, contract.get("tradingsymbol"), tape,
                              stored.get("mae_r"), walked) if settled else None)
    out_fill = (exit_fill(close_ev, side, contract.get("tradingsymbol"), slippage, tape, walked) if settled
                else exit_fill(None, side, None, None, None))
    at_in, at_out = entry_ev["at"] if entry_ev else None, close_ev["at"] if close_ev else None
    base = _session_base(at_in)

    def money_at(price, quoted=False, at=None):
        return _rupees(idea.get("kind"), filled, price, side, lot_size, costs_cfg, charge_symbol, base, in_quoted, quoted,
                       at_in, at)
    money = (money_at(out_fill["price"], out_fill["basis"] in QUOTED_EXIT, at_out)
             if settled and issue is None else dict(_NO_MONEY))
    cf_money = (money_at(cf_price, False, first_ev["at"] if first_ev else at_out)
                if settled and issue is None and cf_r is not None else dict(_NO_MONEY))
    exit_ev = first_ev
    # T-494 costs in R (05 §14.9): the 1-lot cost over the 1-lot risk
    one_r = risk * to_float(lot_size) if risk and to_float(lot_size) else None
    costs_r = round(money["costs_rupees_1_lot"] / one_r, 3) if money["costs_rupees_1_lot"] is not None and one_r else None
    carry = _carry(carry_state(events, entry_ev, close_ev, plan_exit, now or clk.now(IST)),
                   (journal or {}).get("marks") or {}, plan_exit, entry_ev, r_at, r_multiple, settled,
                   entered and issue is None, stop, side,
                   lambda price: money_at(price))
    merged = {**(computed or {}), **{k: v for k, v in stored.items() if v is not None}}
    code, why = _fail_reason(label, exit_ev, events, merged)
    gates = _json(stored.get("gates_json")) or {}
    backtest = _gate_verdict(gates.get("backtest_gate")) or _gate_verdict(_first_detail(events, "backtest_gate"))
    risk_gate = gates.get("risk_gate_at_entry")
    regime = _json(stored.get("regime_json"))
    regime = regime if isinstance(regime, dict) else None
    lag, left = trigger_timing(idea, events, plan_exit, plan_reason)
    return {
        "idea_id": idea.get("idea_id"), "symbol": idea.get("symbol"), "tradingsymbol": contract.get("tradingsymbol"),
        "strike": contract.get("strike"), "option_type": contract.get("option_type") or contract.get("instrument_type"),   # T-1062 links
        "expiry": contract.get("expiry"),   # T-3370 (c): the paper ledger settles an index option held into it
        "kind": idea.get("kind"), "side": side, "family": idea.get("family"), "horizon": idea.get("horizon"),
        OVERNIGHT_GAP_ENTRY: gap_entry,
        "provenance": provenance(idea, store_mode, stored), **refused_of(idea), "status": idea.get("status"),
        "triggered_at": idea.get("entry_at"), "entry_at": entry_ev["at"] if entry_ev else None,
        "entry": entry, "stop": stop, "targets": targets, "lot_size": to_float(lot_size),
        "levels_valid": issue is None, "levels_issue": issue,
        "outcome": label, "outcome_at": exit_ev["at"] if exit_ev else None,
        "minutes_to_outcome": to_float(merged.get("minutes_to_outcome")),
        # T-558: what actually happened (the idea's own exit) ...
        "exit_type": close_ev["type"] if close_ev else None, "exit_at": close_ev["at"] if close_ev else None,
        "exit_price": exit_price, "exit_reason": exit_reason(close_ev, r_multiple) if close_ev else None,
        "r_multiple": r_multiple, "mfe_r": to_float(stored.get("mfe_r")), "mae_r": to_float(stored.get("mae_r")),
        **money, "costs_r_1_lot": costs_r,
        "exit_efficiency": exit_efficiency(r_multiple, costs_r, stored.get("mfe_r")) if settled else None,
        # ... and, separately labelled, what booking the whole position at T1 would have paid
        "counterfactual_t1_exit_r": cf_r,
        "counterfactual_t1_exit_net_rupees_1_lot": cf_money["net_rupees_1_lot"],
        "counterfactual_label": COUNTERFACTUAL_T1_LABEL if cf_r is not None else None,
        # T-828: the family's rule version of the entry (outcome row, else the entry event; never pooled across versions)
        "rule_version": stored.get("rule_version") or (entry_ev or {}).get("rule_version") or rule_version.LEGACY,
        "regime": regime, "regime_label": regime_label(regime),
        "regime_native": (regime or {}).get("native"), "regime_confidence": (regime or {}).get("confidence"),
        "gates": {"backtest": backtest, "risk": risk_gate if isinstance(risk_gate, dict) else None},
        "failure_code": code, "failure_reason": why,
        "carry": carry, "journal": record,
        "entry_fill": {"price": filled, "basis": fill_basis, "quote_at": fill_at}, "exit_fill": out_fill,   # T-3132
        "stop_slippage": slippage,                                   # T-859 / T-3132: None unless closed by a stop
        "trigger_lag": lag, "minutes_to_plan_exit": left,            # T-860 (None unless a staged idea)
        # T-3975 (Day review table): what the idea did and when, and the one stop in force (level_check.stop_pair)
        "stages": [{"type": e.get("type"), "at": e.get("at"), "price": to_float(e.get("price"))} for e in events],
        "stop_pair": stop_pair(idea),
    }


def _bucket() -> dict:
    return {"entered": 0, "t1": 0, "stop_first": 0, "expired": 0, "open": 0, "net_rupees_1_lot": 0.0, "rupees_known": 0}


MIN_JUDGE_N = 20   # T-471 (04 §8): below this many decided ideas a bucket says "too few to judge", never a rate


def _hour_ist(at) -> str | None:
    try:
        moment = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        return None
    return f"{moment.astimezone(IST).hour:02d}:00"


def comparisons(live: list[dict]) -> dict:
    """T-471 (04 §8): entered live ideas compared by regime, backtest gate verdict and entry hour (IST). Each bucket
    has n (decided), T1-first, stop-first and a win rate only from MIN_JUDGE_N decided ideas. "Taken vs not" needs the
    user's own take/link per idea, which the session record does not hold yet (T-494): reported UNAVAILABLE."""
    keys = {"by_regime": lambda r: r.get("regime_label") or "UNKNOWN",
            "by_gate_verdict": lambda r: ((r.get("gates") or {}).get("backtest") or {}).get("verdict") or "NONE",
            "by_hour": lambda r: _hour_ist(r.get("entry_at")) or "UNKNOWN"}
    out: dict = {}
    for name, key in keys.items():
        buckets: dict[str, dict] = {}
        for row in live:
            if row["outcome"] in ("NOT_ENTERED", "OPEN"):
                continue
            b = buckets.setdefault(str(key(row)), {"n": 0, "t1": 0, "stop_first": 0, "expired": 0})
            b["n"] += 1
            b[{"T1_BEFORE_STOP": "t1", "STOP_FIRST": "stop_first", "EXPIRED": "expired"}[row["outcome"]]] += 1
        for b in buckets.values():
            _judge(b)
        out[name] = dict(sorted(buckets.items()))
    out["taken_vs_not"] = taken_vs_not(live)
    return out


def _judge(b: dict) -> dict:
    b["win_rate"] = round(b["t1"] / b["n"], 4) if b["n"] >= MIN_JUDGE_N else None
    b["note"] = None if b["n"] >= MIN_JUDGE_N else f"too few to judge (n={b['n']}, needs {MIN_JUDGE_N})"
    return b


_DECIDED_KEY = {"T1_BEFORE_STOP": "t1", "STOP_FIRST": "stop_first", "EXPIRED": "expired"}


def _hits(rows: list[dict]) -> dict:
    b = {"n": 0, "t1": 0, "stop_first": 0, "expired": 0}
    for row in rows:
        key = _DECIDED_KEY.get(row["outcome"])
        if key:
            b["n"] += 1
            b[key] += 1
    return _judge(b)


def taken_vs_not(live: list[dict]) -> dict:
    """T-494: decided live ideas split by the user's own take (idea-position link ENTERED / CLOSED against SKIPPED /
    LAPSED; T-861: else the SESSION_MATCH with the Tracker's personal positions). UNAVAILABLE while no decided idea
    has either."""
    taken = [r for r in live if (r.get("journal") or {}).get("taken") is True]
    skipped = [r for r in live if (r.get("journal") or {}).get("taken") is False]
    if not any(r["outcome"] in _DECIDED_KEY for r in taken + skipped):
        return {"status": "UNAVAILABLE",
                "reason": "no decided idea of this session has an idea-position link or a Trade Tracker position match"}
    return {"status": "OK", "taken": _hits(taken), "not_taken": _hits(skipped),
            "no_link": sum(1 for r in live if r["outcome"] in _DECIDED_KEY
                           and (r.get("journal") or {}).get("taken") is None)}


def carry_summary(live: list[dict]) -> dict:
    """T-494 (panel Q1): intraday vs carried hit rates, the share carried, the plan-exit result beside the horizon
    result, the gap-through-stop rate and the COUNTERFACTUAL carry by night type. Rates only from MIN_JUDGE_N."""
    scope = [r for r in live if r.get("horizon") in CARRY_SCOPE_HORIZONS and r["outcome"] != "NOT_ENTERED"
             and r.get("carry")]
    intraday = [r for r in scope if r["carry"]["carried_overnight"] is False]
    carried = [r for r in scope if r["carry"]["carried_overnight"] is True]
    known = len(intraday) + len(carried)
    gaps = [r for r in scope if r["carry"]["gap_through_stop"] is not None]
    n_gap = sum(1 for r in gaps if r["carry"]["gap_through_stop"])
    both = [r for r in scope if r["carry"]["plan_exit_r"] is not None and r["carry"]["horizon_r"] is not None]
    nights: dict[str, dict] = {}
    for row in scope:
        c = row["carry"]
        if c["night"] is None:
            continue
        b = nights.setdefault(c["night"], {"n": 0, "next_open_r": [], "next_plan_exit_r": [], "gap_through_stop": 0})
        b["n"] += 1
        for key in ("next_open_r", "next_plan_exit_r"):
            if c[f"counterfactual_{key}"] is not None:
                b[key].append(c[f"counterfactual_{key}"])
        b["gap_through_stop"] += 1 if c["gap_through_stop"] else 0
    for b in nights.values():
        for key in ("next_open_r", "next_plan_exit_r"):
            values = b.pop(key)
            b[key] = {"sum": round(sum(values), 3) if values else None, "n": len(values)}
    return {"scope": "entered live ideas with horizon " + " / ".join(CARRY_SCOPE_HORIZONS)
                     + " (positional FLASH / SHORT_TERM equity ideas excluded)",
            "entered": len(scope), "intraday": len(intraday), "carried_overnight": len(carried),
            "unknown": len(scope) - known, "share_carried": round(len(carried) / known, 4) if known else None,
            "intraday_hits": _hits(intraday), "carried_hits": _hits(carried),
            "open_at_plan_exit": sum(1 for r in scope if r["carry"]["open_at_plan_exit"]),
            "plan_exit_vs_horizon": {
                "n": len(both),
                "plan_exit_r_sum": round(sum(r["carry"]["plan_exit_r"] for r in both), 3) if both else None,
                "horizon_r_sum": round(sum(r["carry"]["horizon_r"] for r in both), 3) if both else None},
            "gap_through_stop": {"n": len(gaps), "gaps": n_gap,
                                 "rate": round(n_gap / len(gaps), 4) if len(gaps) >= MIN_JUDGE_N else None,
                                 "note": None if len(gaps) >= MIN_JUDGE_N
                                 else f"too few to judge (n={len(gaps)}, needs {MIN_JUDGE_N})"},
            "counterfactual_by_night": dict(sorted(nights.items())), "label": CARRY_LABEL}


def journal_summary(live: list[dict]) -> dict:
    """T-494 (05 §12, §14.14, §14.21, §11.3-4): overrides counted and listed with their outcomes, process notes and
    failure reasons from the fixed vocabulary counted, cards shown with a live quote, median minutes to a decision."""
    overrides = [r for r in live if (r.get("journal") or {}).get("override")]
    notes = [r["journal"]["process"] for r in live if (r.get("journal") or {}).get("process")]
    codes: dict[str, int] = {}
    for note in notes:
        if note.get("failure_code"):
            codes[note["failure_code"]] = codes.get(note["failure_code"], 0) + 1
    waits = sorted(r["journal"]["minutes_to_act"] for r in live
                   if to_float((r.get("journal") or {}).get("minutes_to_act")) is not None)
    median = None
    if waits:
        mid = len(waits) // 2
        median = waits[mid] if len(waits) % 2 else round((waits[mid - 1] + waits[mid]) / 2, 1)
    return {"overrides": {"count": len(overrides),
                          "items": [{"idea_id": r["idea_id"], "outcome": r["outcome"], "r_multiple": r["r_multiple"],
                                     "reason": r["journal"]["override_reason"]} for r in overrides]},
            "process": {"ideas_with_notes": len(notes),
                        "followed_plan": sum(1 for n in notes if n.get("followed_plan") is True),
                        "plan_not_followed": sum(1 for n in notes if n.get("followed_plan") is False),
                        "by_failure_code": dict(sorted(codes.items(), key=lambda kv: (-kv[1], kv[0])))},
            "shown_with_quote": sum(1 for r in live
                                    if ((r.get("journal") or {}).get("at_alert") or {}).get("bid") is not None),
            "median_minutes_to_act": median, "failure_vocabulary": list(idea_journal.FAILURE_CODES)}


EXIT_EFFICIENCY_MIN_BEST_R = 0.25   # T-849: below this best move the ratio is noise (stated, not tuned)
EXIT_EFFICIENCY_LABEL = "RESEARCH: exit efficiency (net R at the actual exit / best R the price path offered after entry)"


def exit_efficiency(r_multiple, costs_r, mfe_r) -> dict | None:
    """T-824 (05 §10.7): how much of the best move after entry the idea's own exit kept, after costs, for a closed
    idea. 1.0 = exited at the best point; 0 = gave it all back; negative = closed below entry after being in favour.
    None when the idea is not closed or MFE is unknown; not computable (with why) when it was never in favour.
    Research only: it never feeds a gate, a size or an alert."""
    r, best = to_float(r_multiple), to_float(mfe_r)
    if r is None or best is None:
        return None
    if best <= 0:
        return {"value": None, "net_r": None, "best_r": best, "label": EXIT_EFFICIENCY_LABEL,
                "reason": "never in favour after entry (best excursion <= 0 R): nothing to keep"}
    if best < EXIT_EFFICIENCY_MIN_BEST_R:
        # T-849 (live 16 Oct: -27.7 for a ~0.04 R best move): a tiny denominator makes the ratio meaningless
        return {"value": None, "net_r": None, "best_r": best, "label": EXIT_EFFICIENCY_LABEL,
                "reason": f"best excursion {best:.2f} R is under {EXIT_EFFICIENCY_MIN_BEST_R} R: too small to judge the exit"}
    net = r - (to_float(costs_r) or 0.0)
    return {"value": round(net / best, 3), "net_r": round(net, 3), "best_r": best, "label": EXIT_EFFICIENCY_LABEL,
            "reason": None if to_float(costs_r) is not None else "costs unknown: net R = gross R"}


def exit_efficiency_summary(live: list[dict]) -> dict:
    """Median exit efficiency of the closed live ideas; INSUFFICIENT SAMPLE below MIN_JUDGE_N (no number then)."""
    values = sorted(r["exit_efficiency"]["value"] for r in live
                    if isinstance(r.get("exit_efficiency"), dict) and to_float(r["exit_efficiency"].get("value")) is not None)
    n = len(values)
    if n < MIN_JUDGE_N:
        return {"median": None, "n": n, "label": EXIT_EFFICIENCY_LABEL,
                "state": f"INSUFFICIENT SAMPLE ({n} of {MIN_JUDGE_N} closed ideas needed)"}
    mid = n // 2
    median = values[mid] if n % 2 else (values[mid - 1] + values[mid]) / 2
    return {"median": round(median, 3), "n": n, "label": EXIT_EFFICIENCY_LABEL, "state": "OK"}


def stop_slippage_summary(live: list[dict]) -> dict:
    """T-859: per family, the stop exits' R and rupees beyond the planned stop, with n and the basis (TAPE, CANDLE or
    MIXED, with the count of each). Report only."""
    families: dict[str, dict] = {}
    for row in live:
        s = row.get("stop_slippage")
        if not s:
            continue
        b = families.setdefault(row.get("family") or "UNKNOWN", {"n": 0, "n_tape": 0, "n_candle": 0, "_r": [], "_rs": []})
        b["n"] += 1
        b["n_tape" if s["basis"] == "TAPE" else "n_candle"] += 1
        b["_r"].append(s["r_beyond_stop"])
        if s["rupees_beyond_stop_1_lot"] is not None:
            b["_rs"].append(s["rupees_beyond_stop_1_lot"])
    for b in families.values():
        r, rs = b.pop("_r"), b.pop("_rs")
        b["basis"] = "TAPE" if b["n_tape"] == b["n"] else "CANDLE" if b["n_candle"] == b["n"] else "MIXED"
        b["r_beyond_stop"] = {"sum": round(sum(r), 3), "mean": round(sum(r) / len(r), 3), "max": max(r)}   # T-3132: the mean
        b["rupees_beyond_stop_1_lot"] = {"sum": round(sum(rs), 2) if rs else None, "n": len(rs)}
    return {"by_family": dict(sorted(families.items())), "tape_window_s": STOP_TAPE_WINDOW_S,
            "label": STOP_SLIPPAGE_LABEL}


def _total(rows: list[dict], key: str) -> dict:
    values = [r[key] for r in rows if to_float(r.get(key)) is not None]
    return {"sum": round(sum(values), 3) if values else None, "n": len(values)}


def counterfactual_total(live: list[dict]) -> dict:
    """T-558: the policy "whole position out at T1 when T1 traded first, otherwise the recorded exit", over the live
    ideas whose counterfactual is known. COUNTERFACTUAL: shown beside the actual result, never added to it."""
    r = _total(live, "counterfactual_t1_exit_r")
    money = _total(live, "counterfactual_t1_exit_net_rupees_1_lot")
    return {"label": COUNTERFACTUAL_T1_LABEL, "r_sum": r["sum"], "n": r["n"],
            "net_rupees_1_lot": round(money["sum"], 2) if money["sum"] is not None else None, "rupees_known": money["n"]}


def summarise(rows: list[dict]) -> dict:
    live = [r for r in rows if r["provenance"] == LIVE]
    excluded: dict[str, int] = {}
    invalid_levels = sum(1 for r in live if r.get("levels_valid") is False)
    for row in rows:
        if row["provenance"] != LIVE:
            excluded[row["provenance"]] = excluded.get(row["provenance"], 0) + 1
    counts = {name: sum(r["outcome"] == name for r in live) for name in OUTCOMES}
    families: dict[str, dict] = {}
    versions: dict[str, dict] = {}
    reasons: dict[str, int] = {}
    net, known = 0.0, 0
    key_of = {"T1_BEFORE_STOP": "t1", "STOP_FIRST": "stop_first", "EXPIRED": "expired", "OPEN": "open"}
    for row in live:
        if row["outcome"] == "NOT_ENTERED":
            continue
        bucket = families.setdefault(row["family"] or "UNKNOWN", _bucket())
        # T-828: the same counts per family x rule version (a sample never pooled across versions)
        vbucket = versions.setdefault(row["family"] or "UNKNOWN", {}).setdefault(row.get("rule_version") or rule_version.LEGACY, _bucket())
        for b in (bucket, vbucket):
            b["entered"] += 1
            b[key_of[row["outcome"]]] += 1
            if row["net_rupees_1_lot"] is not None:
                b["net_rupees_1_lot"] = round(b["net_rupees_1_lot"] + row["net_rupees_1_lot"], 2)
                b["rupees_known"] += 1
        if row["net_rupees_1_lot"] is not None:
            net, known = net + row["net_rupees_1_lot"], known + 1
        if row["failure_code"]:
            reasons[row["failure_code"]] = reasons.get(row["failure_code"], 0) + 1
    decided = counts["T1_BEFORE_STOP"] + counts["STOP_FIRST"] + counts["EXPIRED"]
    return {"realised_r": _total(live, "r_multiple"), "counterfactual_t1_exit": counterfactual_total(live),
            "t1_then_trailed_at_cost": sum(1 for r in live if r["outcome"] == "T1_BEFORE_STOP"
                                           and str(r.get("exit_reason") or "").startswith("trailed at cost")),
            "counts": {**{k.lower(): v for k, v in counts.items()}, "triggered": len(live),
                       "entered": len(live) - counts["NOT_ENTERED"]},
            "decided": decided, "win_rate": round(counts["T1_BEFORE_STOP"] / decided, 4) if decided else None,
            "net_rupees_1_lot": round(net, 2) if known else None, "rupees_known": known,
            "by_family": dict(sorted(families.items())),
            "by_family_version": {f: dict(sorted(v.items())) for f, v in sorted(versions.items())},
            "by_reason": dict(sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))),
            "excluded_from_live": excluded, "levels_invalid": invalid_levels,
            "comparisons": comparisons(live),
            "costs_r": _total(live, "costs_r_1_lot"), "carry": carry_summary(live), "journal": journal_summary(live),
            "exit_efficiency": exit_efficiency_summary(live), "stop_slippage": stop_slippage_summary(live)}


def plan_exit_time(session: date | None = None) -> tuple[time | None, str | None]:
    """(plan exit, None) from early_exit.yaml, resolved for ``session`` (T-873: a schedule anchor differs by era), or
    (None, reason) when it cannot be read (carry then not measured)."""
    try:
        from ideas.ideas import early_exit
        ts = early_exit.load_config()["time_stop"]
        if session is not None and ts.get("last_exit_spec") is not None:
            return early_exit.last_exit_on(ts["last_exit_spec"], session), None
        return ts["last_exit"], None
    except Exception as exc:  # noqa: BLE001 - an unreadable policy file: the carry fields stay null, with the reason
        _log.warning("session_outcomes_plan_exit_unavailable error=%s", type(exc).__name__)
        return None, f"{PLAN_EXIT_SOURCE} not readable ({type(exc).__name__})"


# T-1194: one reader per set of tape files, kept while it is used. The old cache was keyed by each file's size and
# mtime, so a live tape (appended every few seconds) missed on every call and parsed the whole day again (22 Oct:
# ~440 MiB a copy, up to three copies). quote_tape.TapeReplay now keeps an index only and refresh() reads the appended
# bytes; a session's reader is replaced only when its file set changes (the second tape file appears).
TAPE_CACHE_MAX = 2   # today's session and one earlier one (the pre-market plan reads yesterday and today)
_TAPES: "OrderedDict[tuple[str, ...], object]" = OrderedDict()
_TAPES_LOCK = threading.Lock()


def clear_tape_cache() -> None:
    with _TAPES_LOCK:
        _TAPES.clear()


def _load_tape(files: tuple[str, ...]):
    """The cached reader of ``files`` (sorted paths), refreshed to the bytes on disk now."""
    from quote_tape import TapeReplay
    with _TAPES_LOCK:
        tape = _TAPES.get(files)
        if tape is None:
            folders = {str(Path(f).parent) for f in files}
            for key in [k for k in _TAPES if {str(Path(f).parent) for f in k} == folders]:
                del _TAPES[key]   # the same session with a different file set: the new reader replaces it
            tape = TapeReplay([Path(f) for f in files])   # the first read of the files, under the lock: one parse
            _TAPES[files] = tape
            while len(_TAPES) > TAPE_CACHE_MAX:
                _TAPES.popitem(last=False)
            return tape
        _TAPES.move_to_end(files)
    return tape.refresh()


def session_tape(session: date, roots=_UNSET) -> tuple[object | None, dict]:
    """T-859: the recorded quote tape of ``session`` (quote_tape files under MIA_QUOTE_TAPE_DIR, ``<root>/<YYYY-MM-DD>/``,
    or the given roots), read only, or (None, why). T-1602: a reader with no tape folder configured says so (23 Oct the
    jobs container lacked it and the reason read like a missing tape). T-1194: one cached reader per file set that reads only the
    lines appended since its last read (a live tape grows); it holds an index, not the quotes."""
    from quote_tape import TAPE_DIR_ENV, TAPE_FILES, tape_dir
    if roots is _UNSET:
        root = tape_dir()
        if root is None:
            return None, {"status": "UNAVAILABLE", "reason": f"no quote tape folder configured ({TAPE_DIR_ENV} is not set)",
                          "files": 0}
        roots = [str(root)]
    files, seen = [], set()
    for root in [r for r in roots or [] if r]:
        for name in TAPE_FILES:
            path = Path(root) / session.isoformat() / name
            try:
                stat = path.stat()
            except OSError:
                continue
            if path.resolve() not in seen and stat.st_size > 0:
                seen.add(path.resolve())
                files.append(str(path))
    if not files:
        return None, {"status": "UNAVAILABLE", "reason": "no quote tape for this session", "files": 0}
    try:
        tape = _load_tape(tuple(sorted(files)))
    except (OSError, ValueError) as exc:
        _log.warning("session_outcomes_tape_unavailable error=%s", type(exc).__name__)
        return None, {"status": "UNAVAILABLE", "reason": f"quote tape not readable ({type(exc).__name__})",
                      "files": len(files)}
    return tape, {"status": "OK", "reason": None, "files": len(files), "contracts": len(tape.symbols),
                  "bad_lines": tape.bad_lines}


def build(store, session: date | None = None, costs_cfg: dict | None = None, limit: int = 500,
          plan_exit=_UNSET, now: datetime | None = None, positions: list[dict] | None = None,
          positions_reason: str | None = None, tape_roots=_UNSET) -> dict:
    session = session or today_ist()
    iso = session.isoformat()
    ideas = store.ideas(session=iso, limit=max(1, min(int(limit), 2000)), events="full")
    outcome_rows = {r["idea_id"]: r for r in store.outcomes(iso)}
    plan_reason = None
    if plan_exit is _UNSET:
        plan_exit, plan_reason = plan_exit_time(session)
    # T-859: the tape is read only when an idea closed at its stop (most sessions' reads never touch it)
    if any(e.get("type") == "STOP_HIT" for i in ideas for e in i.get("events") or []):
        tape, tape_basis = session_tape(session, tape_roots)
    else:
        tape, tape_basis = None, {"status": "NOT_NEEDED", "reason": "no idea closed at its stop", "files": 0}
    # T-494: the journal lives in the idea database; a source without one (a fixture) says so and invents nothing
    has_journal = hasattr(store, "connect") and hasattr(store, "database_path")
    journals = (idea_journal.load(store, [i.get("idea_id") for i in ideas],
                                  [e.get("event_id") for i in ideas for e in i.get("events") or []])
                if has_journal else {})
    rows = [build_row(idea, outcome_rows.get(idea.get("idea_id")), store.mode, costs_cfg,
                      journals.get(idea.get("idea_id")), plan_exit, now, tape, plan_reason) for idea in ideas]
    # T-861: no card approved -> no recorded link; derive the take from the Tracker's personal positions (read model).
    # The Tracker lists today's positions only: another session would read every idea as "not taken", so no match.
    if positions is not None and session != (now.astimezone(IST).date() if now else today_ist()):
        positions, positions_reason = None, "the Trade Tracker lists today's positions only"
    derived = (personal_match.match(ideas, positions, session, nearby_strike.load_rule())   # T-3460: nearby strikes
               if positions is not None else {})
    for row in rows:
        jr = row["journal"]
        jr["personal_match"] = derived.get(row["idea_id"])
        jr["taken"] = personal_match.taken(jr.get("taken"), jr["personal_match"])
    rows.sort(key=lambda r: (str(r["entry_at"] or r["triggered_at"] or ""), str(r["idea_id"])))
    return {"schema": SCHEMA, "session": iso, "as_of": clk.now(IST).isoformat(), "mode": str(store.mode).upper(),
            "summary": summarise(rows), "items": rows, "note": NOTE,
            "journal_schema": idea_journal.SCHEMA if has_journal else None,
            "personal_match_basis": ({"status": "OK", "basis": personal_match.BASIS, "positions": len(positions)}
                                     if positions is not None else
                                     {"status": "UNAVAILABLE", "reason": positions_reason or "Trade Tracker positions not read"}),
            "carry_basis": {"plan_exit_ist": plan_exit.strftime("%H:%M") if plan_exit else None,
                            "source": PLAN_EXIT_SOURCE, "reason": plan_reason},
            "stop_slippage_basis": tape_basis,
            "costs_basis": "config/costs.yaml, fallback slippage" if costs_cfg is not None
            else "costs unavailable: no rupee figures"}
