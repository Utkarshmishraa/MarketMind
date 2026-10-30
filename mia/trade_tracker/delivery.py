"""T-2389: equity delivery (CNC) quantity that belongs to HOLDINGS, not to a trade (owner 30 Oct 08:20: "my equity trade
from yesterday is showing as open trade").

Kite Connect v3 (https://kite.trade/docs/connect/v3/orders/, retrieved 2026-10-30): product CNC is "Cash & Carry for
equity", i.e. delivery: a CNC equity sale delivers shares the account holds, so a CNC equity row can never be a short.
Kite's positions (https://kite.trade/docs/connect/v3/portfolio/, retrieved 2026-10-30): `quantity` "Quantity held",
`overnight_quantity` "Quantity held previously and carried forward over night"; holdings: `average_price` "Average price
at which the net holding quantity was acquired", `used_quantity` "Quantity sold from the net holding quantity".

Live 29 Oct (JPL): Kite positions CNC quantity -6 at avg 1420 = 6 shares sold from a holding of 6 at avg 1119. The
Tracker read every non-zero positions row as an open trade by its sign, so the sale was an OPEN SHORT on Trades and the
Desk. The rules here (one place; every Tracker path asks them):

  * trade_quantity: the part of a row that is a TRADE. Equity delivery: what was bought today and is still held
    (net - overnight, never below 0); every other segment (MIS, NRML, F&O, BO/CO) its net quantity, as before.
  * sold_from_holdings: the delivery quantity sold today beyond today's buys (overnight - net, never below 0). It is
    closed the moment it is sold, from the holding's average (``holding_carry``): a CLOSED "sold from holdings" leg.
  * A delivery buy still held on a later session is the account's holding (status MOVED_TO_HOLDINGS), not an open
    trade and never a made-up exit.
Pure functions; the holdings read itself is the server's (GET /zerodha/holdings)."""
from __future__ import annotations

SOLD_FROM_HOLDINGS = "SOLD_FROM_HOLDINGS"
MOVED_TO_HOLDINGS = "MOVED_TO_HOLDINGS"           # record status: the bought shares are now the account's holding
HOLDINGS_AVERAGE_BASIS = "KITE_HOLDINGS_AVERAGE"   # carry (entry) price = the holding's average from the server's read
HOLDINGS_AVERAGE_UNKNOWN = "HOLDINGS_AVERAGE_UNKNOWN"
HOLDINGS_PATH = "/zerodha/holdings"


def _int(value) -> int:
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and number not in (float("inf"), float("-inf")) else None


def is_delivery(row: dict) -> bool:
    """An equity delivery (CNC) row or record."""
    return str(row.get("kind") or "").upper() == "EQUITY" and str(row.get("product") or "").upper() == "CNC"


def trade_quantity(row: dict) -> int:
    """The signed quantity of a positions row that is a trade (module doc)."""
    qty = _int(row.get("quantity"))
    if not is_delivery(row):
        return qty
    return max(0, qty - _int(row.get("overnight_quantity")))


def sold_from_holdings(row: dict) -> int:
    """The delivery quantity of a positions row sold from the account's holdings (0 for every other segment)."""
    if not is_delivery(row):
        return 0
    return max(0, _int(row.get("overnight_quantity")) - _int(row.get("quantity")))


def holding_for(row: dict, holdings: list[dict] | None) -> dict | None:
    """The server's holding of the row's share (same symbol; the same exchange first: demat shares are not per
    exchange)."""
    symbol = str(row.get("tradingsymbol") or "").upper()
    mine = [h for h in holdings or [] if isinstance(h, dict) and str(h.get("symbol") or "").upper() == symbol]
    same = [h for h in mine if str(h.get("exchange") or "").upper() == str(row.get("exchange") or "").upper()]
    return (same or mine or [None])[0]


def holding_carry(row: dict, holdings: list[dict] | None, read_error: str | None = None) -> dict | None:
    """The quantity sold from holdings, priced at the holding's average: {quantity, price, basis, reason, holding}.
    None when the row sold nothing from holdings. The holding must cover the sale (held now + sold, not settled);
    otherwise, or when the read failed, the price is unknown with the reason (the sale's P&L is then unknown, never a
    guess and never an open short)."""
    qty = sold_from_holdings(row)
    if not qty:
        return None

    def unknown(reason: str, holding: dict | None = None) -> dict:
        return {"quantity": qty, "price": None, "basis": HOLDINGS_AVERAGE_UNKNOWN, "reason": reason, "holding": holding}

    if read_error:
        return unknown(f"the server's holdings read failed ({read_error})")
    holding = holding_for(row, holdings)
    if holding is None:
        return unknown(f"the server's holdings read has no {row.get('tradingsymbol')} holding")
    held, sold = _num(holding.get("quantity")), _num(holding.get("soldQuantity")) or 0.0
    avg = _num(holding.get("avgPrice"))
    facts = {"quantity": held, "sold_quantity": sold, "average_price": avg, "exchange": holding.get("exchange")}
    if held is None or held + sold < qty:
        return unknown(f"the holding ({held} held + {sold:g} sold) does not cover the {qty} shares sold", facts)
    if avg is None or avg <= 0:
        return unknown("the holding's average price is unknown", facts)
    return {"quantity": qty, "price": avg, "basis": HOLDINGS_AVERAGE_BASIS, "reason": None, "holding": facts}
