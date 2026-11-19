"""Stage 2: a Strategy idea in plain words for a new trader (owner 14 Nov 2026). Pure.

``card(idea)`` -> {label, status, numbers, lines, risks, breakevens, sections}: the Desk row's label and status word, its
few numbers, its lines (legs, cost, max loss, max profit, breakevens, margin, fits budget, evidence; each under
``LINE_MAX`` characters: a longer one is wrapped onto the next line at a word, never cut with an ellipsis, owner 16 Nov
2026) and "what could go wrong" (the shape's own risk, a scheduled event before expiry, fills). T-3611 step 6: with an
event risk (shared.contracts.event_risk) its lines replace the plain event lines: each scheduled event with a modelled
gap, past same-type moves, linked news and what the market already moved. No codes, no ticket numbers.
T-4070 (owner 17 Nov 2026): ``sections`` is the card that explains itself, top to bottom: the name in market words, one
sentence on what it earns and loses on, why it was proposed now, the payoff at expiry (curve points, break-evens), the
legs, the money (cost or credit, max loss or "not capped", max profit, margin, share of today's room), what could go
wrong, the exit plan, the evidence and the basket hand-in. Never an order: the last line says so.
"""
from __future__ import annotations

from datetime import date, datetime

from shared.contracts import multileg_exits as mx
from shared.contracts import strategy_math as sm
from shared.contracts import structure_names as sn
from shared.contracts.money import group, rupee_price, rupees
from shared.session import IST
from ideas.ideas.strategy_ideas.propose import NO, YES

LINE_MAX = 99   # DISPLAY: the owner's line length on the Desk card (under 100 characters)
SHAPE_RISK = {
    "IRON_CONDOR": "If {u} ends outside the breakevens at expiry, you lose up to the max loss.",
    "BULL_PUT_CREDIT": "If {u} falls below the breakeven by expiry, you lose up to the max loss.",
    "BEAR_CALL_CREDIT": "If {u} rises above the breakeven by expiry, you lose up to the max loss.",
    "BULL_CALL_DEBIT": "If {u} does not rise past the breakeven by expiry, you lose what you paid.",
    "BEAR_PUT_DEBIT": "If {u} does not fall past the breakeven by expiry, you lose what you paid.",
    "LONG_STRADDLE": "If {u} stays still, time decay eats the premium; at worst you lose all you paid.",
}
_SIDE = {"BUY": "Buy", "SELL": "Sell"}


def _wrap(text: str) -> list[str]:
    """``text`` as lines of at most LINE_MAX characters, broken at a space (never cut, never an ellipsis)."""
    out, rest = [], " ".join(str(text).split())
    while len(rest) > LINE_MAX:
        at = rest.rfind(" ", 0, LINE_MAX + 1)
        at = at if at > 0 else LINE_MAX
        out.append(rest[:at])
        rest = rest[at:].lstrip()
    return [*out, rest] if rest else out


def _flat(lines) -> list[str]:
    return [part for line in lines for part in _wrap(line)]


def _day(iso: str | None) -> str:
    try:
        return date.fromisoformat(str(iso)[:10]).strftime("%d %b")
    except ValueError:
        return str(iso or "")


def _points(values) -> str:
    return " and ".join(group(round(v)) for v in values) if values else "none"


def name_of(idea: dict) -> str:
    return f"{idea['underlying']} {sn.name_of(sn.structure_of_template(idea['template']))}"


def leg_line(leg: dict) -> str:
    lots = leg["lots"]
    count = f"{int(lots)} lot{'s' if lots != 1 else ''}" if float(lots).is_integer() else f"{lots:g} lots"
    return (f"{_SIDE[leg['side']]} {count} {group(round(leg['strike']))} {leg['type']} at "
                f"{rupee_price(leg['price'])} (lot {leg['lot_size']})")


