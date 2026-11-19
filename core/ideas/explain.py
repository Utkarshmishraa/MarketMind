"""Evidence for ai's grounded explanation of a trade idea on the Orchestrator dashboard (T-178).

The Orchestrator gathers what the dashboard shows, compacts it and sends it to ai's `market/answer_question`
(ai_text.answer). ai answers only from this evidence and checks every figure against it. Advisory only:
nothing here changes a decision, the mode or the release gate.
"""
from __future__ import annotations

import json
import re
from typing import Any

MAX_CHARS = 9000
# Credential-looking keys are never sent; harmless keys that merely contain "session" are renamed so ai's
# credential filter (which must stay strict) does not reject the whole question.
_SECRET = re.compile(r"secret|passw|api[_-]?key|authorization|cookie|credential|private[_-]?key|bearer|access[_-]?token", re.I)
_KEEP = {"instrument_token", "exchange_token", "opened_session", "market_session"}


def clean(value: Any, depth: int = 0) -> Any:
    if depth > 6:
        return None
    if isinstance(value, dict):
        out = {}
        for k, v in list(value.items())[:30]:
            key = str(k)
            if key.lower() not in _KEEP and (_SECRET.search(key) or key.lower().endswith("token")):
                continue
            if "session" in key.lower() and key.lower() not in _KEEP:
                key = re.sub("session", "sess", key, flags=re.I)
            out[key] = clean(v, depth + 1)
        return out
    if isinstance(value, list):
        return [clean(v, depth + 1) for v in value[:15]]
    if isinstance(value, str):
        return value if len(value) <= 200 else value[:200] + "…"
    return value


def fit(evidence: dict[str, Any]) -> dict[str, Any]:
    """Drop the least important sections until the evidence fits ai's prompt budget."""
    evidence = clean(evidence)
    least_first = ["operations", "signals", "market", "inbox", "status", "risk_day", "review", "release",
                   "latest_decision", "idea"]
    for key in least_first:
        if len(json.dumps(evidence, default=str)) <= MAX_CHARS:
            break
        if key in evidence:
            evidence[key] = "(omitted to fit the model's input size)"
    return evidence


def compact_decision(d: dict[str, Any] | None) -> dict[str, Any] | None:
    if not d:
        return None
    risk = d.get("risk") or {}
    return {"decision_id": d.get("decision_id"), "time": d.get("created_at"), "instrument": d.get("instrument"),
            "decision": d.get("decision"), "direction": d.get("direction"),
            "regime": d.get("regime"), "data_confidence": d.get("data_confidence"),
            "independent_live_sources": d.get("independent_live_sources"),
            "blocks": [b for b in (risk.get("reasons") or risk.get("blocks") or []) if isinstance(b, str)][:14],
            "reasons": [r for r in (d.get("reasons") or []) if isinstance(r, str)][:6]}


# Review S4 (8 Oct 2026): what an event's price means. STOP_TRAILED's price is the bar close that triggered the trail;
# the new stop is detail.new_stop (206/206 live events differed), so it is sent as new_stop and the close as bar_close.
PRICE_MEANING = {"NEW_IDEA": "entry level", "IDEA": "entry level", "ACTIVATED": "entry level",
                 "WATCHLIST": "price when watch-listed", "APPROACHING": "price near the entry",
                 "TARGET_HIT": "target level reached", "STOP_HIT": "exit price at the stop (bar close if the exit "
                 "came from an invalidation)", "TRAILING_STOP_HIT": "exit price at the trailed stop",
                 "TIME_EXIT": "bar close at the time exit", "EXPIRY_EXIT": "bar close at the expiry exit",
                 "CONVERTED": "flash stop level", "IDEA_CANCELLED": "price when cancelled",
                 "IDEA_EXPIRED": "price when expired"}


def price_basis(idea: dict[str, Any]) -> str:
    return ("option premium (rupees per unit of the contract), not the underlying's price"
            if str(idea.get("kind") or "").upper() == "OPTION" else "stock price (Rs)")


