"""T-3757 (first part): the check before you trade, for an option contract the owner is about to open.

Pure: every input is read by ideas/pretrade_router.py from what the app already holds (the contract's row of the Kite
instrument list in memory, its Kite quote through the one quote reader ideas/ideas/liquidity.py and its judgement
build_quote, today's Room against the owner's own daily-loss limit, the stored F&O ban list, the event check) and
passed in, with a fixed clock in tests. Each line carries its as-of time and source; a value that cannot be read says
"not read: <why>", never a guess.

T-4087 (next parts): five-level depth against the lots (market_data.depth_cost, T-3741), the volatility lines (the
contract's implied volatility on the expiry's forward, the at-the-money IV against the recorded sessions, the
market-implied move over the hold against your stop and target) and the owner's own advisory rules (ideas.guardrails over
the trades service's positions), each "not read: <why>" when its input is missing; and a record of what each check showed
(``record_row``) with the slippage of a later fill against the ask it showed (``slippage``).

Information only. It never says to take or skip a trade, recommends nothing, approves nothing and blocks nothing
(D-006: the share of the Room is a label, never a gate). MarketMind has no order code.
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime

from ideas.alerts.book_tape import depth_cost   # market-data's one pure depth walk, as the book tape (T-3741) reaches it
from shared.contracts import option_facts
from shared.contracts.kite_names import option_is_index
from shared.contracts.numeric import finite_number as _num

NOTICE = "Facts only. MarketMind gives no advice here and places no order."
SOURCE_LIST = "Kite instrument list (in memory)"
SOURCE_QUOTE = "Kite quote through market-data"
SOURCE_ROOM = "your own daily-loss limit and today's trades (Room today; advisory, never a block)"
SOURCE_BAN = "NSE F&O ban list (stored daily)"
SOURCE_EVENTS = "event check: NSE results, RBI policy and Budget dates"
SOURCE_DEPTH = "Kite five-level market depth through market-data"
SOURCE_VOL = "market-data option chain of the expiry (parity forward, at-the-money IV) and its recorded session IVs"
SOURCE_RULES = "your own advisory rules (core/config/guardrails.yaml) over your tracked trades"
MARKET_IMPLIED = "market-implied, not a forecast"
# NSE F&O ban period: only trades that reduce open positions are allowed (NSE circular SURV71090 section 5.3.1,
# https://nsearchives.nseindia.com/content/circulars/SURV71090.pdf, retrieved 29 Oct 2026; cited in ideas/ban_list.py)
BAN_WORDS = "in today's F&O ban period: the exchange allows only trades that reduce open positions"


def _line(key: str, label: str, text: str, *, as_of: str | None, source: str, values: dict | None = None) -> dict:
    return {"key": key, "label": label, "state": "READ", "text": text, "as_of": as_of, "source": source,
            "values": values or {}}


def _not_read(key: str, label: str, why: str, *, source: str, as_of: str | None = None) -> dict:
    return {"key": key, "label": label, "state": "NOT_READ", "text": f"not read: {why}", "as_of": as_of,
            "source": source, "values": {}}


def _rupees(value: float) -> str:
    return f"₹{value:,.2f}"


def _price(value: float) -> str:
    return f"₹{value:g}" if value == int(value) else f"₹{value:,.2f}"


def contract_label(row: dict) -> str:
    """'NIFTY 24 Nov 2026 25000 CE'."""
    when = date.fromisoformat(str(row["expiry"])[:10])
    return f"{row['underlying']} {when.day} {when.strftime('%b')} {when.year} {float(row['strike']):g} {row['option_type']}"


def _book(quote: dict | None) -> tuple[float | None, float | None]:
    if not isinstance(quote, dict):
        return None, None
    bid, ask = _num(quote.get("bid")), _num(quote.get("ask"))
    return bid, ask


def _quote_age_words(quote: dict, now: datetime, max_age_s: float | None) -> str:
    """'' for a quote within the live limit; otherwise how old it is, so a closed-market quote is never read as live."""
    stamp = quote.get("as_of")
    try:
        at = datetime.fromisoformat(str(stamp)) if stamp else None
    except ValueError:
        at = None
    if at is None or at.tzinfo is None or max_age_s is None:
        return ""
    age = (now - at).total_seconds()
    return "" if age <= max_age_s else " (last quote, not live)"


def spread_lines(row: dict, quote: dict | None, quote_reason: str | None, lots: int, now: datetime,
                 max_age_s: float | None) -> list[dict]:
    """Lines 1 and 2: the spread in ticks and as a share of the price, and the cost of crossing it in and out."""
    label_s, label_c = "Spread", "Cost of the spread, in and out"
    bid, ask = _book(quote)
    if bid is None or ask is None or bid <= 0 or ask < bid:
        why = quote_reason or "no two-sided bid and ask in the quote"
        return [_not_read("spread", label_s, why, source=SOURCE_QUOTE, as_of=(quote or {}).get("as_of")),
                _not_read("round_trip", label_c, why, source=SOURCE_QUOTE, as_of=(quote or {}).get("as_of"))]
    as_of, late = quote.get("as_of"), _quote_age_words(quote, now, max_age_s)
    spread = round(ask - bid, 4)
    pct = spread / ((ask + bid) / 2) * 100
    tick = _num(row.get("tick_size"))
    if tick and tick > 0:
        ticks = round(spread / tick)
        text = (f"{ticks} tick{'s' if ticks != 1 else ''} of {_price(tick)} ({_price(spread)}), {pct:.2f}% of the price; "
                f"bid {_price(bid)}, ask {_price(ask)}{late}")
    else:
        ticks = None
        text = (f"{_price(spread)}, {pct:.2f}% of the price; bid {_price(bid)}, ask {_price(ask)}{late}; ticks not read: "
                "the instrument list gives no tick size for this contract")
    lot = int(_num(row.get("lot_size")) or 0)
    lines = [_line("spread", label_s, text, as_of=as_of, source=f"{SOURCE_QUOTE}; tick size: {SOURCE_LIST}",
                   values={"bid": bid, "ask": ask, "spread": spread, "spread_ticks": ticks, "spread_pct": round(pct, 2),
                           "tick_size": tick})]
    if lot <= 0:
        lines.append(_not_read("round_trip", label_c, "the lot size is not in the instrument list", source=SOURCE_LIST))
        return lines
    qty = lots * lot
    cost = spread * qty
    lines.append(_line("round_trip", label_c,
                       f"{_rupees(cost)} for {lots} lot{'s' if lots != 1 else ''} ({qty:,} units) at this spread{late}; "
                       "brokerage, taxes and exchange fees are not counted here",
                       as_of=as_of, source=SOURCE_QUOTE, values={"rupees": round(cost, 2), "quantity": qty}))
    return lines


def risk_line(row: dict, quote: dict | None, stop: float | None, lots: int, room: dict | None,
              room_as_of: str | None) -> dict:
    """Line 3: the share of today's Room the stop distance would use (advisory, D-006: a label, never a gate)."""
    label = "Share of today's room"
    if stop is None:
        return _not_read("risk_share", label, "no stop price was given", source=SOURCE_ROOM)
    bid, ask = _book(quote)
    if bid is None or ask is None or bid <= 0 or ask < bid:
        return _not_read("risk_share", label, "no two-sided quote to measure the stop distance from",
                         source=SOURCE_QUOTE, as_of=(quote or {}).get("as_of"))
    lot = int(_num(row.get("lot_size")) or 0)
    if lot <= 0:
        return _not_read("risk_share", label, "the lot size is not in the instrument list", source=SOURCE_LIST)
    mid = (bid + ask) / 2
    distance = abs(mid - stop)
    if distance <= 0:
        return _not_read("risk_share", label, "the stop equals the middle of the quote, so there is no distance",
                         source=SOURCE_QUOTE, as_of=quote.get("as_of"))
    qty = lots * lot
    risk = distance * qty
    spread_share = (ask - bid) / distance * 100
    head = (f"a stop at {_price(stop)} is {_price(round(distance, 2))} from the middle of the quote: {_rupees(risk)} "
            f"for {lots} lot{'s' if lots != 1 else ''}; the spread is {spread_share:.0f}% of that distance")
    values = {"stop_distance": round(distance, 2), "risk_rupees": round(risk, 2),
              "spread_share_of_stop_pct": round(spread_share, 1)}
    room = room or {}
    left = _num(room.get("left"))
    if left is None:
        why = room.get("reason") or ("no daily-loss limit is set (System)" if room.get("state") == "NO_LIMIT"
                                     else "today's Room could not be read")
        return _line("risk_share", label, f"{head}; share of today's room not read: {why}", as_of=quote.get("as_of"),
                     source=f"{SOURCE_QUOTE}; {SOURCE_ROOM}", values=values)
    if left <= 0:
        text = f"{head}; today's room is used up ({_rupees(left)} left)"
    else:
        share = risk / left * 100
        values["share_of_room_pct"] = round(share, 1)
        text = f"{head}; that is {share:.0f}% of the {_rupees(left)} room left today"
    values["room_left"] = left
    return _line("risk_share", label, f"{text} (advisory)", as_of=room_as_of or quote.get("as_of"),
                 source=f"{SOURCE_QUOTE}; {SOURCE_ROOM}", values=values)


