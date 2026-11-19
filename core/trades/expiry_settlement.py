"""T-3518: what happens to a personal F&O leg HELD INTO its expiry: the settlement and its charge, as one record kept
apart from the leg's intraday (order) charges.

Facts, never invented (D-004; the rules are shared.contracts.fo_settlement's dated rows, config/derivatives_settlement.yaml
and config/costs.yaml, primary sources on the settings registry rows rules.fo_*):

  * An INDEX option settles in CASH on the final settlement price of its expiry day (fo_settlement.settlement /
    index_final_settlement). In the money it is exercised: it settles at its intrinsic value (a bought leg receives it,
    a sold leg pays it); out of the money it expires worthless (settles at 0). A bought option exercised in the money
    pays exercise STT on intrinsic x quantity at the rate in force on the expiry day (fo_settlement.exercise_stt ->
    option_charges.schedule_for); a sold option and a worthless one pay none.
  * The final settlement price is used only when it is known on the dated basis: under INDEX_CLOSE (NSE until 6 Dec
    2026) it is the underlying index's close, read as the leg's underlying quote stamped on the expiry day after that
    day's last trading phase ended (shared.session day_bar_end). Any other basis (the constituent VWAP of 7 Dec 2026,
    a BSE day before a rule was read) or no such quote: the settlement is UNKNOWN with the reason, never 0.
  * A STOCK option or a future held into expiry settles by DELIVERY: the obligation is shown (take or give the shares,
    the quantity, the strike value) and no P&L is made up; the delivery leg is the broker's (its fills / holdings when it
    arrives), until then the settlement is pending.
  * A leg squared off by its own exit fills before the contract ended is not settled: no record, no exercise charge.

Kite: the leg's last price from the broker (``ltp``) is shown beside a cash settlement value as the broker's figure,
never used in its place. Pure functions: no I/O, no clock (the expiry-day end comes from the caller's session read)."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from shared.contracts import fo_settlement
from shared.contracts.kite_names import INDEX_EXCHANGE, index_root, is_index, parse_tradingsymbol
from shared.contracts.session_date import IST
from trades.personal_config import EXIT_FILLS, close_kind_of
from shared.contracts.numeric import to_float

# states of the record
CASH_EXERCISED = "CASH_SETTLED_EXERCISED"       # index option, in the money: settled at its intrinsic value
EXPIRED_WORTHLESS = "EXPIRED_WORTHLESS"         # out of the money at the final settlement price: settles at 0
CASH_UNKNOWN = "CASH_SETTLEMENT_UNKNOWN"        # index option: the final settlement price or its rule is not known
DELIVERY_PENDING = "DELIVERY_PENDING"           # stock option in the money / future: delivery, the broker's leg to come
SETTLEMENT_PENDING = "SETTLEMENT_PENDING"       # stock option, moneyness not known: exercised or not is the broker's
FINAL_PRICE_SOURCE = "UNDERLYING_CLOSE_QUOTE"   # the index close: the underlying quote stamped after the day's end
OFFICIAL_CLOSE_SOURCE = "INDEX_OFFICIAL_CLOSE"  # T-4015: the index's recorded day bar of the expiry day (expiry_close)
# T-4015: a leg held into expiry with no exit fill is BOOKED at its settlement (the record's close kind and bases)
EXPIRY_SETTLEMENT = "EXPIRY_SETTLEMENT"
SETTLED_PNL_BASIS = "EXPIRY_SETTLEMENT_V1"
ENTRY_CHARGES_ESTIMATE = "ESTIMATE_ENTRY_AS_ONE_ORDER"
ENTRY_CHARGES_ESTIMATE_NOTE = ("Entry charges are an estimate: this trade's fills were not kept, so its entry is "
                               "counted as one order at your average price. An expiry has no exit order.")
BASIS = ("T-3518: a leg held into expiry; index options cash settled at the final settlement price (exercised in the "
         "money at intrinsic, else worthless), exercise STT on a bought option exercised in the money at the dated "
         "costs.yaml rate; stock options and futures settle by delivery from the broker's fills / holdings")


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def parse_at(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=IST)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=IST)


def underlying_of(pos: dict) -> str | None:
    """The leg's underlying: its stored name, else the root parsed from its Kite tradingsymbol."""
    if pos.get("underlying"):
        return str(pos["underlying"]).upper()
    parsed = parse_tradingsymbol(str(pos.get("tradingsymbol") or ""))
    return parsed["underlying"] if parsed else None


