"""What kind of row a Desk idea row is (split from ideas.ideas.desk_action, T-4133): its kind (OPTION / FUTURE / EQUITY),
its asset lane (index option, stock option, stock, other), its side sign and its contract key, plus the two small
formatters every Desk rule shares. Logic role: pure functions of the row dict; no I/O, no clock."""
from __future__ import annotations

from datetime import datetime
from ideas.clock import ist_hhmm


QUOTED_KINDS = ("OPTION", "FUTURE")   # judged on the live bid / ask of their contract


def _price(value: float) -> str:
    return f"{value:,.2f}"


def _hhmm(value) -> str | None:
    """HH:MM IST of an ISO time (ideas.clock.ist_hhmm, the one formatter); None when it is not one."""
    try:
        return ist_hhmm(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except (TypeError, ValueError):
        return None


def _pay(item: dict) -> dict:
    return item.get("payload") if isinstance(item.get("payload"), dict) else {}


def kind_of(item: dict) -> str:
    """OPTION / FUTURE / EQUITY / the card's own kind word (upper case); '' when the card names none."""
    pay = _pay(item)
    kind = str(pay.get("kind") or "").upper()
    if kind.startswith("OPTION") or item.get("category") in ("OPTION_IDEA", "OPTION_SELL_IDEA"):
        return "OPTION"
    if item.get("category") == "STOCK_IDEA" or kind in ("STOCK", "EQUITY", "CASH"):
        return "EQUITY"
    return kind


# T-2951 (T-2737 owner-vs-system study 5 Nov: 19 index option ideas among 824 stock-option ideas in 1,853 records, and
# the owner's profit came from NIFTY): every Desk row says its asset lane, so index option ideas get their own group in
# the Ideas list and their own why-none counts and are never buried under stock options.
INDEX_OPTION, STOCK_OPTION, STOCK, OTHER = "INDEX_OPTION", "STOCK_OPTION", "STOCK", "OTHER"


ASSET_LANES = (INDEX_OPTION, STOCK_OPTION, STOCK, OTHER)


ASSET_LANE_WORDS = {INDEX_OPTION: "index options", STOCK_OPTION: "stock options", STOCK: "stocks", OTHER: "other"}


def asset_lane(item: dict) -> str:
    """INDEX_OPTION / STOCK_OPTION (an option or future idea on an index or a stock: its underlying, else its symbol,
    through the one index-name home shared.contracts.kite_names), STOCK (an equity idea) or OTHER (an index plan, a
    notice)."""
    from shared.contracts.kite_names import is_index
    kind = kind_of(item)
    if kind == "EQUITY":
        return STOCK
    if kind not in QUOTED_KINDS:
        return OTHER
    pay = _pay(item)
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    name = contract.get("underlying") or pay.get("symbol") or item.get("symbol")
    return INDEX_OPTION if is_index(str(name or "")) else STOCK_OPTION


def sign_of(item: dict) -> int:
    """+1 for a long (BUY), -1 for a short (SELL / SHORT / an option-selling marker): every distance is side-signed."""
    pay = _pay(item)
    short = (str(pay.get("position") or "").upper() == "SHORT" or item.get("category") == "OPTION_SELL_IDEA"
             or str(pay.get("kind") or "").upper() == "OPTION_SELL" or str(pay.get("side") or "").upper() in ("SELL", "SHORT"))
    return -1 if short else 1


def contract_key(item: dict) -> str | None:
    """T-4054 (owner 17 Nov 2026: one contract = one card and one alert): the key of an idea row's contract and side,
    'SAGILITY26NOV45CE:BUY' (a cash idea: its symbol). None when the row names no contract (nothing is merged on a guess)."""
    pay = _pay(item)
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    top = item.get("contract") if isinstance(item.get("contract"), dict) else {}
    name = contract.get("tradingsymbol") or top.get("tradingsymbol")
    if not name and kind_of(item) == "EQUITY":
        name = pay.get("symbol") or item.get("symbol")
    return f"{str(name).upper()}:{'SELL' if sign_of(item) < 0 else 'BUY'}" if name else None