_VERDICT_WORDS = {"OK": "Within the app's liquidity limits", "THIN": "Thin"}


def liquidity_line(judged: dict | None, quote_reason: str | None) -> dict:
    """Line 4: the app's liquidity read of the contract (ideas/ideas/liquidity.py build_quote; its limits are risk.yaml
    option_quality, still UNVALIDATED, said in the line)."""
    label = "Liquidity"
    if not isinstance(judged, dict) or judged.get("verdict") not in _VERDICT_WORDS:
        why = "; ".join((judged or {}).get("reasons") or []) or quote_reason or "no live quote"
        return _not_read("liquidity", label, why, source=SOURCE_QUOTE, as_of=(judged or {}).get("as_of"))
    facts = []
    if judged.get("volume_lots") is not None:
        facts.append(f"{judged['volume_lots']:,.0f} lots traded today")
    if judged.get("oi_lots") is not None:
        facts.append(f"{judged['oi_lots']:,.0f} lots open")
    if judged.get("minutes_since_last_trade") is not None:
        facts.append(f"last trade {judged['minutes_since_last_trade']:g} min before the quote")
    head = _VERDICT_WORDS[judged["verdict"]]
    if judged["verdict"] == "THIN" and judged.get("reasons"):
        head += ": " + "; ".join(judged["reasons"])
    text = head + (" · " + ", ".join(facts) if facts else "") + " (limits not yet checked against past fills)"
    return _line("liquidity", label, text, as_of=judged.get("as_of"), source=f"{SOURCE_QUOTE}; core/config/risk.yaml "
                 "option_quality", values={"verdict": judged["verdict"], "volume_lots": judged.get("volume_lots"),
                                           "oi_lots": judged.get("oi_lots")})


