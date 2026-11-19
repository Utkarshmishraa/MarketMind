"""T-4069 (owner 17 Nov 2026: "add all such technique"): the ONE name of every standard option structure, for research,
Strategy ideas and Trades' recognition of the owner's own legs. Pure: no I/O, no clock. Information only: nothing here
places, modifies or cancels an order.

``classify(legs)`` reads normalised legs (shared.contracts.strategy_legs.leg: transaction_side BUY / SELL,
instrument_type EQUITY / FUTURE / OPTION, option_right CE / PE, strike, expiry, quantity, lot_size) and answers the
structure they form as a whole: {id, name, view, loss, words} or {id: None, why}. Rules:

  * a structure is the legs TAKEN TOGETHER, in the ratio the structure needs: two calls bought one-to-one at two strikes
    are a bull call spread, bought one-to-two (sold at the lower strike) a call back spread, and so on;
  * legs of one expiry and one underlying; two expiries only for a calendar / diagonal (the same right on both);
  * a base leg (a future or a stock) with options is a covered call / put, a protective put / call or a collar only when
    the option quantity matches the base quantity in underlying units; a protective one may be over-covered (as
    trades.hedges: the option quantity at least the base). Partly matched legs stay apart: {id: None, why};
  * what a structure is NOT is said: an unrecognised set of legs returns no name, never a near guess.

The names follow NSE's "Options Trading Strategies" course (the 22 structures) and the usual ones it leaves out (iron
butterfly, put butterfly and condor, reverse iron condor, back and ratio spreads, strip, strap, calendar, diagonal).
Which structures are researched / proposed is config/multileg_research.yaml and config/strategy_ideas.yaml; this module
holds only their names, views and plain-word lines.
"""
from __future__ import annotations

from datetime import date
from math import gcd
from typing import Any, Iterable

from shared.contracts.money import group
from shared.contracts.numeric import finite_number as _num

CAPPED, NOT_CAPPED = "CAPPED", "NOT_CAPPED"
BULLISH, BEARISH, NEUTRAL, BIG_MOVE = "bullish", "bearish", "neutral", "big move"