def fits_line(fits: dict) -> str:
    word = {YES: "Yes", NO: "No"}.get(fits.get("answer"), "Unknown")
    why = "; ".join(fits.get("why") or [])
    return (f"Fits your budget: {word}" + (f" ({why})" if why else "") + ". Advisory only.")


def margin_line(margin: dict) -> str:
    if margin.get("state") == "ok":
        return (f"Margin {rupees(margin.get('final'))} (Kite calculation; it is not the max loss)")
    return (f"Margin not read: {margin.get('reason') or 'no answer'}")


def event_lines(idea: dict) -> list[str]:
    risk = idea.get("event_risk") or {}
    if risk.get("state") == "ok":
        return [(line) for line in risk.get("lines") or []]
    ev = idea.get("events") or {}
    if ev.get("state") == "EVENT_IN_WINDOW":
        return [(f"Event before expiry: {e.get('label') or e.get('kind')} on {_day(e.get('date'))}; "
                     "it can move the index sharply.") for e in ev.get("events") or []][:2]
    if ev.get("state") == "NO_EVENT_FOUND":
        return []
    return [(f"Event check unavailable: {ev.get('detail') or 'not read'}")]


def stop_line(idea: dict) -> str | None:
    """The stop in words a person can check on the screen (owner 16 Nov 2026 night): a credit structure "Stop: received
    Rs X, exit if it costs Rs 2X to close", a debit one "Stop: paid Rs X, exit if it is worth Rs Y or less"; the loss
    named, capped by the max loss. None when the idea carries no exits (posted before they were attached)."""
    terms = mx.stop_terms(idea.get("exits"), idea.get("net"), idea.get("net_rupees"), idea.get("max_loss"))
    if terms is None:
        return None
    if terms["basis"] == mx.CREDIT_MULTIPLE:
        tail = f" (the max loss, {rupees(terms['loss'])})" if terms["capped"] else f" (a loss of {rupees(terms['loss'])})"
        return (f"Stop: received {rupees(terms['received'])}, exit if it costs {rupees(terms['exit_at'])} to close"
                    + tail)
    if terms["basis"] == mx.SHARE_OF_DEBIT:
        return (f"Stop: paid {rupees(terms['paid'])}, exit if it is worth {rupees(terms['exit_at'])} or less "
                    f"(a loss of {rupees(terms['loss'])})")
    return (f"Stop: exit at a loss of {rupees(terms['loss'])}")


STATUS = {"TAKEABLE": "Certified, takeable", "CERTIFIABLE": "Certifiable", "WAITS_FOR_HOLDOUT": "Paper record",
          "PAPER_RECORD": "Paper record", "APPROVAL_HELD": "Approval on hold", "FAILED_HOLDOUT": "Not certified"}


def status_of(idea: dict) -> str:
    """The row's status word from the family's certification state (backtest.multileg_certify)."""
    cert = idea.get("certification") or {}
    return "Certified, takeable" if idea.get("takeable") else STATUS.get(str(cert.get("state")), "Not certified")


def certification_lines(idea: dict) -> list[str]:
    """The certification state in words, then whether it is takeable (only with the owner's approval)."""
    cert = idea.get("certification") or {}
    said = [(f"Certification: {cert['words']}")] if cert.get("words") else []
    if cert.get("earliest_words") and not idea.get("takeable"):   # owner 16 Nov 2026 night: when it could be ready
        said.append((f"When: {cert['earliest_words']}"))
    if idea.get("takeable"):
        return [*said, "Takeable: certified on its paper record and approved by you. Never an order."]
    return [*said, "Not takeable yet: it needs a certified paper record and your approval. Never an order."]


