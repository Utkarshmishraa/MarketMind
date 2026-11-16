"""Stage 2: a Strategy idea in plain words for a new trader (owner 14 Nov 2026). Pure.

``card(idea)`` -> {label, status, numbers, lines, risks}: the Desk row's label and status word, its few numbers, its
lines (legs, cost, max loss, max profit, breakevens, margin, fits budget, evidence; each under ``LINE_MAX`` characters)
and "what could go wrong" (the shape's own risk, a scheduled event before expiry, fills). T-3611 step 6: with an event
risk (shared.contracts.event_risk) its lines replace the plain event lines: each scheduled event with a modelled gap,
past same-type moves, linked news and what the market already moved. No codes, no ticket numbers.
Never an order: the last line says so.
"""
from __future__ import annotations

from datetime import date

from shared.contracts import multileg_exits as mx
from shared.contracts.money import group, rupee_price, rupees
from ideas.ideas.strategy_ideas.propose import NO, YES

LINE_MAX = 99   # DISPLAY: the owner's line length on the Desk card (under 100 characters)
NAMES = {"IRON_CONDOR": "iron condor", "LONG_STRADDLE": "long straddle", "BULL_CALL_DEBIT": "bull call spread",
         "BEAR_PUT_DEBIT": "bear put spread", "BULL_PUT_CREDIT": "bull put spread", "BEAR_CALL_CREDIT": "bear call spread"}
SHAPE_RISK = {
    "IRON_CONDOR": "If {u} ends outside the breakevens at expiry, you lose up to the max loss.",
    "BULL_PUT_CREDIT": "If {u} falls below the breakeven by expiry, you lose up to the max loss.",
    "BEAR_CALL_CREDIT": "If {u} rises above the breakeven by expiry, you lose up to the max loss.",
    "BULL_CALL_DEBIT": "If {u} does not rise past the breakeven by expiry, you lose what you paid.",
    "BEAR_PUT_DEBIT": "If {u} does not fall past the breakeven by expiry, you lose what you paid.",
    "LONG_STRADDLE": "If {u} stays still, time decay eats the premium; at worst you lose all you paid.",
}
_SIDE = {"BUY": "Buy", "SELL": "Sell"}


def _cut(text: str) -> str:
    return text if len(text) <= LINE_MAX else text[:LINE_MAX - 1].rsplit(" ", 1)[0] + "…"


def _day(iso: str | None) -> str:
    try:
        return date.fromisoformat(str(iso)[:10]).strftime("%d %b")
    except ValueError:
        return str(iso or "")


def _points(values) -> str:
    return " and ".join(group(round(v)) for v in values) if values else "none"


def name_of(idea: dict) -> str:
    return f"{idea['underlying']} {NAMES.get(idea['template'], 'multi-leg setup')}"


def leg_line(leg: dict) -> str:
    lots = leg["lots"]
    count = f"{int(lots)} lot{'s' if lots != 1 else ''}" if float(lots).is_integer() else f"{lots:g} lots"
    return _cut(f"{_SIDE[leg['side']]} {count} {group(round(leg['strike']))} {leg['type']} at "
                f"{rupee_price(leg['price'])} (lot {leg['lot_size']})")


def fits_line(fits: dict) -> str:
    word = {YES: "Yes", NO: "No"}.get(fits.get("answer"), "Unknown")
    why = "; ".join(fits.get("why") or [])
    return _cut(f"Fits your budget: {word}" + (f" ({why})" if why else "") + ". Advisory only.")


def margin_line(margin: dict) -> str:
    if margin.get("state") == "ok":
        return _cut(f"Margin {rupees(margin.get('final'))} (Kite calculation; it is not the max loss)")
    return _cut(f"Margin not read: {margin.get('reason') or 'no answer'}")


def event_lines(idea: dict) -> list[str]:
    risk = idea.get("event_risk") or {}
    if risk.get("state") == "ok":
        return [_cut(line) for line in risk.get("lines") or []]
    ev = idea.get("events") or {}
    if ev.get("state") == "EVENT_IN_WINDOW":
        return [_cut(f"Event before expiry: {e.get('label') or e.get('kind')} on {_day(e.get('date'))}; "
                     "it can move the index sharply.") for e in ev.get("events") or []][:2]
    if ev.get("state") == "NO_EVENT_FOUND":
        return []
    return [_cut(f"Event check unavailable: {ev.get('detail') or 'not read'}")]