def initial_stop(idea: dict[str, Any]) -> Any:
    """The stop in force at entry: the read-time annotation, else exit_state, else the first trail's previous stop,
    else (never trailed) the current stop."""
    if idea.get("initial_stop") is not None:
        return idea["initial_stop"]
    state = idea.get("exit_state") if isinstance(idea.get("exit_state"), dict) else {}
    if state.get("initial_stop") is not None:
        return state["initial_stop"]
    for e in idea.get("events") or []:
        if e.get("type") == "STOP_TRAILED" and (e.get("detail") or {}).get("previous_stop") is not None:
            return e["detail"]["previous_stop"]
    return idea.get("stop")


def idea_event(e: dict[str, Any]) -> dict[str, Any]:
    kind = str(e.get("type") or "")
    detail = e.get("detail") if isinstance(e.get("detail"), dict) else {}
    out: dict[str, Any] = {"type": kind, "at": e.get("at")}
    if kind == "STOP_TRAILED":
        out.update(new_stop=detail.get("new_stop"), previous_stop=detail.get("previous_stop"),
                   bar_close=e.get("price"), price_meaning="bar_close is the candle close that moved the stop; "
                   "the stop itself is new_stop")
    else:
        out.update(price=e.get("price"), price_meaning=PRICE_MEANING.get(
            "TARGET_HIT" if kind.startswith("TARGET_") else kind, "price recorded with the event"))
        if detail.get("new_stop") is not None:
            out["new_stop"] = detail["new_stop"]
    for key in ("return_pct", "flash_leg_return_pct", "targets_hit", "reason"):
        if detail.get(key) is not None:
            out[key] = detail[key]
    return out


def realised_legs(idea: dict[str, Any]) -> list[dict[str, Any]]:
    return [{k: leg.get(k) for k in ("horizon", "entry", "exit", "return_pct")}
            for leg in (idea.get("realised_legs") or [])[:6] if isinstance(leg, dict)]


def idea_direction(idea: dict[str, Any]) -> str | None:
    """T-1292 (live 22 Oct: the AI called a BUY PE 'a long-side idea'): the market view in words. Buying a put is
    bearish, buying a call bullish; a stock idea's side is its view. The bare side word stays out of AI evidence."""
    side = str(idea.get("side") or "").upper()
    contract = idea.get("contract") if isinstance(idea.get("contract"), dict) else {}
    kind = str(contract.get("option_type") or idea.get("option_type") or "").upper()
    if kind in ("PE", "CE"):
        bearish = (kind == "PE") == (side == "BUY")
        return ("bearish view (" if bearish else "bullish view (") + ("a put option" if kind == "PE" else "a call option") + ")"
    return {"BUY": "bullish view (stock)", "SELL": "bearish view (stock)"}.get(side)


ENTRY_EVENT_TYPES = frozenset({"ACTIVATED", "NEW_IDEA"})   # the events that mean the idea's entry fired


def idea_entered(idea: dict[str, Any]) -> bool:
    """True only when an entry event fired (ACTIVATED for staged ideas, NEW_IDEA for at-limit intraday ideas)."""
    return any(isinstance(e, dict) and str(e.get("type") or "").upper() in ENTRY_EVENT_TYPES for e in idea.get("events") or [])


# T-1292 / T-1355 (live 29 Oct 10:37: "The data is live" on a card with no live quote; "The idea has entered" on a card
# the Desk shows as "no entry yet"): the card's real state in plain fields the answer is checked against (ai
# trade_desk.card_state_check). quote: the option price state of liquidity.display_quote in words.
QUOTE_STATES = {"LIVE": "live", "LAST_TRADE": "last trade", "STALE": "stale", "UNAVAILABLE": "missing",
                "MARKET_CLOSED": "market closed", "NOT_AN_OPTION": "not an option"}


