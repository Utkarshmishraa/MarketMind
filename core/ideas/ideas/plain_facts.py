"""T-1359 (owner 22 Oct 2026): the plain-language facts block on every idea card (item["plain"]).

Owner: "Yes, build the plain-language layer: four traffic-light questions per card, a 'what happens next' line, rupees
not points, jargon behind Show details with ? explanations, short AI explanation, one colour language."

Pure: computed ONLY from fields the annotated card already carries (risk_gate checks, the backtest expectancy check,
item["liquidity"] / item["quote_display"], the levels in the payload, item["sizing"], item["reward_risk"], the stage
and status, the late / missed flags, hard_to_exit, payload backtest_hold). No read, no network, no clock of its own.

Not a score, rating or advice (D-008, D-009): four deterministic fact answers, each with the fact and the threshold it
was judged against (``basis``). Every threshold is the gate's own: a check's ``limit`` when the gate ran it, else the
same risk.yaml / ideas.yaml key the gate reads (``limits()``), never a second copy. A missing input is GREY
("Unknown: ..."), never a guessed colour. The colours are one language: GREEN fine, AMBER careful, RED against you.

The Desk list (GET /monitor?view=desk, router desk_row) carries the compact form (``compact``: short keys, no question
or basis; the questions are served once with the glossary); the detail and approval reads carry the full block. The
default /monitor and /inbox lists carry neither (the T-566 size budgets).
"""
from __future__ import annotations

import re
from datetime import datetime

from shared.contracts import money as fmt
from ideas.ideas import chase as chase_facts
from ideas.ideas.risk_gate import approval_quote_config, event_time
from shared.contracts.risk_rules import load_config
from shared.contracts.numeric import finite_number as _num

LABEL = "Facts in plain words - not advice"
GREEN, AMBER, RED, GREY = "GREEN", "AMBER", "RED", "GREY"
QUESTIONS = (
    ("made_money", "Has this kind of setup made money before?"),
    ("gain_vs_loss", "Is the possible gain bigger than the possible loss?"),
    ("exit_easily", "Can you get out easily?"),
    ("on_time", "Is it still on time?"),
)
ENDED_EVENTS = {"STOP_HIT": "stop hit", "TARGET_HIT": "target reached", "TIME_EXIT": "closed at the time limit",
                "CLOSED": "closed", "IDEA_EXPIRED": "the entry level was not reached",
                "IDEA_CANCELLED": "the setup failed before the entry", "IDEA_WITHDRAWN": "withdrawn"}
MISSED_EVENT, MISSED_KEY, LATE_KEY = "ENTRY_MISSED", "missed_entry", "late_detection"   # ideas/ideas/messages.py
WATCH_EVENTS = {"WATCHLIST", "APPROACHING"}
_WORDS_TARGET = {"T1": "first target", "T2": "second target", "T3": "third target"}


def limits(risk: dict | None = None, quote_cfg: dict | None = None) -> dict:
    """The gate's own thresholds: risk.yaml entry.min_risk_reward, entry.max_premium_chase_percent,
    idea_gate.min_backtest_trades / min_backtest_expectancy_rupees and ideas.yaml approval_quote.max_quote_age_seconds.
    The router passes the copies it already read for the gate; without them they are read from the same files."""
    if risk is None:
        risk = load_config()[0]
    if quote_cfg is None:
        quote_cfg = approval_quote_config()
    entry = risk.get("entry") if isinstance(risk.get("entry"), dict) else {}
    gate = risk.get("idea_gate") if isinstance(risk.get("idea_gate"), dict) else {}
    return {"min_rr": _num(entry.get("min_risk_reward")),
            "chase_pct": _num(entry.get("max_premium_chase_percent")),
            "quote_age_s": _num((quote_cfg or {}).get("max_quote_age_seconds")),
            "min_bt_trades": _num(gate.get("min_backtest_trades")),
            "min_bt_exp": _num(gate.get("min_backtest_expectancy_rupees"))}