def stop_line(idea: dict) -> str | None:
    """The stop in words a person can check on the screen (owner 16 Nov 2026 night): a credit structure "Stop: received
    Rs X, exit if it costs Rs 2X to close", a debit one "Stop: paid Rs X, exit if it is worth Rs Y or less"; the loss
    named, capped by the max loss. None when the idea carries no exits (posted before they were attached)."""
    terms = mx.stop_terms(idea.get("exits"), idea.get("net"), idea.get("net_rupees"), idea.get("max_loss"))
    if terms is None:
        return None
    if terms["basis"] == mx.CREDIT_MULTIPLE:
        tail = f" (the max loss, {rupees(terms['loss'])})" if terms["capped"] else f" (a loss of {rupees(terms['loss'])})"
        return _cut(f"Stop: received {rupees(terms['received'])}, exit if it costs {rupees(terms['exit_at'])} to close"
                    + tail)
    if terms["basis"] == mx.SHARE_OF_DEBIT:
        return _cut(f"Stop: paid {rupees(terms['paid'])}, exit if it is worth {rupees(terms['exit_at'])} or less "
                    f"(a loss of {rupees(terms['loss'])})")
    return _cut(f"Stop: exit at a loss of {rupees(terms['loss'])}")


STATUS = {"TAKEABLE": "Certified, takeable", "CERTIFIABLE": "Certifiable", "WAITS_FOR_HOLDOUT": "Paper record",
          "PAPER_RECORD": "Paper record", "APPROVAL_HELD": "Approval on hold", "FAILED_HOLDOUT": "Not certified"}


def status_of(idea: dict) -> str:
    """The row's status word from the family's certification state (backtest.multileg_certify)."""
    cert = idea.get("certification") or {}
    return "Certified, takeable" if idea.get("takeable") else STATUS.get(str(cert.get("state")), "Not certified")


def certification_lines(idea: dict) -> list[str]:
    """The certification state in words, then whether it is takeable (only with the owner's approval)."""
    cert = idea.get("certification") or {}
    said = [_cut(f"Certification: {cert['words']}")] if cert.get("words") else []
    if cert.get("earliest_words") and not idea.get("takeable"):   # owner 16 Nov 2026 night: when it could be ready
        said.append(_cut(f"When: {cert['earliest_words']}"))
    if idea.get("takeable"):
        return [*said, "Takeable: certified on its paper record and approved by you. Never an order."]
    return [*said, "Not takeable yet: it needs a certified paper record and your approval. Never an order."]


def card(idea: dict) -> dict:
    """The Desk card of one attached Strategy idea (propose.attach)."""
    u = idea["underlying"]
    credit = idea["net"] == "CREDIT"
    cost = (f"You receive {rupees(idea['net_rupees'])} now (credit)" if credit
            else f"You pay {rupees(idea['net_rupees'])} now (debit)")
    lines = [_cut(f"{_day(idea['expiry'])} expiry · {u} at {rupee_price(idea['spot'])}"),
             *[leg_line(leg) for leg in idea["legs"]], _cut(cost), *[x for x in [stop_line(idea)] if x],
             _cut(f"Max loss {rupees(idea['max_loss'], unknown='not capped')} · "
                  f"Max profit {rupees(idea['max_profit'], unknown='not capped')}"),
             _cut(f"Breakevens at expiry: {_points(idea.get('breakevens'))}"),
             margin_line(idea.get("margin") or {}), fits_line(idea.get("fits") or {}),
             _cut(f"Evidence: {idea['evidence']['words']}"), *certification_lines(idea)]
    risks = [_cut(SHAPE_RISK.get(idea["template"], "You can lose up to the max loss.").format(u=u)), *event_lines(idea),
             "Prices are the live bid and ask now; fills can be worse in a fast market."]
    numbers = [{"name": "Credit" if credit else "Cost", "value": rupees(idea["net_rupees"])},
               {"name": "Max loss", "value": rupees(idea["max_loss"], unknown="not capped")}]
    return {"label": f"Strategy idea · {name_of(idea)}", "status": status_of(idea), "numbers": numbers,
            "lines": lines, "risks": risks, "breakevens": idea.get("breakevens") or []}