def quote_state(quote: dict[str, Any] | None) -> dict[str, Any]:
    """The option's price state now in plain fields: quote (live / last trade / stale / missing / market closed /
    not an option / not read), its age in seconds and one sentence saying what it means."""
    if not isinstance(quote, dict):
        return {"quote": "not read", "quote_age_s": None,
                "quote_words": "the option's price now was not read for this answer, so it is not known whether it is live"}
    state = QUOTE_STATES.get(str(quote.get("state") or "").upper(), "missing")
    age = quote.get("age_s")
    age = round(float(age)) if isinstance(age, (int, float)) and not isinstance(age, bool) else None
    why = str(quote.get("reason") or "").strip()
    words = {"live": "the option has a live quote" + (f" ({age} seconds old)" if age is not None else ""),
             "last trade": "the option's feed is connected and its last traded price stands (no trade since)",
             "stale": "the option's last quote is stale" + (f" ({age} seconds old)" if age is not None else ""),
             "missing": "no live quote for this option right now",
             "market closed": "the market is closed: the option's price is the last close, not live",
             "not an option": "a stock idea: no option quote applies"}[state]
    if why and state in ("stale", "missing"):
        words += f": {why}"
    prices = {k: quote.get(k) for k in ("bid", "ask", "ltp") if quote.get(k) is not None}
    # T-2671 (live 2 Nov, MAZDOCK 1760 CE: the explanation said "live, last price 40.95" while the card showed 49.8):
    # the premium carries the time the card's own read stamped it, so a figure is never stated without its as-of.
    as_of = quote_as_of(quote.get("as_of"))
    if prices and as_of:
        words += f"; its prices are as of {as_of}"
    return {"quote": state, "quote_age_s": age, "quote_words": words, **({"quote_prices": prices} if prices else {}),
            **({"quote_as_of": as_of} if as_of else {})}


def quote_as_of(stamp: Any) -> str | None:
    """An ISO quote timestamp as 'HH:MM:SS IST' (None when absent or unreadable)."""
    if not isinstance(stamp, str) or not stamp:
        return None
    from datetime import datetime
    from ideas.clock import IST
    try:
        at = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (at.astimezone(IST) if at.tzinfo else at).strftime("%H:%M:%S IST")


_FIGURE = re.compile(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])")


def quote_basis(state: dict[str, Any]) -> dict[str, Any]:
    """The card state an explanation was written from: its quote word and prices, and whether it read as entered."""
    return {"quote": state.get("quote"), "prices": dict(state.get("quote_prices") or {}),
            **({"entered": state["entered"]} if "entered" in state else {})}


def explanation_outdated(text: str, basis: dict[str, Any] | None, now: dict[str, Any]) -> str | None:
    """T-2671: why a cached explanation no longer matches the card (None: it still does). Explanations are cached per
    card for 20 minutes (T-1790, quote ticks excluded), so one written from an earlier quote is out of date once the
    card's quote state changed or a premium figure it states is no longer the card's price."""
    if not isinstance(basis, dict):
        return None
    if "entered" in basis and "entered" in now and basis["entered"] != now["entered"]:   # T-3920: the entry state moved
        return f"the card's entry state changed to {'entered' if now['entered'] else 'not entered'}"
    if basis.get("quote") != now.get("quote"):
        return f"the option's quote changed from {basis.get('quote')} to {now.get('quote')}"
    then, current = basis.get("prices") or {}, now.get("quote_prices") or {}
    stated = {float(m) for m in _FIGURE.findall(text or "")}
    for key, value in then.items():
        if isinstance(value, (int, float)) and any(abs(value - f) < 0.005 for f in stated) \
                and current.get(key) != value:
            return f"the answer states the option's {key} {value}, the card now shows {current.get(key)}"
    return None


def entry_now(idea: dict[str, Any], quote: dict[str, Any] | None) -> tuple[float, float, bool] | None:
    """(entry level, price now, reached) by the Desk's own trigger rule at the Desk's own price (the side's fill price
    of the card's quote: ideas.ideas.desk_action.fill_prices / entry_reached); None without an entry level or a price."""
    from ideas.ideas.desk_action import entry_reached, fill_prices
    from shared.contracts.numeric import finite_number
    entry = finite_number(idea.get("entry"))
    if not isinstance(quote, dict) or entry is None or entry <= 0:
        return None
    sign = -1 if str(idea.get("side") or "").upper() in ("SELL", "SHORT") else 1
    now = fill_prices(sign, quote)[0]
    return None if now is None or now <= 0 else (entry, now, entry_reached(sign, now, entry))