# ── small helpers ────────────────────────────────────────────────────────────────────────────────────────────────────
def _hhmm(value) -> str | None:
    at = event_time(value)
    return at.strftime("%H:%M") if at else None


def _check(item: dict, name: str) -> dict | None:
    gate = item.get("risk_gate") if isinstance(item.get("risk_gate"), dict) else {}
    return next((c for c in gate.get("checks") or [] if isinstance(c, dict) and c.get("name") == name), None)


def _answer(qid: str, colour: str, text: str, basis: str) -> dict:
    return {"id": qid, "question": dict(QUESTIONS)[qid], "answer_text": text, "colour": colour, "basis": basis}


def _unknown(qid: str, short: str, why: str) -> dict:
    return _answer(qid, GREY, f"Unknown: {short}", f"unknown: {why}")


def _facts(item: dict) -> dict:
    """The card's own levels and stage (payload first, the gate's subject rules: a WATCHLIST has no entry)."""
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    detail = pay.get("detail") if isinstance(pay.get("detail"), dict) else {}
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    event = str(pay.get("event_type") or "").upper()
    option = item.get("category") == "OPTION_IDEA" or str(pay.get("kind") or "").upper() == "OPTION"
    targets = [_num(t) for t in detail.get("targets") or []] if isinstance(detail.get("targets"), list) else []
    side = "BUY" if option else str(pay.get("side") or "BUY").upper()
    return {"pay": pay, "detail": detail, "event": event, "option": option, "side": side,
            "entry": None if event in WATCH_EVENTS else _num(pay.get("price")), "stop": _num(detail.get("stop")),
            "targets": targets, "lot": _num(contract.get("lot_size")) if option else 1.0,
            "status": str(item.get("status") or "").upper(), "condition": detail.get("condition")}


def _live(item: dict, now: datetime | None, lim: dict) -> dict:
    """The live price the card already carries: the gate quote (item["liquidity"]) else the display quote. age_s from
    the quote's own stamp at ``now``; stale when older than the gate's max_quote_age_seconds or labelled STALE.
    T-2889 (live 5 Nov 09:46: 9 stock cards 'Unknown: no live price' and no chase fact while each row carried a live
    Kite equity_quote, e.g. PGIL 1367.9): a stock card's gate quote is item["equity_quote"] (liquidity.equity_quote,
    the quote the gate judged); this reader knew only the option quotes."""
    q = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else None
    source = "gate"
    if q is None or q.get("verdict") not in ("OK", "THIN"):
        eq = item.get("equity_quote") if isinstance(item.get("equity_quote"), dict) else None
        q = eq if eq is not None and _num(eq.get("ltp")) else None
    if q is None:
        q, source = (item.get("quote_display") if isinstance(item.get("quote_display"), dict) else None), "display"
    if not q:
        return {"price": None, "buy": None, "age_s": None, "stale": None, "why": "no live price on this card"}
    ltp, bid, ask = _num(q.get("ltp")), _num(q.get("bid")), _num(q.get("ask"))
    price = ltp if ltp and ltp > 0 else (round((bid + ask) / 2, 2) if bid and ask else None)
    age = _num(q.get("age_s"))
    if age is None and now is not None:
        stamp = event_time(q.get("as_of"))
        age = round(max(0.0, (now - stamp).total_seconds()), 1) if stamp else None
    limit = lim.get("quote_age_s")
    stale = (q.get("state") == "STALE") if source == "display" else None
    if age is not None and limit is not None:
        stale = bool(stale) or age > limit
    if price is None:
        return {"price": None, "buy": None, "age_s": age, "stale": stale,
                "why": q.get("reason") or "the live quote has no price"}
    return {"price": price, "buy": ask if ask and ask > 0 else price, "age_s": age, "stale": stale, "why": None}


def _ended(f: dict, item: dict) -> str | None:
    if f["event"] in ENDED_EVENTS:
        return ENDED_EVENTS[f["event"]]
    if f["status"] == "LAPSED":
        return "the card lapsed"
    return None