# id: (plain name, view, loss, one line saying what the shape is for a new trader)
STRUCTURES: dict[str, tuple[str, str, str, str]] = {
    "LONG_CALL": ("long call", BULLISH, CAPPED, "You pay a premium for the right to buy; you can lose at most the premium."),
    "SHORT_CALL": ("short call", BEARISH, NOT_CAPPED, "You receive a premium and must sell if asked; the loss is not capped when the market rises."),
    "LONG_PUT": ("long put", BEARISH, CAPPED, "You pay a premium for the right to sell; you can lose at most the premium."),
    "SHORT_PUT": ("short put", BULLISH, NOT_CAPPED, "You receive a premium and must buy if asked; the loss is large when the market falls."),
    "BULL_CALL_SPREAD": ("bull call spread", BULLISH, CAPPED, "Buy a call, sell a higher call: a cheaper bet on a rise, with profit and loss both capped."),
    "BEAR_CALL_SPREAD": ("bear call spread", BEARISH, CAPPED, "Sell a call, buy a higher call: you keep the credit if the market stays below, loss capped."),
    "BULL_PUT_SPREAD": ("bull put spread", BULLISH, CAPPED, "Sell a put, buy a lower put: you keep the credit if the market stays above, loss capped."),
    "BEAR_PUT_SPREAD": ("bear put spread", BEARISH, CAPPED, "Buy a put, sell a lower put: a cheaper bet on a fall, with profit and loss both capped."),
    "LONG_STRADDLE": ("long straddle", BIG_MOVE, CAPPED, "Buy a call and a put at the same strike: you earn if the market moves far either way."),
    "SHORT_STRADDLE": ("short straddle", NEUTRAL, NOT_CAPPED, "Sell a call and a put at the same strike: you earn if the market stays still; the loss is not capped."),
    "LONG_STRANGLE": ("long strangle", BIG_MOVE, CAPPED, "Buy an out-of-the-money call and put: cheaper than a straddle, needs a bigger move."),
    "SHORT_STRANGLE": ("short strangle", NEUTRAL, NOT_CAPPED, "Sell an out-of-the-money call and put: you earn if the market stays between them; the loss is not capped."),
    "LONG_CALL_BUTTERFLY": ("long call butterfly", NEUTRAL, CAPPED, "Buy two outer calls, sell two middle calls: you earn if the market ends near the middle strike."),
    "SHORT_CALL_BUTTERFLY": ("short call butterfly", BIG_MOVE, CAPPED, "Sell two outer calls, buy two middle calls: you earn if the market ends far from the middle strike."),
    "LONG_PUT_BUTTERFLY": ("long put butterfly", NEUTRAL, CAPPED, "Buy two outer puts, sell two middle puts: you earn if the market ends near the middle strike."),
    "SHORT_PUT_BUTTERFLY": ("short put butterfly", BIG_MOVE, CAPPED, "Sell two outer puts, buy two middle puts: you earn if the market ends far from the middle strike."),
    "BROKEN_WING_BUTTERFLY": ("broken-wing butterfly", NEUTRAL, CAPPED, "A butterfly with unequal wings: one side risks more than the other."),
    "LONG_CALL_CONDOR": ("long call condor", NEUTRAL, CAPPED, "Four calls, two inner sold and two outer bought: you earn if the market ends between the inner strikes."),
    "SHORT_CALL_CONDOR": ("short call condor", BIG_MOVE, CAPPED, "Four calls, two inner bought and two outer sold: you earn if the market ends outside the inner strikes."),
    "LONG_PUT_CONDOR": ("long put condor", NEUTRAL, CAPPED, "Four puts, two inner sold and two outer bought: you earn if the market ends between the inner strikes."),
    "SHORT_PUT_CONDOR": ("short put condor", BIG_MOVE, CAPPED, "Four puts, two inner bought and two outer sold: you earn if the market ends outside the inner strikes."),
    "IRON_CONDOR": ("iron condor", NEUTRAL, CAPPED, "Sell an out-of-the-money put and call, buy ones further out: you earn if the market stays between the sold strikes."),
    "REVERSE_IRON_CONDOR": ("reverse iron condor", BIG_MOVE, CAPPED, "Buy an out-of-the-money put and call, sell ones further out: you earn if the market moves past the bought strikes."),
    "IRON_BUTTERFLY": ("iron butterfly", NEUTRAL, CAPPED, "Sell a straddle, buy a put and call further out: you earn if the market stays near the middle strike."),
    "REVERSE_IRON_BUTTERFLY": ("reverse iron butterfly", BIG_MOVE, CAPPED, "Buy a straddle, sell a put and call further out: you earn on a move away from the middle strike."),
    "CALL_BACK_SPREAD": ("call back spread", BULLISH, CAPPED, "Sell one call, buy more calls at a higher strike: a big rise earns without limit; the worst case is at the higher strike."),
    "PUT_BACK_SPREAD": ("put back spread", BEARISH, CAPPED, "Sell one put, buy more puts at a lower strike: a big fall earns a lot; the worst case is at the lower strike."),
    "CALL_RATIO_SPREAD": ("call ratio spread", NEUTRAL, NOT_CAPPED, "Buy one call, sell more calls at a higher strike: you earn near the sold strike; a big rise loses without limit."),
    "PUT_RATIO_SPREAD": ("put ratio spread", NEUTRAL, NOT_CAPPED, "Buy one put, sell more puts at a lower strike: you earn near the sold strike; a big fall loses heavily."),
    "STRIP": ("strip", BIG_MOVE, CAPPED, "One call and two puts at the same strike: a move either way earns, a fall earns more."),
    "STRAP": ("strap", BIG_MOVE, CAPPED, "Two calls and one put at the same strike: a move either way earns, a rise earns more."),
    "SYNTHETIC_LONG_FUTURE": ("synthetic long future", BULLISH, NOT_CAPPED, "A bought call and a sold put at one strike: it moves like owning the future."),
    "SYNTHETIC_SHORT_FUTURE": ("synthetic short future", BEARISH, NOT_CAPPED, "A sold call and a bought put at one strike: it moves like being short the future."),
    "LONG_COMBO": ("long combo", BULLISH, NOT_CAPPED, "A sold put below and a bought call above: a cheap bet on a rise; a fall loses heavily."),
    "SHORT_COMBO": ("short combo", BEARISH, NOT_CAPPED, "A sold call above and a bought put below: a cheap bet on a fall; a rise loses without limit."),
    "LONG_CALENDAR": ("long calendar spread", NEUTRAL, CAPPED, "Sell a near-expiry option, buy a later one at the same strike: you earn from the near one's faster decay."),
    "SHORT_CALENDAR": ("short calendar spread", BIG_MOVE, CAPPED, "Buy a near-expiry option, sell a later one at the same strike."),
    "LONG_DIAGONAL": ("long diagonal spread", NEUTRAL, CAPPED, "Sell a near-expiry option, buy a later one at another strike."),
    "SHORT_DIAGONAL": ("short diagonal spread", NEUTRAL, CAPPED, "Buy a near-expiry option, sell a later one at another strike."),
    "COVERED_CALL": ("covered call", NEUTRAL, NOT_CAPPED, "Own the underlying and sell a call on it: you earn the premium; a fall in the underlying is cushioned only by it."),
    "COVERED_PUT": ("covered put", NEUTRAL, NOT_CAPPED, "Be short the underlying and sell a put on it: you earn the premium; a rise hurts the short."),
    "PROTECTIVE_PUT": ("protective put", BULLISH, CAPPED, "Own the underlying and a put on it: a fall below the put's strike is covered."),
    "PROTECTIVE_CALL": ("protective call", BEARISH, CAPPED, "Be short the underlying and own a call on it: a rise above the call's strike is covered."),
    "COLLAR": ("collar", NEUTRAL, CAPPED, "Own the underlying, buy a put below and sell a call above: the loss and the gain are both capped."),
}
TEMPLATE_OF = {   # the research template (config/multileg_research.yaml) that builds each researched structure
    "BULL_CALL_DEBIT": "BULL_CALL_SPREAD", "BEAR_PUT_DEBIT": "BEAR_PUT_SPREAD", "BULL_PUT_CREDIT": "BULL_PUT_SPREAD",
    "BEAR_CALL_CREDIT": "BEAR_CALL_SPREAD"}