def expiry_line(row: dict, today: date, as_of: str) -> dict:
    """Line 5: days to expiry and what that means for time value, in words only (the daily decay is not measured here)."""
    label = "Time to expiry"
    try:
        expiry = date.fromisoformat(str(row.get("expiry"))[:10])
    except ValueError:
        return _not_read("expiry", label, "the instrument list gives no expiry date", source=SOURCE_LIST)
    days = (expiry - today).days
    when = f"{expiry.strftime('%a')} {expiry.day} {expiry.strftime('%b %Y')}"
    if days <= 0:
        text = f"expires today ({when}): whatever time value is left is gone at the close"
    else:
        text = (f"expires {when}, in {days} calendar day{'s' if days != 1 else ''}: an option's time value shrinks as "
                "expiry nears and is gone at expiry")
    text += "; how much it loses a day is not measured here"
    return _line("expiry", label, text, as_of=as_of, source=SOURCE_LIST, values={"days": days, "expiry": expiry.isoformat()})


def ban_line(underlying: str, ban: dict | None, ban_reason: str | None, today: date) -> dict:
    """Line 6a: whether the underlying is in today's F&O ban period (the stored NSE list)."""
    label = "F&O ban list"
    if not isinstance(ban, dict):
        return _not_read("ban", label, ban_reason or f"no F&O ban list is stored for {today.isoformat()}",
                         source=SOURCE_BAN)
    names = {str(n).upper() for n in ban.get("names") or []}
    as_of = ban.get("fetched_at") or ban.get("loaded_at")
    if underlying.upper() in names:
        return _line("ban", label, f"{underlying} is {BAN_WORDS}", as_of=as_of, source=SOURCE_BAN,
                     values={"banned": True})
    return _line("ban", label, f"{underlying} is not on today's list", as_of=as_of, source=SOURCE_BAN,
                 values={"banned": False})