# ── the four questions ───────────────────────────────────────────────────────────────────────────────────────────────
def q_made_money(item: dict, lim: dict) -> dict:
    """Q1 from the gate's historical_expectancy check (the card's 'Backtest expectancy'): after costs, per lot."""
    c = _check(item, "historical_expectancy")
    min_n = lim.get("min_bt_trades")
    if c is None:
        hold = (item.get("payload") or {}).get("backtest_hold") if isinstance(item.get("payload"), dict) else None
        if isinstance(hold, dict) and hold:
            from ideas.ideas.backtest_gate import hold_plain_line, previous_build_hold
            why = str(hold.get("reason") or hold.get("code") or "held by the backtest check")
            # T-2121: a previous build's figure is not a result of the running code: amber, never red
            lost = "NEGATIVE" in str(hold.get("code") or "").upper() and not previous_build_hold(hold)
            return _answer("made_money", RED if lost else AMBER,
                           hold_plain_line(hold), f"backtest hold: {why}")
        return _unknown("made_money", "past results not read for this card",
                        "the backtest expectancy check did not run on this card")
    value = _num(c.get("value"))
    status = c.get("status")
    if status in ("PASS", "FAIL") and value is not None:
        m = re.search(r"(\d+) trades", str(c.get("reason") or ""))
        n = int(m.group(1)) if m else None
        trades = f" ({n} past trades)" if n is not None else ""
        threshold = _num(c.get("limit"))
        basis = (f"Backtest expectancy after costs {fmt.rupees(value)}/lot{trades}; below ₹0 red, above ₹0 green "
                 f"(gate minimum {fmt.rupees(threshold) if threshold is not None else 'not set'}; at least "
                 f"{min_n:g} trades needed)" if min_n is not None else
                 f"Backtest expectancy after costs {fmt.rupees(value)}/lot{trades}; below ₹0 red, above ₹0 green")
        if value < 0:
            return _answer("made_money", RED, f"No: lost {fmt.rupees(-value)} per lot on average{trades}", basis)
        if value > 0:
            return _answer("made_money", GREEN, f"Yes: made {fmt.rupees(value)} per lot on average{trades}", basis)
        return _answer("made_money", AMBER, f"Broke even on average{trades}", basis)
    if status == "UNAVAILABLE":
        n = _num(c.get("value")) if c.get("unit") == "trades" else None
        trades = f" ({n:g} past trades)" if n is not None else ""
        need = f"at least {min_n:g} past trades needed" if min_n is not None else "minimum trades not configured"
        return _answer("made_money", AMBER, f"Not tested enough yet{trades}",
                       f"{c.get('reason') or 'no backtest figure'}; {need}")
    return _unknown("made_money", "past results not checked here", str(c.get("reason") or "check not applicable"))