def settlement_exchange(pos: dict, underlying: str | None) -> str:
    """NSE or BSE: whose final settlement rule applies (the leg's derivatives exchange, else the index's own)."""
    exchange = str(pos.get("exchange") or "").upper()
    if exchange in ("BFO", "BSE"):
        return "BSE"
    if exchange in ("NFO", "NSE"):
        return "NSE"
    return INDEX_EXCHANGE.get(index_root(underlying) or "", "NSE")


def held_to_expiry(pos: dict) -> bool:
    """True when the leg's quantity was still held when its contract ended: an OPEN record (the caller asks only after
    the contract's expiry day has ended), or a CLOSED record that was not closed by its own exit fills and closed on
    or after its expiry day. A leg squared off by its exit fills is never settled."""
    if pos.get("status") != "CLOSED":
        return True
    if close_kind_of(pos) == EXIT_FILLS:
        return False
    expiry, closed = _day(pos.get("expiry")), parse_at(pos.get("closed_at"))
    return expiry is not None and closed is not None and closed.astimezone(IST).date() >= expiry


def final_price(pos: dict, expiry: date, day_end: datetime | None, basis: str) -> tuple[float | None, str | None, str | None]:
    """(final settlement price, its source, reason when unknown) of an index option expiring on ``expiry``.
    Only the INDEX_CLOSE basis is read here: the index's close is its quote stamped on the expiry day at or after the
    end of that day's last trading phase (``day_end``, shared.session day_bar_end)."""
    if basis != fo_settlement.INDEX_CLOSE:
        return None, None, (f"the final settlement price basis on {expiry.isoformat()} is {basis}: not read from a quote"
                            if basis != fo_settlement.UNKNOWN else
                            f"no dated final settlement rule is known for {expiry.isoformat()} on this exchange")
    # T-4015: the index's official close of the expiry day, read from market-data's recorded day bar once
    # shared.session says the close is known (trades.day_range.official_close), kept on the leg as ``expiry_close``
    kept = pos.get("expiry_close") if isinstance(pos.get("expiry_close"), dict) else {}
    official = to_float(kept.get("price"))
    if official is not None and official > 0 and kept.get("session") == expiry.isoformat():
        return official, OFFICIAL_CLOSE_SOURCE, None
    quote = pos.get("underlying_quote") if isinstance(pos.get("underlying_quote"), dict) else {}
    price, as_of = to_float(quote.get("ltp")), parse_at(quote.get("as_of"))
    if price is None or price <= 0:
        return None, None, "the underlying index's close on the expiry day was not read"
    if day_end is None:
        return None, None, "the expiry day's session end is not known (calendar unverified)"
    if as_of is None or as_of.astimezone(IST).date() != expiry or as_of < day_end:
        return None, None, "the underlying quote held is not the index's close of the expiry day"
    return price, FINAL_PRICE_SOURCE, None