def card(idea: dict) -> dict:
    """The Desk card of one attached Strategy idea (propose.attach)."""
    u = idea["underlying"]
    credit = idea["net"] == "CREDIT"
    cost = (f"You receive {rupees(idea['net_rupees'])} now (credit)" if credit
            else f"You pay {rupees(idea['net_rupees'])} now (debit)")
    lines = [(f"{_day(idea['expiry'])} expiry · {u} at {rupee_price(idea['spot'])}"),
             *[leg_line(leg) for leg in idea["legs"]], (cost), *[x for x in [stop_line(idea)] if x],
             (f"Max loss {rupees(idea['max_loss'], unknown='not capped')} · "
                  f"Max profit {rupees(idea['max_profit'], unknown='not capped')}"),
             (f"Breakevens at expiry: {_points(idea.get('breakevens'))}"),
             margin_line(idea.get("margin") or {}), fits_line(idea.get("fits") or {}),
             (f"Evidence: {idea['evidence']['words']}"), *certification_lines(idea)]
    risks = _flat([shape_risk(idea), *event_lines(idea),
                   "Prices are the live bid and ask now; fills can be worse in a fast market."])
    numbers = [{"name": "Credit" if credit else "Cost", "value": rupees(idea["net_rupees"])},
               {"name": "Max loss", "value": rupees(idea["max_loss"], unknown="not capped")}]
    return {"label": f"Strategy idea · {name_of(idea)}", "status": status_of(idea), "numbers": numbers,
            "lines": _flat(lines), "risks": risks, "breakevens": idea.get("breakevens") or [], "sections": sections(idea)}


def shape_risk(idea: dict) -> str:
    """What the structure's own shape risks, in a sentence: the researched six keep their wording; any other structure
    says its loss in words (not capped when it is not)."""
    u = idea["underlying"]
    if idea["template"] in SHAPE_RISK:
        return SHAPE_RISK[idea["template"]].format(u=u)
    capped = idea.get("max_loss") != sm.UNLIMITED and sn.STRUCTURES[sn.structure_of_template(idea["template"])][2] == sn.CAPPED
    return (f"If {u} ends against it at expiry you lose up to the max loss." if capped
            else f"The loss is not capped: if {u} moves hard against it you can lose far more than you put in.")


def _clock(iso) -> str | None:
    try:
        return datetime.fromisoformat(str(iso)).astimezone(IST).strftime("%H:%M:%S")
    except ValueError:
        return None


def _trend_words(trend) -> str:
    return {1: "up", -1: "down", 0: "unclear"}.get(trend, "not read")


def why_now(idea: dict) -> str:
    """The reading that proposed it, with its numbers and as-of time (no reading is invented: a field not held is not
    said)."""
    u, at = idea["underlying"], _clock(idea.get("priced_at"))
    kind = sn.STRUCTURES[sn.structure_of_template(idea["template"])][1]
    fit = {sn.NEUTRAL: "it suits a market that stays in a range", sn.BIG_MOVE: "it suits a market that moves a lot",
           sn.BULLISH: "it suits a rising market", sn.BEARISH: "it suits a falling market"}[kind]
    parts = [f"{u} {rupee_price(idea['spot'])}"]
    if idea.get("trend") is not None:
        parts.append(f"today's trend {_trend_words(idea['trend'])}")
    if idea.get("iv"):
        parts.append(f"at-the-money volatility {float(idea['iv']) * 100:.1f}%")
    return f"Proposed because {fit}. Read: {', '.join(parts)}" + (f", prices as of {at} IST." if at else ".")


def payoff_picture(idea: dict) -> dict | None:
    """The payoff at expiry for the chart: {spot (price now), points [{spot, pnl}], breakevens, max_profit, max_loss};
    None when the legs cannot be rebuilt (a figure not held is never drawn)."""
    try:
        expiry = date.fromisoformat(str(idea["expiry"])[:10])
        legs = [sm.Leg(l["type"], l["side"], float(l["price"]), int(l["lot_size"]), float(l["lots"]), float(l["strike"]), expiry)
                for l in idea["legs"]]
        points = sm.curve(legs, float(idea["spot"]))
    except (KeyError, TypeError, ValueError):
        return None
    return {"spot": idea["spot"], "points": [{"spot": round(p["spot"], 2), "pnl": round(p["pnl"], 2)} for p in points],
            "breakevens": idea.get("breakevens") or [], "max_profit": idea.get("max_profit"), "max_loss": idea.get("max_loss")}