def q_gain_vs_loss(item: dict, f: dict, rupees: dict, lim: dict) -> dict:
    """Q2 from the card's own reward:risk check (risk.yaml entry.rr_basis, the gate's basis): >= minimum GREEN,
    1.0 up to the minimum AMBER, below 1 RED; the answer in rupees per lot.

    T-1503 / T-1522: a reader only. Without the gate's check it reads item["reward_risk"], which the router attaches on
    every path (the gate-error path included) from the one helper on the gate's basis; nothing is measured here."""
    c = _check(item, "risk_reward")
    gate_ran = bool(c and c.get("status") in ("PASS", "FAIL"))
    value = _num(c.get("value")) if gate_ran else _num(item.get("reward_risk"))
    used = str(item.get("rr_used") or "")
    why = (c or {}).get("reason") or ""
    entry, stop = f["entry"], f["stop"]
    if not gate_ran and entry is not None and stop is not None:
        # code review 23 Oct #6: the card's figure measures distances only; when the gate never checked the levels, a
        # stop or target on the wrong side of the entry for the card's side is UNKNOWN, never green
        sign = 1 if f["side"] == "BUY" else -1
        if sign * (entry - stop) <= 0 or any(t is not None and sign * (t - entry) <= 0 for t in f["targets"]):
            return _unknown("gain_vs_loss", "levels inconsistent",
                            f"the stop or a target is on the wrong side of the entry {entry:g} for a {f['side']} "
                            f"(stop {stop:g}, targets {', '.join(f'{t:g}' for t in f['targets'] if t is not None) or '-'})")
    if value is None and not why:
        why = "entry or stop missing on this card" if entry is None or stop is None else "no target on this card"
    limit = _num(c.get("limit")) if c and _num(c.get("limit")) is not None else lim.get("min_rr")
    if value is None:
        return _unknown("gain_vs_loss", "no entry, stop or target yet" if f["event"] in WATCH_EVENTS
                        else "levels missing", str(why or "entry, stop or targets missing on this card"))
    if limit is None:
        return _unknown("gain_vs_loss", "minimum not configured", "risk.yaml entry.min_risk_reward is not set")
    gain = rupees.get({"T1": "at_t1", "T2": "at_t2"}.get(used, "")) if used in ("T1", "T2") else None
    loss = rupees.get("at_stop")
    where = _WORDS_TARGET.get(used, "targets")
    if gain is not None and loss is not None:
        text = f"Risk {fmt.rupees(-loss)} to make {fmt.rupees(gain)} ({where})"
    else:
        text = f"Possible gain is {value:.2f} times the possible loss"
    colour = GREEN if value >= limit else AMBER if value >= 1.0 else RED
    if colour == GREEN:
        text = "Yes: " + text[0].lower() + text[1:]
    elif colour == RED:
        text = "No: " + text[0].lower() + text[1:]
    basis = (f"Reward:risk {value:.2f} to the {where} ({used or 'basis unknown'}); minimum {limit:g} green, "
             f"1.0 to {limit:g} amber, below 1.0 red")
    return _answer("gain_vs_loss", colour, text, basis)


def q_exit_easily(item: dict, f: dict) -> dict:
    """Q3 from the liquidity verdict of the card's live quote: OK GREEN, THIN AMBER (with lots traded), NO_QUOTE RED."""
    if not f["option"]:
        return _unknown("exit_easily", "checked only for options", "the liquidity check runs on option cards only")
    q = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else None
    if q is None:
        return _unknown("exit_easily", "checked when the entry card is open",
                        "the liquidity check runs only on an open option entry card")
    lim = q.get("limits") if isinstance(q.get("limits"), dict) else {}
    vol = _num(q.get("volume_lots"))

    def g(key):
        v = _num(lim.get(key))
        return "not set" if v is None else f"{v:,.0f}" if key != "max_spread_pct" else f"{v:g}%"
    limits_text = (f"limits: spread at most {g('max_spread_pct')}, day volume at least {g('min_volume_lots')} lots, "
                   f"open interest at least {g('min_oi_lots')} lots (risk.yaml option_quality)")
    if q.get("verdict") == "OK":
        text = f"Yes: {vol:,.0f} lots traded today" if vol is not None else "Yes: enough trading in this option"
        return _answer("exit_easily", GREEN, text, f"Liquidity OK; {limits_text}")
    if q.get("verdict") == "THIN":
        reasons = [str(r) for r in q.get("reasons") or []]
        if any(r.startswith("volume") for r in reasons) and vol is not None:
            text = f"Maybe hard: only {vol:,.0f} lots traded today"
        elif any(r.startswith("spread") for r in reasons):
            text = "Maybe hard: wide gap between buy and sell prices"
        else:
            text = "Maybe hard: few open contracts in this option"
        return _answer("exit_easily", AMBER, text, "Liquidity THIN: " + "; ".join(reasons or ["thin quote"])
                       + f"; {limits_text}")
    return _answer("exit_easily", RED, "No: no usable live price to check",
                   "Liquidity NO_QUOTE: " + "; ".join(str(r) for r in q.get("reasons") or ["no live quote"]))


