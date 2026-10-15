"""Product policies (master prompt 6.5): the same underlying signal is judged separately per product. They share the
signal, never a trading policy. Option selling is not enabled (defined-risk structures, margin and tail risk are not
modelled yet). Contract selection for CE/PE buying stays a separate decision (6.7): the Orchestrator's contract guide
evaluates the listed contract when the signal reaches it; nothing here picks a strike."""
from __future__ import annotations

from typing import Iterable


def instrument_class(symbol: str, kind: str | None) -> str:
    """INDEX or STOCK from the engine universe's own kind (never guessed from the name when the kind is known)."""
    if kind in ("INDEX", "STOCK"):
        return kind
    return "INDEX" if symbol.replace("_", " ").upper().startswith("NIFTY") else "STOCK"


def product_views(symbol: str, kind: str | None, direction: str, horizon: str, products: Iterable[str],
                  option_indices: Iterable[str]) -> dict:
    """Per product: eligible yes/no with the reason; LONG maps to CE and SHORT to PE for option buying."""
    cls = instrument_class(symbol, kind)
    label = symbol.replace("_", " ").upper()
    wanted = set(products)
    views: dict = {}
    if "OPTION_BUYING" in wanted:
        if cls == "INDEX" and label not in {i.upper() for i in option_indices}:
            views["OPTION_BUYING"] = {"eligible": False, "reason": "index without listed index options"}
        else:
            views["OPTION_BUYING"] = {"eligible": True, "right": "CE" if direction == "LONG" else "PE",
                                      "reason": "underlying signal only; contract chosen separately (spread, OI, IV, "
                                                "theta, expiry, costs) and not proven profitable"}
    if "STOCK" in wanted:
        if cls == "INDEX":
            views["STOCK"] = {"eligible": False, "reason": "an index is not a tradable stock"}
        else:
            views["STOCK"] = {"eligible": True, "side": "BUY" if direction == "LONG" else "SELL (intraday only)",
                              "overnight": horizon != "INTRADAY",
                              "reason": "structure signal; liquidity and sizing are checked before any approval"}
    views["OPTION_SELLING"] = {"eligible": False, "reason": "NOT_ENABLED: defined-risk selling policy not built"}
    return views