def structure_of_template(template: str) -> str:
    """The structure id of a research template: BULL_CALL_DEBIT -> BULL_CALL_SPREAD; the others carry their own id."""
    return TEMPLATE_OF.get(template, template)


def info(structure_id: str) -> dict:
    name, view, loss, words = STRUCTURES[structure_id]
    return {"id": structure_id, "name": name, "view": view, "loss": loss, "words": words}


def name_of(structure_id: str | None, default: str = "multi-leg setup") -> str:
    return STRUCTURES[structure_id][0] if structure_id in STRUCTURES else default


def _no(why: str) -> dict:
    return {"id": None, "name": None, "why": why}


def _day(value: Any) -> str | None:
    return None if value in (None, "") else str(value)[:10]


def _units(leg: dict) -> float | None:
    """The leg's quantity in underlying units; a stored leg that holds only its lots ratio (``quantity_ratio``) gives
    that ratio times the lot size, so legs of one strategy still compare in proportion."""
    qty = _num(leg.get("quantity"))
    if not qty:
        ratio = _num(leg.get("quantity_ratio"))
        qty = ratio * (_num(leg.get("lot_size")) or 1) if ratio else None
    return abs(qty) if qty else None


def _norm(legs: Iterable[dict]) -> list[dict] | None:
    """Each leg as {kind, right, sign, units, strike, expiry}, a leg repeated at one contract added up (a sold and a
    bought lot of one contract cancel); None when a leg cannot be read."""
    merged: dict[tuple, dict] = {}
    for leg in legs:
        kind = str(leg.get("instrument_type") or "").upper()
        side = str(leg.get("transaction_side") or "").upper()
        units = _units(leg)
        if kind not in ("OPTION", "FUTURE", "EQUITY") or side not in ("BUY", "SELL") or units is None:
            return None
        right, strike = str(leg.get("option_right") or "").upper() or None, _num(leg.get("strike"))
        if kind == "OPTION" and (right not in ("CE", "PE") or strike is None):
            return None
        key = (kind, right, strike, _day(leg.get("expiry")) if kind == "OPTION" else None)
        row = merged.setdefault(key, {"kind": kind, "right": right, "strike": strike, "expiry": key[3], "net": 0.0,
                                      "lot": _num(leg.get("lot_size"))})
        row["net"] += units if side == "BUY" else -units
    return [r for r in merged.values() if abs(r["net"]) > 1e-9]