def q_on_time(item: dict, f: dict, live: dict, lim: dict) -> dict:
    """Q4 from the live price against entry / stop / targets and its age: within the chase limit and fresh GREEN;
    chasing or LATE AMBER; past the stop or the far target, missed, expired or ended RED."""
    ended = _ended(f, item)
    if ended:
        return _answer("on_time", RED, "No: this idea has ended", f"ended: {ended}")
    if f["event"] == MISSED_EVENT or isinstance(f["detail"].get(MISSED_KEY), dict):
        return _answer("on_time", RED, "No: this entry was missed (seen too late)",
                       str((f["detail"].get(MISSED_KEY) or {}).get("message") or "missed entry"))
    if f["status"] in ("APPROVED", "REJECTED"):
        return _unknown("on_time", "already decided", f"the card is {f['status']}")
    late = f["detail"].get(LATE_KEY) if isinstance(f["detail"].get(LATE_KEY), dict) else None
    late_min = (_num(late.get("seconds")) or 0) / 60 if late else None
    chase_lim = _num((_check(item, "premium_chase") or {}).get("limit"))
    chase_lim = chase_lim if chase_lim is not None else lim.get("chase_pct")
    price, entry, stop = live["price"], f["entry"], f["stop"]
    if price is None:
        if late and late.get("price_past_entry"):   # T-2007: on time by the clock, but the price had run past the entry
            return _answer("on_time", AMBER, "Late: the price had already moved past the entry",
                           f"late detection: {late.get('reason')}; no live price on this card")
        if late:
            return _answer("on_time", AMBER, f"Late: this alert came {late_min:.0f} min after the move",
                           f"late detection: {late.get('reason')}; no live price on this card")
        return _unknown("on_time", "no live price", str(live["why"]))
    age = f"{live['age_s']:.0f}s old" if live["age_s"] is not None else "age unknown"
    age_lim = f"{lim['quote_age_s']:g}s" if lim.get("quote_age_s") is not None else "not configured"
    if live["stale"]:
        return _answer("on_time", AMBER, "Price is old; it may have moved", f"live price {fmt.rupee_price(price)} is {age} "
                       f"(fresh means at most {age_lim})")
    buy = f["side"] == "BUY"
    targets = [t for t in f["targets"] if t is not None]
    far = (f["targets"][1] if len(f["targets"]) > 1 and f["targets"][1] is not None else max(targets)) if targets \
        else None
    fresh = f"live price {fmt.rupee_price(price)} ({age}, fresh means at most {age_lim})"
    if stop is not None and (price <= stop if buy else price >= stop):
        return _answer("on_time", RED, "No: price is already past the stop", f"{fresh}; stop {fmt.rupee_price(stop)}")
    if far is not None and (price >= far if buy else price <= far):
        return _answer("on_time", RED, "No: price already reached the far target",
                       f"{fresh}; far target {fmt.rupee_price(far)}")
    if entry is None or entry <= 0:
        return _answer("on_time", GREEN, "Yes: still early, no entry level yet", f"{fresh}; a watch has no entry")
    chase = round(((live["buy"] - entry) / entry * 100) * (1 if buy else -1), 2)
    rule = (f"{fresh}; entry {fmt.rupee_price(entry)}; buy price {chase:+g}% from entry vs chase limit "
            f"+{chase_lim:g}% (risk.yaml entry.max_premium_chase_percent)" if chase_lim is not None else
            f"{fresh}; entry {fmt.rupee_price(entry)}; chase limit not configured")
    if chase_lim is not None and chase > chase_lim:
        return _answer("on_time", AMBER, f"Late: price is {chase:.0f}% past the entry level", rule)
    if late:
        return _answer("on_time", AMBER, f"Late: this alert came {late_min:.0f} min after the move",
                       f"{rule}; late detection: {late.get('reason')}")
    if chase_lim is None:
        return _unknown("on_time", "chase limit not configured", rule)
    if chase < 0:
        return _answer("on_time", GREEN, "Yes: price has not reached the entry level", rule)
    return _answer("on_time", GREEN, f"Yes: price is within {chase_lim:g}% of the entry", rule)