def settlement_record(pos: dict, *, day_end: datetime | None, costs: dict | None = None,
                      facts: dict | None = None) -> dict | None:
    """The settlement + charge record of a leg held into expiry (module doc); None when the leg is not a derivative,
    has no expiry or was squared off before its contract ended. ``day_end``: the end of the expiry day's last trading
    phase (shared.session), the time from which the underlying's close is final.

    {state, settlement CASH | PHYSICAL | UNKNOWN, quantity, side, final_price, final_price_source, final_price_basis,
     intrinsic, settlement_value (signed rupees the leg receives (+) or pays (-) at settlement; None when unknown or
     pending), exercise_stt {pct_of_intrinsic, rupees, schedule, basis} | None, charges (the settlement's own charge,
     None when unknown), delivery (physical only), broker_last_price, reason, basis}."""
    kind = str(pos.get("kind") or "").upper()
    expiry = _day(pos.get("expiry"))
    if kind not in ("OPTION", "FUTURE") or expiry is None or not held_to_expiry(pos):
        return None
    facts = facts if facts is not None else fo_settlement.load_facts()
    underlying = underlying_of(pos)
    quantity = abs(int(to_float(pos.get("closed_quantity") if pos.get("status") == "CLOSED" else None)
                       or to_float(pos.get("quantity")) or 0)) or None
    side = "LONG" if pos.get("side") == "BUY" else "SHORT" if pos.get("side") == "SELL" else None
    option_type = str(pos.get("option_type") or "").upper() or None
    strike = to_float(pos.get("strike"))
    if kind == "OPTION" and (option_type not in ("CE", "PE") or strike is None):
        parsed = parse_tradingsymbol(str(pos.get("tradingsymbol") or ""), underlying)
        if parsed and parsed.get("option_type") in ("CE", "PE"):
            option_type, strike = option_type if option_type in ("CE", "PE") else parsed["option_type"], \
                strike if strike is not None else parsed["strike"]
    out: dict[str, Any] = {
        "state": None, "settlement": fo_settlement.settlement(underlying, expiry, facts), "expiry": expiry.isoformat(),
        "underlying": underlying, "quantity": quantity, "side": side, "option_type": option_type, "strike": strike,
        "final_price": None, "final_price_source": None, "final_price_basis": None, "intrinsic": None,
        "settlement_value": None, "exercise_stt": None, "charges": None, "delivery": None,
        "broker_last_price": to_float(pos.get("ltp")), "reason": None, "basis": BASIS}
    if out["settlement"] == "PHYSICAL" and not is_index(underlying):
        return _physical(out, pos, kind)
    if out["settlement"] != "CASH" or kind != "OPTION":
        out.update(state=CASH_UNKNOWN, reason=f"no settlement rule known for {underlying} on {expiry.isoformat()}"
                   if out["settlement"] == fo_settlement.UNKNOWN else "an index future's final settlement is not "
                   "modelled here (its P&L is the broker's mark to market)")
        return out
    exchange = settlement_exchange(pos, underlying)
    basis = fo_settlement.index_final_settlement(expiry, exchange, facts)
    price, source, why = final_price(pos, expiry, day_end, basis)
    out["final_price_basis"] = f"{exchange} {basis}"
    if price is None or quantity is None or side is None:
        out.update(state=CASH_UNKNOWN, reason=why or "the leg's side or quantity is unknown")
        return out
    money = fo_settlement.moneyness(option_type, strike, price)
    intrinsic = money["intrinsic"] if money else None
    out.update(final_price=price, final_price_source=source, intrinsic=intrinsic)
    if intrinsic is None:
        out.update(state=CASH_UNKNOWN, reason="the option's type or strike is unknown")
        return out
    sign = 1 if side == "LONG" else -1
    out["settlement_value"] = round(sign * intrinsic * quantity, 2)
    if intrinsic <= 0:
        out.update(state=EXPIRED_WORTHLESS, charges=0.0)
        return out
    out["state"] = CASH_EXERCISED
    if side == "SHORT":   # exercise STT is the buyer's (the option holder exercising); the writer pays the intrinsic
        out["charges"] = 0.0
        return out
    stt = fo_settlement.exercise_stt(intrinsic, quantity, expiry, costs)
    out["exercise_stt"] = stt
    out["charges"] = stt["rupees"] if stt else None
    if stt is None:
        out["reason"] = f"the exercise STT rate on {expiry.isoformat()} is unknown"
    return out


def session_part(pos: dict) -> float | None:
    """T-4015: what the leg's own part exits booked in its LAST session (the day it expired), beside the quantity
    still held: the last fills read of that session (``session_realised``, when it held exactly the quantity held
    now); a leg carried into that session that still holds its whole carried quantity sold nothing in it (0); an OPEN
    record's own ``realised`` otherwise. Unknown (None): never guessed. Money booked in earlier sessions is the
    carry-in's (``carry_in.realised_before``), not counted here."""
    qty = abs(int(to_float(pos.get("quantity")) or 0))
    carry = pos.get("carry_in") if isinstance(pos.get("carry_in"), dict) else {}
    current = carry.get("day") or pos.get("session_date")
    known = pos.get("session_realised") if isinstance(pos.get("session_realised"), dict) else None
    if known is not None and known.get("session") == current:
        return to_float(known.get("realised")) if abs(int(to_float(known.get("open_quantity")) or 0)) == qty else None
    if carry and qty and abs(int(to_float(carry.get("overnight_quantity")) or 0)) == qty:
        return 0.0
    return to_float(pos.get("realised")) if pos.get("status") == "OPEN" else None


