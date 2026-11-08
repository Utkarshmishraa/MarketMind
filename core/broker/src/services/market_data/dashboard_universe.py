"""T-3268: the Dashboard's company map in ONE read. The page read the index's member list, waited for it, then read the
members' quotes in 50-symbol batches (a chain of two round trips). This answers both at once: the member list
(dashboard_market.members, the one owner) and every batch of quotes (dashboard_market.quotes, with its kept answers),
the batches read side by side. A batch that cannot be read says why (``failed``); it never empties the map."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from src.services.market_data import dashboard_market

BATCH = 50   # dashboard_market.quotes' largest batch
_POOL = ThreadPoolExecutor(max_workers=10, thread_name_prefix='dashboard-universe')   # NIFTY 500 = 10 batches


def _batch(symbols):
    try:
        return dashboard_market.quotes(symbols)
    except Exception as error:   # noqa: BLE001 - one batch's failure is named in its own row, the others still answer
        return {'quotes': [], 'failed': str(error) or type(error).__name__}


def universe(symbol):
    """The member list of ``symbol`` plus its members' quote batches: {members..., 'quote_batches': [{quotes, error?,
    failed?}]}. MembersUnavailable propagates (the route answers 503 with its reason)."""
    membership = dashboard_market.members(symbol)
    names = [row['provider_symbol'] for row in membership.get('members') or [] if row.get('provider_symbol')]
    chunks = [names[i:i + BATCH] for i in range(0, len(names), BATCH)]
    return {**membership, 'quote_batches': list(_POOL.map(_batch, chunks))}