# ── what happens next ────────────────────────────────────────────────────────────────────────────────────────────────
def next_text(item: dict, f: dict, live: dict) -> str:
    """The stage in plain words, factual, never an instruction."""
    when = _hhmm(item.get("event_at")) or "an unknown time"
    decided = _hhmm(item.get("decided_at"))
    what = "option price" if f["option"] else "share price"
    ended = _ended(f, item)
    if f["event"] in ENDED_EVENTS:
        return f"Ended: {ended} at {when}."
    if f["event"] in ("STOP_TO_COST", "STOP_TRAILED"):
        return f"The stop was moved to {fmt.rupee_price(f['pay'].get('price'))} at {when}."
    if f["event"] == MISSED_EVENT or isinstance(f["detail"].get(MISSED_KEY), dict):
        return f"Missed: the entry level was reached at {when}; this is not an entry now."
    if f["status"] == "LAPSED":
        return f"This card lapsed{' at ' + decided if decided else ''}; it is no longer open."
    if f["status"] == "APPROVED":
        return f"Approved{' at ' + decided if decided else ''}; the Tracker follows it from here."
    if f["status"] == "REJECTED":
        return f"Rejected{' at ' + decided if decided else ''}; nothing more happens with it."
    if f["status"] == "HELD_BACKTEST":   # T-2000: watch only; the alert service raises no alert for it (alerts/facts.py)
        from ideas.ideas.backtest_gate import hold_plain_line
        return f"{hold_plain_line(f['pay'].get('backtest_hold'))}. Watch only: this idea raises no alert."
    price, stop, buy = live["price"], f["stop"], f["side"] == "BUY"
    if price is not None and stop is not None and (price <= stop if buy else price >= stop):
        return "The price is now below the stop; this idea no longer holds." if buy else \
            "The price is now above the stop; this idea no longer holds."
    if f["event"] == "WATCHLIST":
        return "Nothing to do yet. This is a watch; an entry level comes only if its conditions are met."
    if f["event"] == "APPROACHING":
        level = _num(f["detail"].get("level"))
        return ("Nothing to do yet. The stock is near its trigger level"
                + (f" {fmt.rupee_price(level)}." if level is not None else "."))
    entry = f["entry"]
    if entry is None:
        return "No next step is recorded for this card."
    waiting = price is not None and (price < entry if buy else price > entry)
    if f["event"] in ("IDEA", "NEW_IDEA") and f["condition"] != "at" and (price is None or waiting):
        return (f"Nothing to do yet. This becomes a trade only if the {what} "
                f"{'rises above' if buy else 'falls below'} {fmt.rupee_price(entry)}.")
    if f["event"] in ("IDEA", "NEW_IDEA") and f["condition"] != "at":
        return f"The {what} is now {'above' if buy else 'below'} the entry level {fmt.rupee_price(entry)}."
    if f["event"] in ("IDEA", "NEW_IDEA", "ACTIVATED"):
        return f"The entry level {fmt.rupee_price(entry)} was reached at {when}."
    return "No next step is recorded for this card."


# ── the block ────────────────────────────────────────────────────────────────────────────────────────────────────────
def rupees_block(item: dict, f: dict) -> dict:
    """Signed rupees per lot (option: premium x lot size; stock: per share) at the stop, T1 and T2, and the lots the
    cash allows (sizing.lots_that_fit_by_cash). None where an input is missing."""
    entry, lot = f["entry"], f["lot"]
    sign = 1 if f["side"] == "BUY" else -1

    def at(level):
        return None if entry is None or level is None or not lot else round((level - entry) * lot * sign, 2)
    targets = f["targets"] + [None, None]
    sizing = item.get("sizing") if isinstance(item.get("sizing"), dict) else {}
    cash = sizing.get("lots_that_fit_by_cash")
    return {"at_stop": at(f["stop"]), "at_t1": at(targets[0]), "at_t2": at(targets[1]),
            "lots_cash_allows": cash if isinstance(cash, int) and not isinstance(cash, bool) else None,
            "per": (f"1 lot ({lot:g} units)" if lot else "1 lot (lot size unknown)") if f["option"] else "1 share"}


