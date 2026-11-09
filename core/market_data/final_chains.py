"""T-3268 (live 8 Nov, System slow list: /api/oi/analytics/BANKNIFTY 5.9 s, p50 35 ms over 7 reads): the first option
chain / OI-analytics read after the close paid a whole inline Kite build.

Root cause: off-market a held chain is served at once only when it was built after the close that began the quiet
spell (chain_view.serve_window, T-1690); a chain the Recorder built in session is served only LIVE_MAX_AGE_SECONDS
after its build. Nothing rebuilt the chains after the close (the Recorder records only in session; the start-up warm
runs only after a restart), so the first reader past that window waited for the index quote and ~80 option quotes
behind the shared quote budget (BANKNIFTY's chain is the widest: 2.2 s cold, more with the budget busy). Every later
read was served from that reader's build (p50 35 ms).

Now the Recorder prepares them: once the session's bars are final (shared.session.settled_since), every served
symbol's front chain that has no build from after that instant is built once, together (their quote reads share the
T-1716 batches), through the readers' own cache. Those builds are final (build_is_final): served whatever their age
and never rebuilt until the next pre-open, so no reader waits. Once per quiet spell; a failure is logged with its
reason and the first reader builds as before (never hidden, never retried in a loop)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime

import shared.session

log = logging.getLogger(__name__)


async def prepare_final_chains(data, now: datetime, done: datetime | None) -> datetime | None:
    """Build the final chains of this quiet spell once. ``done``: the settled instant already prepared (None at
    first). Returns the settled instant now prepared (``done`` again when nothing was due)."""
    settled = shared.session.settled_since(now)
    if settled is None or settled == done:
        return done
    due = []
    for symbol in sorted(data.symbols):
        key, _ = await data.chain_key(symbol, None)
        built = data._built_wall.get(key)
        if built is None or built < settled:
            due.append(symbol)
    results = await asyncio.gather(*(data.option_chain(s) for s in due), return_exceptions=True)
    for result in results:
        if isinstance(result, asyncio.CancelledError):
            raise result
    failed = {s: f"{type(r).__name__}: {r}"[:200] for s, r in zip(due, results) if isinstance(r, BaseException)}
    if failed:
        log.warning("insight final chains not prepared for %s", ",".join(failed),
                    extra={"log_event": "insight_final_chains_failed", "log_fields": failed})
    return settled