def events_line(underlying: str, events: dict | None, today: date, as_of: str) -> dict:
    """Line 6b: an event today for the underlying, and the events before the contract's expiry (ideas event check)."""
    label = "Events"
    if not isinstance(events, dict) or events.get("state") not in ("EVENT_IN_WINDOW", "NO_EVENT_FOUND"):
        return _not_read("events", label, (events or {}).get("detail") or "the event check could not be read",
                         source=SOURCE_EVENTS)
    listed = [e for e in events.get("events") or [] if isinstance(e, dict)]
    on_today = [e["label"] for e in listed if str(e.get("date"))[:10] == today.isoformat()]
    later = [f"{e['label']} on {e['date']}" for e in listed if str(e.get("date"))[:10] > today.isoformat()]
    head = (f"today: {'; '.join(on_today)}" if on_today
            else f"no results, RBI policy or Budget day for {underlying} today")
    tail = f"; before expiry: {'; '.join(later)}" if later else "; none listed before expiry"
    missing = events.get("unavailable") or []
    if missing:
        tail += " (not read: " + "; ".join(missing) + ")"
    return _line("events", label, head + tail, as_of=as_of, source=SOURCE_EVENTS,
                 values={"today": on_today, "before_expiry": later})


def depth_line(row: dict, depth: dict | None, lots: int, reason: str | None = None, as_of: str | None = None) -> dict:
    """The five-level book against the order: buying walks the asks, selling the same quantity back walks the bids
    (market_data.depth_cost.walk). Says when the five levels hold less than the order and how many lots they do hold
    (a size cap by depth, advisory: never a block). Kite gives five levels only; nothing beyond them is guessed."""
    label = "Depth against your lots"
    lot = int(_num(row.get("lot_size")) or 0)
    if lot <= 0:
        return _not_read("depth", label, "the lot size is not in the instrument list", source=SOURCE_LIST)
    if not isinstance(depth, dict) or not (depth.get("buy") or depth.get("sell")):
        return _not_read("depth", label, reason or "this quote carries no five-level depth (a streamed quote holds the "
                         "top of the book only)", source=SOURCE_DEPTH, as_of=as_of)
    qty = lots * lot
    tick = _num(row.get("tick_size"))
    tick = tick if tick and tick > 0 else None
    buy, sell = depth_cost.walk(depth, "BUY", qty, tick), depth_cost.walk(depth, "SELL", qty, tick)
    if buy["status"] == depth_cost.NO_BOOK:
        return _not_read("depth", label, "no asks are on the book", source=SOURCE_DEPTH, as_of=as_of)
    held_lots = math.floor(sum(q for _, q, _ in depth_cost.book_sides(depth)[1]) / lot)

    def walked(w: dict, word: str) -> str:
        if w["status"] == depth_cost.NO_BOOK:
            return f"{word}: nothing on the book"
        text = (f"{word} {qty:,} units takes {w['levels_used']} of {w['levels_available']} levels at an average of "
                f"{_price(w['avg_price'])}, {_rupees(abs(w['cost_vs_touch_rs']))} worse than the best price")
        return text + (f"; the five levels hold only {w['filled_qty']:,.0f} of them" if w["depth_exhausted"] else "")
    text = f"{walked(buy, 'buying')}; {walked(sell, 'selling it back')}"
    if buy["depth_exhausted"]:
        text += (f". The five ask levels hold {held_lots} lot{'s' if held_lots != 1 else ''}: more than that cannot fill at "
                 "the shown prices (advisory)")
    return _line("depth", label, text, as_of=as_of, source=SOURCE_DEPTH,
                 values={"buy_avg": buy["avg_price"], "buy_cost_vs_touch_rs": buy["cost_vs_touch_rs"],
                         "sell_avg": sell["avg_price"], "sell_cost_vs_touch_rs": sell["cost_vs_touch_rs"],
                         "depth_exhausted": buy["depth_exhausted"], "ask_lots_in_five_levels": held_lots, "quantity": qty})