def settled_fields(pos: dict, record: dict | None, at: Any) -> tuple[dict | None, str | None]:
    """T-4015 / T-3930: the stored fields that BOOK a leg held into expiry with no exit fill at its settlement:
    (fields, None), or (None, why not). Only a known cash settlement (``record``: exercised in the money at its
    intrinsic value, or worthless at 0) of a leg whose average entry, quantity and last session's part exits are
    known. Closed at ``at`` (the end of the contract's trading on its expiry day, shared.session), exit = the
    settlement price per unit, realised = part exits + (settlement - average entry) x quantity. Charges: the record's
    own executed orders when its fills are kept (an expiry has no exit order); otherwise the entry as ONE order at the
    average price, labelled an estimate (``order_values_basis``). The settlement's own charge (exercise STT) stays in
    the settlement record. Pure."""
    if record is None or record.get("state") not in (CASH_EXERCISED, EXPIRED_WORTHLESS):
        return None, (record or {}).get("reason") or "the settlement is not a known cash settlement"
    when = parse_at(at)
    avg, qty, part = to_float(pos.get("avg_price")), record.get("quantity"), session_part(pos)
    side = pos.get("side")
    if when is None:
        return None, "the end of the expiry day's trading is not known (calendar unverified)"
    if avg is None or not qty or side not in ("BUY", "SELL"):
        return None, "the leg's average entry, side or quantity is unknown"
    if part is None:
        return None, "what the leg's part exits booked in its last session is unknown"
    sign = 1 if side == "BUY" else -1
    settle = float(record["intrinsic"])
    realised = round(part + sign * (settle - avg) * qty, 2)
    fields: dict[str, Any] = {
        "status": "CLOSED", "closed_at": when.astimezone(timezone.utc).isoformat(), "exit_price": settle,
        "exit_price_basis": EXPIRY_SETTLEMENT, "close_kind": EXPIRY_SETTLEMENT, "realised": realised,
        "unrealised": 0.0, "pnl": 0.0, "leg_pnl": realised, "closed_quantity": qty, "pnl_basis": SETTLED_PNL_BASIS,
        "entry_price": pos.get("entry_price") if to_float(pos.get("entry_price")) is not None else avg}
    kept = isinstance(pos.get("fill_list"), list) and pos.get("order_values") \
        and to_float(pos.get("buy_value")) is not None and to_float(pos.get("sell_value")) is not None
    if not kept:
        value = round(avg * qty, 2)
        fields.update(order_values=[value], buy_value=value if sign == 1 else 0.0,
                      sell_value=0.0 if sign == 1 else value, order_values_basis=ENTRY_CHARGES_ESTIMATE)
    return fields, None


def _physical(out: dict, pos: dict, kind: str) -> dict:
    """A stock option / stock future held into expiry: the delivery obligation, no P&L (the broker's delivery leg)."""
    quantity, side, strike = out["quantity"], out["side"], out["strike"]
    pending = ("settlement pending: the delivery leg comes from the broker's fills / holdings when it arrives; no P&L "
               "is computed for it here")
    if kind == "FUTURE":
        out.update(state=DELIVERY_PENDING, reason=pending,
                   delivery={"direction": "TAKE" if side == "LONG" else "GIVE" if side == "SHORT" else None,
                             "quantity": quantity, "value_at_strike": None, "if": "a stock future held into expiry"})
        return out
    out.update(state=SETTLEMENT_PENDING, reason=pending)
    if side is None or out["option_type"] not in ("CE", "PE") or strike is None:
        return out
    long_call_or_short_put = (out["option_type"] == "CE") == (side == "LONG")
    out["delivery"] = {"direction": "TAKE" if long_call_or_short_put else "GIVE", "quantity": quantity,
                       "value_at_strike": round(strike * quantity, 2) if quantity else None,
                       "if": "exercised / assigned in the money at expiry"}
    # moneyness only from the underlying's quote of the expiry day (indicative: the stock's final settlement price is
    # the exchange's); in the money -> delivery pending; otherwise the broker's reads decide (still pending)
    quote = pos.get("underlying_quote") if isinstance(pos.get("underlying_quote"), dict) else {}
    as_of = parse_at(quote.get("as_of"))
    spot = to_float(quote.get("ltp")) if as_of is not None and as_of.astimezone(IST).date().isoformat() == out["expiry"] \
        else None
    money = fo_settlement.moneyness(out["option_type"], strike, spot)
    if money is not None and money["in_the_money"]:
        out.update(state=DELIVERY_PENDING, intrinsic=money["intrinsic"])
    return out


def net_after_settlement(net: float | None, record: dict | None) -> tuple[float | None, str | None]:
    """The leg's net with its settlement charge taken off: (net, reason when unknown). No record: the net as is."""
    if record is None:
        return net, None
    if record["state"] in (DELIVERY_PENDING, SETTLEMENT_PENDING):
        return None, record["reason"]
    if net is None:
        return None, "the leg's net is unknown"
    if record["charges"] is None:
        return None, record["reason"] or "the settlement charge is unknown"
    return round(net - record["charges"], 2), None
