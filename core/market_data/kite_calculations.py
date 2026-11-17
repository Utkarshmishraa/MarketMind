"""T-2509 / T-3393: the Kite CALCULATIONS MarketMind may send, and the one function that sends them.

Each is a POST only because Kite takes a list of order-shaped objects as a JSON body; each CALCULATES and places,
modifies or cancels nothing, and nothing on the account changes. Primary source for all three: Kite Connect v3 "Margin
calculation" (https://kite.trade/docs/connect/v3/margins/): ``POST /margins/orders`` "Calculates margins for each order
considering the existing positions and open orders" (retrieved 2026-10-31); ``POST /margins/basket`` the margin of a
basket with the spread benefit, ``consider_positions`` and ``mode=compact`` as query values (retrieved 2026-11-12);
``POST /charges/orders`` the virtual contract note: brokerage, STT, exchange, SEBI, stamp duty and GST per order, where
``order_id`` "can be any unique string" so a hypothetical order can be priced (retrieved 2026-11-12).

Sent through market-data's Kite client (``KiteClient._send(..., send=...)``: the session file, the rejected-token
memory, the endpoint-class queue and the shared kite_limiter budget, family ``other``, on the book account's key like
every account read). The guard tests/ops/test_t2498_no_order_path.py allows exactly these paths, named here, and this
file's one POST; nothing else in MarketMind may replace the Kite client's GET."""
from __future__ import annotations

from urllib.parse import urlencode

DOCS = "https://kite.trade/docs/connect/v3/margins/"
TITLE = "Margin calculation - Kite Connect 3 / API documentation"
MARGIN_ORDERS = "/margins/orders"
MARGIN_BASKET = "/margins/basket"
CHARGES_ORDERS = "/charges/orders"
CALCULATIONS = {
    MARGIN_ORDERS: {"source": {"url": DOCS, "title": TITLE, "retrieved": "2026-10-31"},
                    "decision": "owner 31 Oct 2026 (T-2509): allowed in the read-only allowlist; calculation only"},
    MARGIN_BASKET: {"source": {"url": DOCS, "title": TITLE, "retrieved": "2026-11-12"},
                    "decision": "T-3393 (12 Nov 2026 API catalogue): read-only calculation; hedge / spread margin"},
    CHARGES_ORDERS: {"source": {"url": DOCS, "title": TITLE, "retrieved": "2026-11-12"},
                     "decision": "T-3393 (12 Nov 2026 API catalogue): read-only calculation; virtual contract note"},
}


async def calculate(kite, path: str, orders: list[dict], query: dict | None = None, account: str | None = None):
    """Kite's ``data`` for one approved calculation of ``orders``; raises ValueError for any other path and the Kite
    client's KiteError when Kite cannot answer. T-3849: ``account`` sends it on that account's own key only."""
    if path not in CALCULATIONS:
        raise ValueError(f"not an approved Kite calculation: {path}")
    suffix = f"?{urlencode(query)}" if query else ""

    async def send(client, url, headers):
        return await client.post(url + suffix, json=orders, headers=headers)
    return kite._answer(*await (kite._send(path, send=send) if account is None
                                else kite._send(path, send=send, account=account)))