def volatility_lines(row: dict, quote: dict | None, vol: dict | None, vol_reason: str | None, stop: float | None,
                     target: float | None, hold_days: float, now: datetime) -> list[dict]:
    """Three lines: the contract's implied volatility from the middle of its quote on the expiry's forward, the
    at-the-money IV against the recorded sessions (a percentile, only with enough sessions), and the one-standard-deviation
    move the market implies over the hold against the stop and target. ``vol``: {spot, iv_spot, atm_iv_pct, history
    [pct], min_days, rate, as_of} from the expiry's option chain. Every number is MARKET-IMPLIED, not a forecast."""
    keys = (("iv", "Implied volatility"), ("iv_rank", "Volatility against recent sessions"),
            ("expected_move", "Move over your hold"))
    why = None
    bid, ask = _book(quote)
    if not isinstance(vol, dict) or not _num(vol.get("spot")):
        why = vol_reason or "no option chain is read for this underlying (market-data builds chains for index underlyings only)"
    elif bid is None or ask is None or bid <= 0 or ask < bid:
        why = "no two-sided quote to take the middle from"
    if why:
        return [_not_read(k, lab, why, source=SOURCE_VOL, as_of=(vol or {}).get("as_of")) for k, lab in keys]
    side, strike = str(row.get("option_type")), float(row["strike"])
    index = option_is_index(row.get("underlying"), row.get("symbol"))
    spot, rate, as_of = float(vol["spot"]), float(vol.get("rate") or 0.0), vol.get("as_of")
    try:
        years = option_facts.years_between(now, date.fromisoformat(str(row["expiry"])[:10]), index=index)
    except (ValueError, KeyError):
        years = 0.0
    if index is None or years <= 0:
        return [_not_read(k, lab, "the expiry time of this contract cannot be read", source=SOURCE_VOL, as_of=as_of)
                for k, lab in keys]
    fwd = option_facts.option_forward(spot=spot, years=years, rate=rate, parity_spot=_num(vol.get("iv_spot")))
    mid = (bid + ask) / 2
    iv = option_facts.implied_vol(mid, fwd.underlying(spot, years), strike, years, rate, side)
    atm = _num(vol.get("atm_iv_pct"))
    if iv is None:
        first = _not_read("iv", keys[0][1], "the middle of the quote lies outside a plausible volatility range",
                          source=SOURCE_VOL, as_of=as_of)
    else:
        text = (f"{iv * 100:.1f}% from the middle of the quote ({_price(mid)}), {fwd.label}"
                + (f"; the at-the-money option of this expiry is at {atm:.1f}%" if atm else "") + f"; {MARKET_IMPLIED}")
        first = _line("iv", keys[0][1], text, as_of=as_of, source=SOURCE_VOL,
                      values={"iv_pct": round(iv * 100, 2), "atm_iv_pct": atm, "forward_basis": fwd.basis})
    history = [float(v) for v in vol.get("history") or [] if _num(v) is not None]
    need = int(vol.get("min_days") or 20)
    if atm is None:
        second = _not_read("iv_rank", keys[1][1], "the at-the-money IV of the expiry could not be read",
                           source=SOURCE_VOL, as_of=as_of)
    else:
        from ideas.option_guide import iv_percentile
        rank = iv_percentile(history, atm, need)
        if rank["value"] is None:
            second = _not_read("iv_rank", keys[1][1], f"only {rank['history_days']} recorded sessions of at-the-money IV; "
                               f"a percentile needs {need}", source=SOURCE_VOL, as_of=as_of)
        else:
            second = _line("iv_rank", keys[1][1], f"today's at-the-money IV {atm:.1f}% is at the {rank['value']:g}th "
                           f"percentile of {rank['history_days']} recorded sessions (nearest expiry each session, not a "
                           "constant-maturity series)", as_of=as_of, source=SOURCE_VOL,
                           values={"percentile": rank["value"], "sessions": rank["history_days"]})
    if iv is None:
        third = _not_read("expected_move", keys[2][1], "no implied volatility for this contract to size a move from",
                          source=SOURCE_VOL, as_of=as_of)
    else:
        days = max(float(hold_days), 0.0)
        sigma = spot * iv * math.sqrt(days / 365.0)
        delta = abs(fwd.delta(spot, strike, years, iv, side))
        premium_move = delta * sigma
        parts = [f"over {days:g} day{'s' if days != 1 else ''} the market implies a one-standard-deviation move of about "
                 f"{sigma:,.0f} points ({sigma / spot * 100:.1f}%) in {row.get('underlying')}, about "
                 f"{_price(round(premium_move, 2))} on this contract (delta {delta:.2f})"]
        values = {"one_sd_points": round(sigma, 1), "one_sd_premium": round(premium_move, 2), "delta": round(delta, 3),
                  "hold_days": days}
        if stop is not None and premium_move > 0:
            dist = abs(mid - stop)
            parts.append(f"your stop is {_price(round(dist, 2))} away, {dist / premium_move:.1f} times that move")
            values["stop_over_move"] = round(dist / premium_move, 2)
        if target is not None and premium_move > 0:
            dist = abs(target - mid)
            parts.append(f"your target is {_price(round(dist, 2))} away, {dist / premium_move:.1f} times that move")
            values["target_over_move"] = round(dist / premium_move, 2)
        third = _line("expected_move", keys[2][1], "; ".join(parts) + f"; {MARKET_IMPLIED}", as_of=as_of,
                      source=SOURCE_VOL, values=values)
    return [first, second, third]