def _ratios(rows: list[dict]) -> list[int] | None:
    """Each option row's quantity over the common divisor, in lots when the lot size is known (else in units)."""
    sized = []
    for r in rows:
        lot = r["lot"]
        n = abs(r["net"]) / lot if lot else abs(r["net"])
        if abs(n - round(n)) > 1e-6 or round(n) <= 0:
            return None
        sized.append(int(round(n)))
    common = 0
    for n in sized:
        common = gcd(common, n)
    return [n // common for n in sized]


def classify(legs: Iterable[dict]) -> dict:
    """The structure the legs form together: ``info(id)`` plus ``legs`` (how many), or {id: None, name: None, why}."""
    rows = _norm(list(legs))
    if rows is None:
        return _no("a leg is missing its side, quantity, right or strike")
    if not rows:
        return _no("no open quantity")
    base = [r for r in rows if r["kind"] != "OPTION"]
    opts = [r for r in rows if r["kind"] == "OPTION"]
    if base:
        found = _with_base(base, opts)
    else:
        found = _options_only(opts)
    return {**info(found[0]), "legs": len(rows)} if found[0] else _no(found[1])


def _with_base(base: list[dict], opts: list[dict]) -> tuple[str | None, str | None]:
    net = sum(r["net"] for r in base)
    if not opts:
        return None, "one base leg alone is not an option structure"
    if not net:
        return None, "the base legs cancel out"
    long_base = net > 0
    units = abs(net)
    if len({r["expiry"] for r in opts}) > 1:
        return None, "the options are on different expiries"
    held = sum(abs(r["net"]) for r in opts)
    if len(opts) == 1:
        o = opts[0]
        cover = abs(o["net"])
        if long_base:
            if o["right"] == "PE" and o["net"] > 0:
                return ("PROTECTIVE_PUT", None) if cover >= units else (None, "the put covers only part of the base")
            if o["right"] == "CE" and o["net"] < 0:
                return ("COVERED_CALL", None) if cover == units else (None, "the call is not the base's quantity")
        else:
            if o["right"] == "CE" and o["net"] > 0:
                return ("PROTECTIVE_CALL", None) if cover >= units else (None, "the call covers only part of the base")
            if o["right"] == "PE" and o["net"] < 0:
                return ("COVERED_PUT", None) if cover == units else (None, "the put is not the base's quantity")
        return None, "this base and option do not form a standard structure"
    if len(opts) == 2 and long_base:
        put = next((o for o in opts if o["right"] == "PE" and o["net"] > 0), None)
        call = next((o for o in opts if o["right"] == "CE" and o["net"] < 0), None)
        if put and call and put["strike"] < call["strike"]:
            return ("COLLAR", None) if abs(put["net"]) == units == abs(call["net"]) else (None, "the collar's options do not match the base quantity")
    return None, f"{held:g} option units with this base do not form a standard structure"


def _options_only(opts: list[dict]) -> tuple[str | None, str | None]:
    expiries = sorted({r["expiry"] for r in opts})
    if len(expiries) == 2 and len(opts) == 2:
        return _two_expiries(opts)
    if len(expiries) != 1:
        return None, "the legs are on more than two expiries, or two expiries beyond a calendar"
    opts = sorted(opts, key=lambda r: (r["strike"], r["right"]))
    ratios = _ratios(opts)
    if ratios is None:
        return None, "a leg is not a whole number of lots"
    signs = [1 if r["net"] > 0 else -1 for r in opts]
    n = len(opts)
    if n == 1:
        o = opts[0]
        return (("LONG_" if signs[0] > 0 else "SHORT_") + ("CALL" if o["right"] == "CE" else "PUT")), None
    if n == 2:
        return _pair(opts, signs, ratios)
    if n == 3:
        return _three(opts, signs, ratios)
    if n == 4:
        return _four(opts, signs, ratios)
    return None, f"{n} contracts do not form a standard structure"


def _pair(opts: list[dict], signs: list[int], ratios: list[int]) -> tuple[str | None, str | None]:
    a, b = opts
    if a["right"] == b["right"]:
        if a["strike"] == b["strike"]:
            return None, "one contract bought and sold"
        call = a["right"] == "CE"
        (sa, sb), (ra, rb) = signs, ratios
        if sa == -sb:
            if ra == rb:
                if call:
                    return ("BULL_CALL_SPREAD" if sa > 0 else "BEAR_CALL_SPREAD"), None
                return ("BEAR_PUT_SPREAD" if sb > 0 else "BULL_PUT_SPREAD"), None   # a = lower strike
            if call:   # the lower call is a, the higher b
                if sa < 0 and rb > ra:
                    return "CALL_BACK_SPREAD", None
                if sa > 0 and ra < rb:
                    return "CALL_RATIO_SPREAD", None
            else:
                if sa > 0 and ra > rb:
                    return "PUT_BACK_SPREAD", None      # more bought at the lower strike, one sold above
                if sa < 0 and rb < ra:
                    return "PUT_RATIO_SPREAD", None     # one bought above, more sold at the lower strike
        return None, "the two same-right legs are not a spread"
    call = a if a["right"] == "CE" else b
    put = b if a["right"] == "CE" else a
    cs, ps = (1 if call["net"] > 0 else -1), (1 if put["net"] > 0 else -1)
    rc, rp = (ratios[opts.index(call)], ratios[opts.index(put)])
    same = call["strike"] == put["strike"]
    if cs == ps:
        long_ = cs > 0
        if same and rc == rp:
            return ("LONG_STRADDLE" if long_ else "SHORT_STRADDLE"), None
        if same and long_ and rp == 2 * rc:
            return "STRIP", None
        if same and long_ and rc == 2 * rp:
            return "STRAP", None
        if not same and put["strike"] < call["strike"] and rc == rp:
            return ("LONG_STRANGLE" if long_ else "SHORT_STRANGLE"), None
        return None, "the call and put are not a standard straddle, strangle, strip or strap"
    if rc != rp:
        return None, "the call and put quantities differ"
    if cs > 0:   # a bought call with a sold put
        if same:
            return "SYNTHETIC_LONG_FUTURE", None
        return ("LONG_COMBO", None) if put["strike"] < call["strike"] else (None, "the sold put is above the bought call")
    if same:
        return "SYNTHETIC_SHORT_FUTURE", None
    return ("SHORT_COMBO", None) if put["strike"] < call["strike"] else (None, "the bought put is above the sold call")


def _three(opts: list[dict], signs: list[int], ratios: list[int]) -> tuple[str | None, str | None]:
    if len({o["right"] for o in opts}) != 1:
        return None, "three legs of mixed rights are not a standard structure"
    k1, k2, k3 = (o["strike"] for o in opts)
    if ratios != [1, 2, 1] or signs[0] != signs[2] or signs[1] != -signs[0]:
        return None, "three legs that are not one, two, one around the middle strike"
    kind = "CALL" if opts[0]["right"] == "CE" else "PUT"
    if (k2 - k1) != (k3 - k2):
        return ("BROKEN_WING_BUTTERFLY", None) if signs[0] > 0 else (None, "a short butterfly with unequal wings")
    return (("LONG_" if signs[0] > 0 else "SHORT_") + kind + "_BUTTERFLY"), None


def _four(opts: list[dict], signs: list[int], ratios: list[int]) -> tuple[str | None, str | None]:
    if len(set(ratios)) != 1:
        return None, "four legs of unequal quantity are not a standard structure"
    rights = [o["right"] for o in opts]
    k = [o["strike"] for o in opts]
    if len(set(rights)) == 1:
        kind = "CALL" if rights[0] == "CE" else "PUT"
        if len(set(k)) == 4 and (k[1] - k[0]) == (k[3] - k[2]) and signs[0] == signs[3] and signs[1] == signs[2] == -signs[0]:
            return (("LONG_" if signs[0] > 0 else "SHORT_") + kind + "_CONDOR"), None
        return None, "four same-right legs that are not a condor"
    puts, calls = [o for o in opts if o["right"] == "PE"], [o for o in opts if o["right"] == "CE"]
    if len(puts) != 2 or len(calls) != 2 or puts[1]["strike"] > calls[0]["strike"]:
        return None, "four legs that are not a put pair below a call pair"
    ps = [1 if o["net"] > 0 else -1 for o in puts]
    cs = [1 if o["net"] > 0 else -1 for o in calls]
    centre = puts[1]["strike"] == calls[0]["strike"]
    if ps == [1, -1] and cs == [-1, 1]:
        return ("IRON_BUTTERFLY" if centre else "IRON_CONDOR"), None
    if ps == [-1, 1] and cs == [1, -1]:
        return ("REVERSE_IRON_BUTTERFLY" if centre else "REVERSE_IRON_CONDOR"), None
    return None, "four legs that are not an iron structure"


def _two_expiries(opts: list[dict]) -> tuple[str | None, str | None]:
    near, far = sorted(opts, key=lambda r: r["expiry"])
    if near["right"] != far["right"]:
        return None, "two expiries with different rights are not a calendar or diagonal"
    if near["net"] * far["net"] >= 0:
        return None, "a calendar sells one expiry and buys the other"
    if abs(near["net"]) != abs(far["net"]):
        return None, "the two expiries are not the same quantity"
    long_ = far["net"] > 0
    if near["strike"] == far["strike"]:
        return ("LONG_CALENDAR" if long_ else "SHORT_CALENDAR"), None
    return ("LONG_DIAGONAL" if long_ else "SHORT_DIAGONAL"), None


def earns_loses(structure_id: str, *, underlying: str, expiry: Any, breakevens: list[float] | None,
                max_loss: Any = None, max_profit: Any = None) -> str:
    """One plain sentence on what the structure earns on and loses on, from its view and its breakevens at expiry
    ("Earns if NIFTY stays between 25,100 and 25,700 until 25 Nov; loses outside them."). A structure with no
    breakeven says only what it risks. Numbers are the payoff's own; nothing is forecast."""
    name, view, loss, _ = STRUCTURES[structure_id]
    until = _until(expiry)
    be = sorted(round(v) for v in (breakevens or []) if _num(v) is not None)
    capped = "" if loss == CAPPED else " The loss is not capped."
    if view == NEUTRAL and len(be) == 2:
        return (f"Earns if {underlying} stays between {group(be[0])} and {group(be[1])} {until}; loses outside them."
                + capped)
    if view == BIG_MOVE and len(be) == 2:
        return (f"Earns if {underlying} moves below {group(be[0])} or above {group(be[1])} {until}; loses between them."
                + capped)
    if view == BULLISH and len(be) == 1:
        return f"Earns if {underlying} rises above {group(be[0])} {until}; loses below it." + capped
    if view == BEARISH and len(be) == 1:
        return f"Earns if {underlying} falls below {group(be[0])} {until}; loses above it." + capped
    if view == NEUTRAL and len(be) == 1:
        return f"Earns if {underlying} stays on the right side of {group(be[0])} {until}." + capped
    return f"A {name} on {underlying}: the figures below say what it earns and risks." + capped


def _until(expiry: Any) -> str:
    try:
        return "until " + date.fromisoformat(str(expiry)[:10]).strftime("%d %b").lstrip("0")
    except ValueError:
        return "until expiry"