def plain_block(item: dict, lim: dict | None = None, now: datetime | None = None) -> dict:
    """The full block (detail / approval reads): {questions:[{id, question, answer_text, colour, basis}], next_text,
    rupees:{at_stop, at_t1, at_t2, lots_cash_allows, per}, label}. Never raises: a failure gives four GREY answers
    with the reason."""
    lim = limits() if lim is None else lim
    try:
        f = _facts(item)
        live = _live(item, now, lim)
        rupees = rupees_block(item, f)
        questions = [q_made_money(item, lim), q_gain_vs_loss(item, f, rupees, lim), q_exit_easily(item, f),
                     q_on_time(item, f, live, lim)]
        nxt = next_text(item, f, live)
        chase = chase_block(item, f, live, lim)
    except Exception as exc:  # noqa: BLE001 - display only; never a guessed colour
        questions = [_unknown(qid, "could not be worked out", f"plain facts failed ({type(exc).__name__})")
                     for qid, _ in QUESTIONS]
        nxt, rupees = "No next step is recorded for this card.", {"at_stop": None, "at_t1": None, "at_t2": None,
                                                                  "lots_cash_allows": None, "per": None}
        chase = None
    return {"questions": questions, "next_text": nxt, "rupees": rupees, "label": LABEL, "chase": chase}


def chase_block(item: dict, f: dict, live: dict, lim: dict) -> dict | None:
    """T-1337: how far the live buy price is past the card's entry (rupees per lot, share of the way to T1, reward:risk
    from here), from the quote the card already carries with its age; a stale quote says so (no figure). Only on an
    open card with an entry level; a label, never a gate (ideas/chase.py)."""
    if f["entry"] is None or _ended(f, item) or f["status"] in ("APPROVED", "REJECTED", "LAPSED"):
        return None
    if f["event"] == MISSED_EVENT or isinstance(f["detail"].get(MISSED_KEY), dict):
        return None
    if live["buy"] is None:
        return None
    # an unknown quote age is never shown as fresh: it reads like a stale quote ("price age unknown")
    stale = bool(live["stale"]) or live["age_s"] is None
    return chase_facts.chase_fact(entry=f["entry"], stop=f["stop"], targets=f["targets"], price=live["buy"],
                                  lot=f["lot"], side=f["side"], basis="live buy price", age_s=live["age_s"],
                                  stale=stale, chase_limit_pct=lim.get("chase_pct"), min_rr=lim.get("min_rr"))


def compact(block: dict) -> dict:
    """The list form (GET /monitor?view=desk rows; the T-566 size budgets leave ~0.5 KB per card): the same answers
    with short keys, in QUESTIONS order. q = [[colour, answer_text] x 4], next = next_text, rs = [at_stop, at_t1, at_t2,
    lots_cash_allows] in whole rupees. The questions and label are served once with the glossary; basis is on the
    detail read."""
    r = block.get("rupees") or {}
    whole = [None if r.get(k) is None else round(r[k]) for k in ("at_stop", "at_t1", "at_t2")]
    return {"q": [[q["colour"], q["answer_text"]] for q in block.get("questions") or []],
            "next": block.get("next_text"), "rs": [*whole, r.get("lots_cash_allows")],
            "ch": chase_facts.compact(block.get("chase"))}


def _idea_row(item) -> bool:
    return isinstance(item, dict) and isinstance(item.get("payload"), dict) and bool(item["payload"].get("idea_id"))


def attach(items: list[dict], lim: dict | None, now: datetime | None) -> None:
    """item["plain"] (full block) on every idea row of a detail / approval read (router annotate_gate)."""
    for item in items or []:
        if _idea_row(item):
            item["plain"] = plain_block(item, lim, now)


def list_form(item: dict, lim: dict | None, now: datetime | None) -> dict | None:
    """The compact block for one desk list row (router desk_row); None for a row that is not an idea event."""
    return compact(plain_block(item, lim, now)) if _idea_row(item) else None
