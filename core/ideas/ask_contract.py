"""T-3045 Ask MarketMind about a contract (owner 6 Nov 2026: "IDFCFIRSTB26NOV77CE ... exit or hold for a day more?" got
every fact 'not available', because the contract's name was read as a share's name).

Pure: finding the contract in a question (the one parser, shared.contracts.kite_names, after a plain form such as
'IDFCFIRSTB 77 CE' is written as its tradingsymbol) and building the contract's parts of the facts card from what the
router read: the owner's own position (owner only: the router passes no row for anyone else), the contract's quote and
modelled figures (the one Black-Scholes, shared.contracts.option_facts), the events up to expiry, the plain arithmetic of
what must happen, and the known cost of each of the two paths (one more day, closing now). No AI, nothing is
recommended: these are figures, each with its basis. Every clock rule is shared.session.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Callable

import shared.session
from ideas.clock import IST
from ideas.ideas.positional_flags import results_facts
from shared.contracts import kite_names, option_facts

# Only the web server sets this (middleware.js, write-proxy-service): the asker is the owner (lib/owner-private.mjs). A
# request without it never reads the owner's position (fail closed).
OWNER_READ_HEADER = "x-marketmind-owner-read"
PRIVATE_LINE = "Your trades are private to the account owner."
ARITHMETIC_LABEL = "arithmetic from the figures on this card, before charges; not a forecast and not advice"
MODEL_LABEL = "MODELLED: Black-Scholes at the implied volatility solved from the last price, volatility held"
DECAY_BASIS = "calendar-day theta x calendar days to the next session, price and volatility unchanged (MODELLED)"
CLOSE_BASIS = "the price on the other side of the book now, for the whole quantity; a thin book may fill worse"

_WEEKLY_CODES = "123456789OND"   # kite_names' month codes, in month order
_WORD = re.compile(r"[A-Z0-9&_.:-]+")
_PLAIN = re.compile(
    r"(?<![A-Z0-9&_.-])(?P<root>[A-Z][A-Z0-9&-]{1,24})\s+"
    r"(?:(?P<day>\d{1,2})(?:ST|ND|RD|TH)\s+W\s+)?"
    rf"(?:(?P<mon>{'|'.join(kite_names.MONTHS)})\s+)?"
    r"(?:(?P<strike>\d+(?:\.\d+)?)\s*(?P<type>CE|PE)|FUT)(?![A-Z0-9])")
_BARE_STRIKE = re.compile(r"(?<![A-Z0-9&_.-])(?P<strike>\d+(?:\.\d+)?)\s*(?P<type>CE|PE)(?![A-Z0-9])")


def _contract_of(tradingsymbol: str, parsed: dict, *, month_assumed: bool = False) -> dict[str, Any] | None:
    expiry = None
    if parsed.get("day"):
        try:
            expiry = date(parsed["year"], parsed["month"], parsed["day"]).isoformat()
        except ValueError:
            return None
    underlying = parsed["underlying"]
    return {"tradingsymbol": tradingsymbol, "underlying": underlying, "style": parsed["style"],
            "kind": "FUTURE" if parsed["option_type"] == "FUT" else "OPTION", "strike": parsed["strike"],
            "option_type": parsed["option_type"], "expiry": expiry, "exchange": kite_names.option_exchange(underlying),
            "name": kite_names.kite_display_name(underlying, expiry, parsed["strike"], parsed["option_type"], tradingsymbol),
            "month_assumed": month_assumed}


def _written(root: str, today: date, *, mon: str | None, day: str | None, strike: str | None, kind: str) -> dict | None:
    """A plain form written as its tradingsymbol and read by the one parser. No month named: this month (a position
    or the quote settles it; ``month_assumed`` says so)."""
    month = kite_names.MONTHS.index(mon) + 1 if mon else today.month
    year = today.year + (1 if month < today.month else 0)
    head = f"{root}{year % 100:02d}"
    tail = "FUT" if kind == "FUT" else f"{kite_names.format_strike(strike)}{kind}"
    symbol = f"{head}{_WEEKLY_CODES[month - 1]}{int(day):02d}{tail}" if day else f"{head}{kite_names.MONTHS[month - 1]}{tail}"
    parsed = kite_names.parse_tradingsymbol(symbol, root)
    return _contract_of(symbol, parsed, month_assumed=not mon) if parsed else None


def find_contract(symbol: str | None, question: str | None, today: date,
                  known_root: Callable[[str], bool] = kite_names.is_index) -> dict[str, Any] | None:
    """The contract the question or the subject names, else None (a share, an index, or nothing). Upper or lower case.
    A tradingsymbol in the question comes first, then the subject's, then a plain form ('IDFCFIRSTB 77 CE',
    'NIFTY NOV 24800 PE', 'NIFTY 6th w NOV 24800 CE', 'NIFTY NOV FUT', or '77 CE' with the subject IDFCFIRSTB) whose name
    ``known_root`` knows, so that 'about 77 CE' is not read as a share called ABOUT."""
    text = str(question or "").upper()
    subject = str(symbol or "").strip().upper()
    for word in [*_WORD.findall(text), subject]:
        cleaned = word.rstrip(".:-")
        parsed = kite_names.parse_tradingsymbol(cleaned) if cleaned else None
        if parsed:
            found = _contract_of(cleaned.split(":", 1)[-1], parsed)
            if found:
                return found
    for m in _PLAIN.finditer(text):
        if known_root(m["root"]):
            found = _written(m["root"], today, mon=m["mon"], day=m["day"], strike=m["strike"], kind=m["type"] or "FUT")
            if found:
                return found
    if subject and (m := _BARE_STRIKE.search(text)):
        return _written(subject, today, mon=None, day=None, strike=m["strike"], kind=m["type"])
    return None


def next_month_symbol(contract: dict, today: date) -> str | None:
    """The same strike one month on, for a plain form whose assumed month has already expired."""
    if not contract.get("month_assumed"):
        return None
    found = _written(contract["underlying"], today, mon=kite_names.MONTHS[today.month % 12], day=None,
                     strike=None if contract["kind"] == "FUTURE" else contract["strike"],
                     kind=contract["option_type"])
    return found["tradingsymbol"] if found else None


def with_symbol(contract: dict, tradingsymbol: str) -> dict:
    parsed = kite_names.parse_tradingsymbol(tradingsymbol, contract["underlying"])
    return (_contract_of(tradingsymbol, parsed, month_assumed=True) or contract) if parsed else contract


def match_position(rows: list[dict] | None, contract: dict) -> dict | None:
    """The owner's open row of this contract. A plain form with no month matches on name, strike and type (nearest
    expiry first). Never guesses across different strikes."""
    opened = [r for r in rows or [] if isinstance(r, dict) and str(r.get("status") or "").upper() == "OPEN"
              and r.get("quantity")]
    exact = next((r for r in opened if str(r.get("tradingsymbol") or "").upper() == contract["tradingsymbol"]), None)
    if exact or not contract.get("month_assumed"):
        return exact
    same = [r for r in opened if str(r.get("underlying") or "").upper() == contract["underlying"]
            and str(r.get("option_type") or "").upper() == contract["option_type"]
            and (contract["strike"] is None or _real(r.get("strike")) and float(r["strike"]) == contract["strike"])]
    return min(same, key=lambda r: str(r.get("expiry") or "9999")) if same else None


def _real(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _round(v: Any, digits: int = 2) -> float | None:
    return round(float(v), digits) if _real(v) else None


def _clean(part: dict) -> dict:
    """A part without its empty fields: a gap is named once in ``not_read``, never as a row of nulls."""
    return {k: v for k, v in part.items() if v is not None}


def day_of(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def overlay_price(row: dict, prices: dict | None) -> dict:
    """The position row with the newest price of GET /api/trades/personal/prices (cheap, read every second by the UI)."""
    tick = next((p for p in (prices or {}).get("items") or [] if isinstance(p, dict) and p.get("id") == row.get("id")), None)
    if not tick or not _real(tick.get("ltp")):
        return row
    return {**row, "ltp": tick["ltp"], "price_at": tick.get("price_at") or row.get("price_at"),
            "price_label": tick.get("price_label"), "pnl": tick.get("pnl", row.get("pnl"))}


def position_part(row: dict | None, now: datetime) -> dict[str, Any]:
    """The owner's own position in plain facts (entry, quantity, price, P&L, stop and plan state, days held). The caller
    passes no row for anyone but the owner."""
    if not row:
        return {"available": True, "held": False, "note": "no open position of yours in this contract"}
    levels = row.get("levels") if isinstance(row.get("levels"), dict) else {}
    sources = row.get("level_sources") if isinstance(row.get("level_sources"), dict) else {}
    in_force, rule = sources.get("in_force") or {}, sources.get("mia") or {}
    hits = row.get("level_hits") if isinstance(row.get("level_hits"), dict) else {}
    hit = hits.get("stop") if isinstance(hits.get("stop"), dict) else None
    trailed = bool(rule.get("trailed"))
    avg, ltp, qty = row.get("avg_price"), row.get("ltp"), row.get("quantity")
    sign = -1 if str(row.get("side") or "").upper() == "SELL" else 1
    pct = _round((ltp - avg) / avg * 100 * sign) if _real(avg) and avg and _real(ltp) else row.get("pnl_pct")
    opened = row.get("opened_at")
    opened_day = None
    if isinstance(opened, str):
        try:
            opened_day = datetime.fromisoformat(opened.replace("Z", "+00:00")).astimezone(IST).date()
        except ValueError:
            opened_day = None
    today = now.astimezone(IST).date()
    carry = next((c.get("facts") for c in reversed(row.get("carry_outcomes") or [])
                  if isinstance(c, dict) and c.get("session") == today.isoformat()), None) or {}
    plan = row.get("user_plan") if isinstance(row.get("user_plan"), dict) else None
    verdict = row.get("verdict") if isinstance(row.get("verdict"), dict) else {}   # its headline's words stay on its own card
    plan_notes = [str(r.get("text"))[:160] for r in [*(verdict.get("rules_broken") or []), *(verdict.get("facts") or [])] if isinstance(r, dict) and r.get("text")]
    today_pnl = row.get("pnl_today") if _real(row.get("pnl_today")) else carry.get("pnl_today")
    source = levels.get("source") if isinstance(levels.get("source"), dict) else {}
    return _clean({
        "available": True, "held": True, "owner_only": True, "side": row.get("side"), "quantity": qty,
        "lots": row.get("lots"), "lot_size": row.get("lot_size"), "product": row.get("product"),
        "entry": avg, "last": ltp, "last_at": row.get("price_at"), "price_label": row.get("price_label"),
        "pnl_rupees": _round(row.get("pnl")), "pnl_pct": pct, "pnl_today_rupees": _round(today_pnl),
        "opened_at": opened,
        "sessions_held": shared.session.sessions_between(opened_day, today) if opened_day else None,
        "stop_in_force": in_force.get("stop", levels.get("current_stop")),
        "stop_source": in_force.get("label"), "stop_at_entry": rule.get("initial_stop"), "stop_trailed": trailed,
        "trailing_stop": levels.get("trailing_stop"),
        "stop_state": "traded through" if hit else "not touched",
        "stop_touched_at": (hit or {}).get("at"), "stop_touched_level": (hit or {}).get("level"),
        "price_when_stop_touched": (hit or {}).get("traded"),
        "targets": (levels.get("targets") or [])[:3] or None, "targets_reached": hits.get("targets_hit"),
        "loss_at_stop_rupees": _round((row.get("risk") or {}).get("rupees_to_stop")),
        "underlying_level_that_ends_the_plan": levels.get("underlying_invalidation"),
        "levels_from": source.get("text"), "your_plan": plan, "plan_notes": plan_notes or None,
        "broker_stop": (row.get("broker_gtt") or {}).get("status") if isinstance(row.get("broker_gtt"), dict) else None,
        "note": "your own position: facts only, MarketMind places no orders",
    })


def quote_fields(quote: dict | None) -> dict[str, Any]:
    q = quote if isinstance(quote, dict) else {}
    leg = q.get("leg") if isinstance(q.get("leg"), dict) else {}
    stream = q.get("stream") if isinstance(q.get("stream"), dict) else {}
    return {"last": leg.get("lastPrice"), "bid": leg.get("bidprice"), "ask": leg.get("askPrice"),
            "volume": leg.get("totalTradedVolume"), "oi": leg.get("openInterest"),
            "oi_change": leg.get("changeinOpenInterest"), "as_of": q.get("timestamp"), "source": q.get("source"),
            "label": stream.get("label"), "expiry": q.get("expiry"), "lot_size": q.get("lot_size")}


def greeks(*, spot: Any, strike: Any, side: Any, last: Any, expiry: date | None, now: datetime, cfg: dict,
           underlying: str | None, parity_spot: Any = None, future: Any = None) -> dict[str, Any]:
    """IV, delta and theta from the one Black-Scholes on the expiry's forward (T-3785: option_facts.option_forward:
    the parity value of a chain of this expiry, else its future, else the spot at the rate, labelled approximate);
    {} when any input is missing or the price has no solution. ``underlying`` (T-3597): the contract's underlying,
    for the index or the stock option expiry instant."""
    index = kite_names.option_is_index(underlying)
    if not (_real(spot) and spot > 0 and _real(strike) and _real(last) and last > 0 and side in ("CE", "PE") and expiry
            and index is not None):
        return {}
    years = option_facts.years_between(now, expiry, index=index)
    rate = cfg["model"]["risk_free_rate"]
    fwd = option_facts.option_forward(spot=float(spot), years=years, rate=rate, parity_spot=_num_or_none(parity_spot),
                                      future=_num_or_none(future)) if years > 0 else None
    vol = option_facts.implied_vol(float(last), fwd.underlying(float(spot)), float(strike), years, rate, side) if fwd else None
    if vol is None or not cfg["model"]["iv_min_pct"] <= vol * 100 <= cfg["model"]["iv_max_pct"]:
        return {}
    return {"iv_pct": round(vol * 100, 1), "vol": vol, "years": years, "rate": rate, "forward": fwd,
            "price_basis": fwd.label,
            "delta": round(fwd.delta(float(spot), float(strike), years, vol, side), 3),
            "theta": round(fwd.theta_per_day(float(spot), float(strike), years, vol, side), 3)}


def _num_or_none(value: Any) -> float | None:
    return float(value) if _real(value) and float(value) > 0 else None


def contract_part(contract: dict, quote: dict | None, quote_reason: str | None, row: dict | None, model: dict,
                  iv_history: dict | None, sessions_left: int | None, expiry: date | None) -> dict[str, Any]:
    q = quote_fields(quote)
    last = q["last"] if _real(q["last"]) else (row or {}).get("ltp")
    bid, ask = q["bid"], q["ask"]
    two_sided = _real(bid) and _real(ask) and bid > 0 and ask >= bid
    spread = round(ask - bid, 2) if two_sided else None
    mid = (ask + bid) / 2 if two_sided else None
    wanted = {"last price": last, "bid and ask": spread, "open interest": q["oi"], "change in open interest": q["oi_change"],
              "expiry date": expiry}
    if contract["kind"] == "OPTION":
        wanted.update({"implied volatility and decay": model.get("iv_pct"), "implied volatility history":
                       (iv_history or {}).get("percentile")})
    out = _clean({
        "available": True, "tradingsymbol": contract["tradingsymbol"], "name": contract.get("name"),
        "underlying": contract["underlying"], "exchange": contract.get("exchange"), "kind": contract["kind"],
        "strike": contract.get("strike"), "option_type": contract.get("option_type"),
        "expiry": expiry.isoformat() if expiry else None, "sessions_left": sessions_left,
        "lot_size": q["lot_size"] or (row or {}).get("lot_size"),
        "last": last, "last_at": q["as_of"] or (row or {}).get("price_at"),
        "price_source": q["source"] or ("your position's price" if _real(last) else None),
        "price_label": q["label"] or (row or {}).get("price_label"),
        "bid": bid if two_sided else None, "ask": ask if two_sided else None, "spread_points": spread,
        "spread_pct": round(spread / mid * 100, 2) if spread is not None and mid else None,
        "volume": q["volume"], "open_interest": q["oi"], "open_interest_change": q["oi_change"],
        "iv_pct": model.get("iv_pct"), "delta": model.get("delta"), "decay_points_per_day": model.get("theta"),
        "model_label": MODEL_LABEL if model else None, "price_basis": model.get("price_basis"),
        "iv_percentile": (iv_history or {}).get("percentile"), "iv_history_sessions": (iv_history or {}).get("sessions"),
        "iv_history_basis": (iv_history or {}).get("basis"),
        "month_note": f"no month named: read as {contract.get('name')}" if contract.get("month_assumed") else None,
    })
    not_read = [name for name, value in wanted.items() if value is None]
    if not_read:
        out["not_read"] = not_read
    if not _real(last) and quote_reason:
        out["quote_reason"] = str(quote_reason)[:160]
    return out


def events_part(check: dict | None, expiry: date | None) -> dict[str, Any]:
    """The event check of the option's window (ideas.ideas.event_check: today to the expiry): dated events, and whether
    results fall before expiry. Unknown stays unknown, never 'no event'."""
    if not isinstance(check, dict) or check.get("state") == "UNAVAILABLE":
        why = (check or {}).get("detail") if isinstance(check, dict) else None
        return {"available": False, "reason": f"not available: {why or 'the event check did not answer'}"}
    rows = [{"kind": e.get("kind"), "date": e.get("date"), "label": e.get("label")}
            for e in check.get("events") or [] if isinstance(e, dict)]
    results = [e for e in rows if e["kind"] == "RESULTS"]
    _flags, unknown = results_facts(check)   # the one rule: unreadable, stale or not covered is never "no results"
    out = _clean({"available": True, "up_to": expiry.isoformat() if expiry else None, "events": rows,
                  "results_before_expiry": bool(results) if results or not unknown else None,
                  "results_date": results[0]["date"] if results else None,
                  "source": "NSE event calendar, RBI schedule and the event calendar file"})
    if out.get("results_before_expiry") is None:
        out["not_read"] = ["the results date"]
    return out


def _level_for(price: Any, spot: Any, strike: Any, side: Any, model: dict) -> float | None:
    """The underlying level at which the option is worth ``price`` today, volatility held (MODELLED); by delta when the
    exact level has no solution."""
    if not _real(price) or not model:
        return None
    fwd = model.get("forward")
    level = option_facts.spot_for_price(float(price), float(strike), model["years"], model["vol"], model["rate"], side)
    level = fwd.level_of(level) if fwd is not None else level   # T-3785: back from the forward basis to the index
    if level is None and model.get("delta"):
        level = float(spot) + (float(price) - float(model["last"])) / model["delta"]
    return round(level, 2) if level is not None else None


def arithmetic_part(contract: dict, card: dict, position: dict, model: dict, spot: Any) -> dict[str, Any]:
    """What must happen, as plain arithmetic: the underlying at expiry for break-even and, for a held option, the
    underlying today for the stop and for the entry."""
    last, strike, side = card.get("last"), contract.get("strike"), contract.get("option_type")
    held = bool(position.get("held"))
    premium = position.get("entry") if held else last
    if not _real(premium):
        return {"available": False, "reason": "not available: no premium to work from"}
    out: dict[str, Any] = {"available": True, "label": ARITHMETIC_LABEL, "premium_used": premium,
                           "premium_basis": "your entry" if held else "the last price"}
    if contract["kind"] == "FUTURE":
        out["break_even_at_expiry"] = premium
    elif _real(strike):
        out["break_even_at_expiry"] = round(strike + premium if side == "CE" else strike - premium, 2)
    if _real(spot) and spot > 0 and _real(out.get("break_even_at_expiry")):
        move = out["break_even_at_expiry"] - spot
        out.update(underlying_now=spot, break_even_move=round(move, 2), break_even_move_pct=round(move / spot * 100, 2))
    if held and contract["kind"] == "OPTION" and model and _real(spot):
        withlast = {**model, "last": last}
        for name, price in (("stop", position.get("stop_in_force")), ("entry", position.get("entry"))):
            level = _level_for(price, spot, strike, side, withlast)
            if level is None:
                continue
            out[f"{name}_premium"] = price
            out[f"{name}_premium_gap"] = round(float(price) - float(last), 2)
            out[f"{name}_underlying_level"] = level
            out[f"{name}_underlying_move"] = round(level - spot, 2)
            out[f"{name}_underlying_move_pct"] = round((level - spot) / spot * 100, 2)
        out["today_basis"] = "levels today at the current implied volatility (MODELLED); " + str(model.get("price_basis"))
    return out


def paths_part(contract: dict, card: dict, position: dict, model: dict, expiry: date | None, now: datetime,
               cfg: dict, holidays: set[str] | None = None) -> dict[str, Any]:
    """The known cost of each path the owner weighs: time decay to the next session, and the spread (plus charges and the
    result for a held leg) of closing at the book's price now. Facts for both sides; nothing is chosen."""
    closed = option_facts.holidays() if holidays is None else holidays
    today = now.astimezone(IST).date()
    held = bool(position.get("held"))
    qty = position.get("quantity") if held else card.get("lot_size")
    selling = held and str(position.get("side") or "").upper() == "SELL"
    last, out = card.get("last"), {}
    if contract["kind"] == "OPTION" and model and _real(qty) and expiry and expiry > today:
        following = shared.session.next_session(today, closed)
        days = max(1, (min(following, expiry) - today).days)
        points = round(model["theta"] * days, 3)
        out["one_more_session"] = _clean({
            "next_session": following.isoformat(), "calendar_days": days, "decay_points": points,
            "decay_rupees": round(points * qty * (-1 if selling else 1), 2),
            "decay_pct_of_last": round(abs(points) / last * 100, 2) if _real(last) and last else None,
            "quantity_used": qty, "basis": DECAY_BASIS, "note": "price moves and overnight gaps are not in this figure"})
    side_price = card.get("ask") if selling else card.get("bid")
    if _real(side_price) and _real(qty) and _real(last):
        step = round(abs(float(last) - float(side_price)), 2)
        close = {"price": side_price, "cost_against_last_points": step, "cost_against_last_rupees": round(step * qty, 2),
                 "spread_pct": card.get("spread_pct"), "quantity_used": qty, "basis": CLOSE_BASIS}
        if held and _real(position.get("entry")):
            buy, sell = (side_price, position["entry"]) if selling else (position["entry"], side_price)
            charges = None
            if contract["kind"] == "OPTION":
                charges = option_facts.round_trip_costs(buy, sell, qty, cfg.get("costs") or {}, contract.get("exchange"),
                                                        contract["underlying"])
            gross = (sell - buy) * qty
            close.update(gross_result_rupees=round(gross, 2), charges_rupees=_round(charges),
                         net_result_rupees=round(gross - charges, 2) if charges is not None else None)
        out["closing_now"] = _clean(close)
    if not out:
        return {"available": False, "reason": "not available: no quote or model figures to work from"}
    out.update(available=True, label="known costs of each path, not a recommendation")
    return out


def market_note(now: datetime) -> dict[str, Any] | None:
    """Off-market: the card's figures are the last good values, each with its own time (shared.session). None in session."""
    since = shared.session.quiet_since(now)
    if since is None:
        return None
    at = since.astimezone(IST)
    return {"open": False, "closed_since": at.isoformat(timespec="minutes"),
            "note": f"market closed since {at.strftime('%d %b %H:%M')} IST: every figure is the last value, with its time"}