def exit_plan(idea: dict) -> list[str]:
    """The exit plan in words: target, stop, the last day to hold. The stop is the rule the paper record applies."""
    ex = idea.get("exits") or {}
    out = []
    if ex.get("target_pct") is not None and (ex.get("target_of") == "DEBIT" or idea.get("max_profit") != sm.UNLIMITED):
        of = "the most it can earn" if ex.get("target_of") == "MAX_PROFIT" else "what you pay"
        out.append(f"Target: take it at {float(ex['target_pct']):g}% of {of}.")
    elif idea.get("max_profit") == sm.UNLIMITED:
        out.append("Target: none set, the profit is not capped; the stop and the time limit end it.")
    stop = stop_line(idea)
    if stop:
        out.append(stop)
    sessions = ex.get("time_stop_sessions")
    out.append(f"Last day to hold: {_day(idea['expiry'])} (expiry)." if not sessions else
               f"Time limit: {int(sessions)} sessions, or expiry on {_day(idea['expiry'])}, whichever is first.")
    return out


def sections(idea: dict) -> dict:
    """The card that explains itself (T-4070), numbers only from the idea; nothing is cut."""
    u, credit = idea["underlying"], idea.get("net") == "CREDIT"
    sid = sn.structure_of_template(idea["template"])
    fits, margin = idea.get("fits") or {}, idea.get("margin") or {}
    left = fits.get("room_left")
    loss = idea.get("max_loss")
    share = (round(float(loss) / float(left) * 100) if isinstance(loss, (int, float)) and isinstance(left, (int, float)) and left > 0
             else None)
    ev = idea.get("evidence") or {}
    return {
        "name": name_of(idea), "expiry": idea["expiry"], "label": "Strategy idea, not certified" if not idea.get("takeable")
        else "Strategy idea, certified", "structure": sid, "what_it_is": sn.STRUCTURES[sid][3],
        "earns_loses": sn.earns_loses(sid, underlying=u, expiry=idea["expiry"], breakevens=idea.get("breakevens"),
                                      max_loss=loss, max_profit=idea.get("max_profit")),
        "why_now": why_now(idea), "payoff": payoff_picture(idea),
        "legs": [{"side": _SIDE[l["side"]], "lots": l["lots"], "quantity": int(float(l["lots"]) * int(l["lot_size"])),
                  "strike": l["strike"], "type": l["type"], "price": l["price"], "quoted_at": _clock(l.get("quoted_at")),
                  "name": l.get("tradingsymbol")} for l in idea["legs"]],
        "money": {"net": "credit" if credit else "debit", "net_rupees": idea.get("net_rupees"),
                  "max_loss": loss if isinstance(loss, (int, float)) else "not capped",
                  "max_profit": idea.get("max_profit") if isinstance(idea.get("max_profit"), (int, float)) else "not capped",
                  "loss_capped": isinstance(loss, (int, float)),
                  "margin": margin.get("final") if margin.get("state") == "ok" else None,
                  "margin_note": None if margin.get("state") == "ok" else f"not read: {margin.get('reason') or 'no answer'}",
                  "share_of_room_pct": share, "fits": fits.get("answer")},
        "risks": _flat([shape_risk(idea), *event_lines(idea),
                        "Prices are the live bid and ask now; fills can be worse in a fast market."]),
        "exit_plan": _flat(exit_plan(idea)),
        "evidence": {"grade": ev.get("grade"), "words": ev.get("words"), "units": ev.get("units")},
        "never_an_order": "MarketMind never places an order: the basket is a saved plan for you to enter in Kite yourself.",
    }