def card_state(idea: dict[str, Any], quote: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the Desk card shows: entered or not, and the quote state. T-3920 (live 17 Nov 2026: the note said "The
    entry level was reached, and the idea has entered" on a card whose Trade levels read "Not triggered yet (paper) ·
    entry 8.7 % away"): ``entered`` was the idea store's entry event alone, while the card judges the entry at the
    price now. Both read the one rule now (desk_action.entry_reached): an idea whose alert fired and whose price is
    back on the wrong side of its entry is not entered, said with both prices. With no price now the event decides,
    as it does for an idea that has closed (it has no card to take: its note describes what happened)."""
    fired = idea_entered(idea)
    at = entry_now(idea, quote) if fired and str(idea.get("status") or "").upper() != "CLOSED" else None
    if at is not None and not at[2]:
        entry, now, _ = at
        away = abs(entry - now) / now * 100   # the card's own figure ("entry 8.7 % away", desk_action.paper_block)
        return {"entered": False, "alert_fired": True,
                "entry": (f"not entered: the alert fired at the entry level {entry:,.2f}, the price now is {now:,.2f} "
                          f"({'under' if now < entry else 'over'} it, the entry {away:.1f} % away), so the entry is not "
                          "triggered now"),
                **quote_state(quote)}
    return {"entered": fired, "alert_fired": fired,
            "entry": ("entered: the entry level was reached" if fired
                      else "not entered: plan levels only, no entry yet (the entry level has not been reached)"),
            **quote_state(quote)}


def idea_evidence(idea: dict[str, Any], review: dict[str, Any], quote: dict[str, Any] | None = None) -> dict[str, Any]:
    slim = {k: idea.get(k) for k in ("idea_id", "symbol", "kind", "segment", "family", "horizon", "status",
                                     "opened_session", "entry_at", "entry", "targets", "targets_hit", "score",
                                     "reasons", "contract")}
    slim.update(price_basis=price_basis(idea), initial_stop=initial_stop(idea), current_stop=idea.get("stop"),
                stop_note="initial_stop = the stop at entry (the idea's risk); current_stop = the stop now, after "
                          "any trailing", realised_legs=realised_legs(idea),
                events=[idea_event(e) for e in (idea.get("events") or [])[-10:]])
    test = str(idea.get("mode") or review.get("mode") or "").upper() in ("TEST", "REPLAY") \
        or idea.get("provenance") == "REPLAYED_INTO_LIVE"
    # T-1355 (29 Oct): the old "LIVE (shadow: not traded by MarketMind)" was a trading-mode leftover that reached the
    # screen in the Desk AI note; data_mode now says live session versus replay only, in plain words.
    slim["data_mode"] = "REPLAY (historical test data, not live)" if test else "LIVE session"
    slim["direction"] = idea_direction(idea)
    # T-1355 (live 22 Oct, DRREDDY 3dfc16e5: WATCHLIST 12:16, IDEA 12:53, no entry): the AI read the first event's time
    # as 'time since entry'. Only an entry event makes an idea entered; otherwise the evidence says so in words.
    state = card_state(idea, quote)
    slim["entered"] = state["entered"]
    if not state["entered"]:
        slim["entry_at"] = (f"alert fired at {slim.get('entry_at')}; {state['entry']}" if state["alert_fired"]
                            else "not entered: the entry level has not been reached")
    slim["card_state"] = state
    slim["data_mode_note"] = ("data_mode only says live session versus historical replay; whether the option has a "
                              "live price now is card_state.quote, and whether the idea entered is card_state.entered")
    return fit({"note": "One trade idea and its computed review. MarketMind never places orders: its ideas are not "
                        "traded by the system. The user's own trades are in the Trade Tracker, not in this evidence.",
                "idea": slim, "review": review})


def dashboard_evidence(parts: dict[str, Any]) -> dict[str, Any]:
    parts = dict(parts)
    if isinstance(parts.get("latest_decision"), dict):
        parts["latest_decision"] = compact_decision(parts["latest_decision"])
    return fit({"note": "What the ideas service dashboard shows right now. MarketMind never places orders: its "
                "ideas and decisions are not traded by the system; the user's own trades are in the Trade Tracker.", **parts})