def fit_smile(points: list[tuple[float, float]], forward: float) -> dict | None:
    """The chain's smile as a quadratic in k = ln(strike / forward), least squares over (strike, IV %) points: {a, b, c,
    rms} with IV(k) = a + b k + c k^2 and the fit's root-mean-square residual in vol points; None with fewer than five
    usable points. Pure arithmetic (3x3 normal equations, Cramer's rule): no model of the market is assumed."""
    pts = [(math.log(k / forward), v) for k, v in points if _num(k) and _num(v) and k > 0 and v > 0]
    if len(pts) < 5 or forward <= 0:
        return None
    s = [sum(x ** p for x, _ in pts) for p in range(5)]
    t = [sum(v * x ** p for x, v in pts) for p in range(3)]
    m = [[s[0], s[1], s[2]], [s[1], s[2], s[3]], [s[2], s[3], s[4]]]

    def det(a):
        return (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
                + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    d = det(m)
    if abs(d) < 1e-12:
        return None
    coef = []
    for col in range(3):
        mc = [row[:] for row in m]
        for r in range(3):
            mc[r][col] = t[r]
        coef.append(det(mc) / d)
    rms = math.sqrt(sum((v - (coef[0] + coef[1] * x + coef[2] * x * x)) ** 2 for x, v in pts) / len(pts))
    return {"a": coef[0], "b": coef[1], "c": coef[2], "rms": rms, "points": len(pts)}


def smile_line(row: dict, iv_line: dict | None, vol: dict | None) -> dict:
    """The contract's own IV against the smile fitted through its expiry's chain (out-of-the-money side of each strike):
    how many vol points above or below the curve, set against the fit's own scatter. MARKET-IMPLIED, a labelled read, not a
    forecast and not a reason to trade (T-3785)."""
    label = "Strike against the smile"
    own = ((iv_line or {}).get("values") or {}).get("iv_pct")
    if not isinstance(vol, dict) or own is None:
        return _not_read("smile", label, "no implied volatility or option chain to compare with", source=SOURCE_VOL,
                         as_of=(vol or {}).get("as_of"))
    spot = _num(vol.get("spot"))
    fit = fit_smile([tuple(p) for p in vol.get("smile") or []], spot or 0.0)
    if fit is None:
        return _not_read("smile", label, "fewer than five strikes of this expiry have an implied volatility", source=SOURCE_VOL,
                         as_of=vol.get("as_of"))
    k = math.log(float(row["strike"]) / spot)
    curve = fit["a"] + fit["b"] * k + fit["c"] * k * k
    diff = own - curve
    scatter = fit["rms"]
    if round(abs(diff), 1) > 0 and abs(diff) > scatter:   # a gap that shows as 0.0 vol points is never "more than" anything
        side = f"{abs(diff):.1f} vol points {'above' if diff > 0 else 'below'} the curve, more than the curve's own scatter of {scatter:.1f}"
    else:
        side = f"{abs(diff):.1f} vol points from the curve, inside its own scatter of {scatter:.1f}"
    return _line("smile", label, f"this strike's IV {own:.1f}% is {side}; the curve (a quadratic through {fit['points']} strikes) "
                 f"gives {curve:.1f}%; {MARKET_IMPLIED}", as_of=vol.get("as_of"), source=SOURCE_VOL,
                 values={"curve_iv_pct": round(curve, 2), "diff_vol_points": round(diff, 2), "scatter_vol_points": round(scatter, 2),
                         "strikes": fit["points"]})


def rules_line(block: dict | None, reason: str | None = None) -> dict:
    """The owner's own advisory rules (ideas.guardrails.evaluate: cool-down after a loss, losing streak, flip to the
    opposite side): their warnings, or that none fires. Advisory, never a block (D-006)."""
    label = "Your own rules"
    if not isinstance(block, dict) or block.get("enabled") is not True:
        return _not_read("rules", label, reason or (block or {}).get("note")
                         or "your advisory rules are switched off or could not be read", source=SOURCE_RULES)
    unknown = [c.get("text") for c in block.get("checks") or [] if c.get("status") == "UNKNOWN"]
    warned = [w for w in block.get("warnings") or [] if w]
    if warned:
        return _line("rules", label, "; ".join(warned) + " (advisory, never a block)", as_of=None, source=SOURCE_RULES,
                     values={"warnings": warned})
    text = "none of your own rules (cool-down after a loss, losing streak, opposite side soon after a loss) fires now"
    if unknown:
        text += "; not read: " + "; ".join(str(u) for u in unknown)
    return _line("rules", label, text + " (advisory)", as_of=None, source=SOURCE_RULES, values={"warnings": []})


def record_row(check: dict, now: datetime) -> dict | None:
    """The row kept of one shown check (table ``pretrade_checks``): what the page showed, so a later fill can be set
    against the ask it showed. None for a check of a contract not found."""
    if not check.get("found"):
        return None
    spread = next((line for line in check.get("lines") or [] if line.get("key") == "spread"), {})
    values = spread.get("values") or {}
    return {"checked_at": now.isoformat(), "contract": check.get("tradingsymbol"), "lots": check.get("lots"),
            "quantity": check.get("quantity"), "stop": check.get("stop"), "bid": values.get("bid"), "ask": values.get("ask"),
            "quote_as_of": spread.get("as_of"), "lines_json": json.dumps(check.get("lines") or [], ensure_ascii=False)}


def slippage(record: dict, side: str, fill_price: float, fill_qty: float | None = None) -> dict:
    """A fill set against what the check showed: a BUY against the ask shown, a SELL against the bid shown (positive =
    worse than shown, in rupees a unit and for the quantity). Not read when the check held no such price."""
    buy = str(side).upper() == "BUY"
    shown, price = _num(record.get("ask") if buy else record.get("bid")), _num(fill_price)
    if shown is None or price is None:
        return {"state": "NOT_READ", "reason": "the check held no price on this side or the fill price is unknown"}
    per = round((price - shown) if buy else (shown - price), 4)
    qty = _num(fill_qty) if fill_qty is not None else _num(record.get("quantity"))
    return {"state": "READ", "shown": shown, "fill": price, "per_unit": per,
            "rupees": None if qty is None else round(per * qty, 2),
            "basis": "a buy against the ask shown, a sell against the bid shown; positive = worse than shown, before charges"}


def build_check(*, code: str, row: dict | None, quote: dict | None, quote_reason: str | None, judged: dict | None,
                lots: int, stop: float | None, room: dict | None, room_as_of: str | None, ban: dict | None,
                ban_reason: str | None, events: dict | None, now: datetime, max_age_s: float | None,
                not_found: str | None = None, depth: dict | None = None, depth_reason: str | None = None,
                vol: dict | None = None, vol_reason: str | None = None, target: float | None = None,
                hold_days: float = 1.0, rules: dict | None = None, rules_reason: str | None = None) -> dict:
    """The served check. ``row``: the contract's instrument-list row (None: ``not_found`` says why, and every line says
    it was not read). ``quote``: the quote block (bid, ask, as_of) or None with ``quote_reason``; ``judged``: the app's
    liquidity judgement of it (build_quote)."""
    today = now.date()
    now_iso = now.isoformat()
    base = {"contract": code, "as_of": now_iso, "notice": NOTICE, "information_only": True, "blocks": False}
    if row is None:
        why = not_found or "the contract is not in the instrument list"
        keys = (("spread", "Spread"), ("round_trip", "Cost of the spread, in and out"),
                ("risk_share", "Share of today's room"), ("liquidity", "Liquidity"), ("expiry", "Time to expiry"),
                ("depth", "Depth against your lots"), ("iv", "Implied volatility"),
                ("iv_rank", "Volatility against recent sessions"), ("expected_move", "Move over your hold"),
                ("smile", "Strike against the smile"), ("rules", "Your own rules"), ("ban", "F&O ban list"), ("events", "Events"))
        return {**base, "found": False, "label": code, "lines": [_not_read(k, lab, why, source=SOURCE_LIST) for k, lab in keys]}
    underlying = str(row.get("underlying") or "").upper()
    lot = int(_num(row.get("lot_size")) or 0)
    lines = [*spread_lines(row, quote, quote_reason, lots, now, max_age_s),
             risk_line(row, quote, stop, lots, room, room_as_of),
             liquidity_line(judged, quote_reason),
             depth_line(row, depth, lots, depth_reason, (quote or {}).get("as_of")),
             *(vlines := volatility_lines(row, quote, vol, vol_reason, stop, target, hold_days, now)),
             smile_line(row, vlines[0], vol),
             expiry_line(row, today, now_iso),
             rules_line(rules, rules_reason),
             ban_line(underlying, ban, ban_reason, today),
             events_line(underlying, events, today, now_iso)]
    return {**base, "found": True, "label": contract_label(row), "tradingsymbol": row.get("symbol"),
            "exchange": row.get("exchange"), "underlying": underlying, "lot_size": lot or None, "lots": lots,
            "quantity": lots * lot if lot else None, "stop": stop, "target": target, "hold_days": hold_days,
            "lines": lines}
