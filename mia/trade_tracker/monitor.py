"""Autonomous monitoring of accepted trades through Orchestrator's read-only API.

Time-awareness audit G5 #5: the quote loop asked the Orchestrator for every tracked item's quote every 2 s around the
clock (~1,800 reads an hour per item at night and all weekend, each one marking the item DATA_DEGRADED because the
quote routes answer only in an active session). Now a pass made while the market is quiet (``quiet``: the
market_schedule.quiet_since instant, no price can move until the next pre-open) reads no quote: the last observation
stands, labelled "market closed" (``price_state``); expiry checks still run (they need no quote)."""
import asyncio
import os
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import market_schedule
from market_contracts.session_date import IST   # the one IST (was a second copy here)
from market_contracts.trades import EquityIdea, PriceObservation, TrackedSetup
from trade_tracker.lifecycle import equity_quote_problem, quote_max_age_seconds
from trade_tracker.live_ticks import PRICE_STATES

LIVE, _LAST_TRADE, DELAYED, MARKET_CLOSED = PRICE_STATES   # the one wording (live_ticks, T-1523)


class QuoteCache:
    """T-374 (M-005): GET results shared for `ttl` seconds per (path, params) and coalesced while in flight, so N tracked
    items on one symbol cost one Kite quote, and a failed fetch is never cached."""

    def __init__(self, ttl: float | None = None):
        try:
            self.ttl = float(os.getenv("TRACKER_QUOTE_CACHE_SECONDS", "") or 2.0) if ttl is None else ttl
        except ValueError:
            self.ttl = 2.0
        self._items: dict = {}
        self._flights: dict = {}

    async def get_json(self, client, url, params):
        key = (url, tuple(sorted((k, str(v)) for k, v in params.items())))
        hit = self._items.get(key)
        if hit and time.monotonic() - hit[0] < self.ttl:
            return hit[1]
        flight = self._flights.get(key)
        if flight is None:
            async def fetch():
                response = await client.get(url, params=params)
                response.raise_for_status()
                return response.json()
            flight = asyncio.ensure_future(fetch())
            self._flights[key] = flight
            flight.add_done_callback(lambda _f, k=key: self._flights.pop(k, None))
        data = await asyncio.shield(flight)
        self._items[key] = (time.monotonic(), data)
        if len(self._items) > 256:
            self._items.clear()
        return data


def intraday_end(triggered: datetime) -> datetime:
    """When an INTRADAY equity idea triggered at ``triggered`` ends: the CM_CAS continuous close of its IST trading
    day from config/session_schedule.yaml (time-awareness audit G5 #4: it ran to the calendar date change, so an
    intraday idea was still watched for 8 hours after the close). A day without a schedule row ends at midnight."""
    day = triggered.astimezone(IST).date()
    sched = market_schedule.load()
    end = sched.at(day, sched.close_time(day, "CM_CAS"))
    return end if end is not None else datetime.combine(day + timedelta(days=1), datetime.min.time(), IST)


def price_state(row: dict, now: datetime, quiet: datetime | None) -> str:
    """The Tracker's price-state word (live_ticks.PRICE_STATES) of a tracked item's last observation: "market closed"
    while the market is quiet, "live" while the last quote is within the quote age, else "delayed"."""
    if quiet is not None:
        return MARKET_CLOSED
    raw = row.get("last_observed_at")
    try:
        at = datetime.fromisoformat(str(raw).replace("Z", "+00:00")) if raw else None
    except ValueError:
        at = None
    if at is None or at.tzinfo is None:
        return DELAYED
    return LIVE if 0 <= (now - at).total_seconds() <= quote_max_age_seconds() else DELAYED


def equity_expired(setup, now) -> str | None:
    """INTRADAY ideas end at their trading day's close (``intraday_end``); every other horizon after
    TRACKER_EQUITY_MAX_AGE_DAYS (default 10)."""
    triggered = setup.triggered_at
    if str(setup.horizon).upper() == "INTRADAY":
        return "INTRADAY_SESSION_ENDED" if now >= intraday_end(triggered) else None
    try:
        days = float(os.getenv("TRACKER_EQUITY_MAX_AGE_DAYS", "") or 10)
    except ValueError:
        days = 10.0
    return "MAX_AGE_REACHED" if now - triggered > timedelta(days=days) else None



def trusted_orchestrator(base: str) -> bool:
    """The Orchestrator the Tracker may call: loopback, or exactly the host configured in ORCHESTRATOR_API_BASE_URL /
    ORCHESTRATOR_URL (Docker's service name 'decisions'). 18 Oct 2026: the loopback-only check refused the Docker
    service name, so both quote monitors failed every 2 s since the move to Docker and never checked stops or targets."""
    parsed = urlparse(base)
    if parsed.scheme not in {'http', 'https'} or not parsed.hostname:
        return False
    allowed = {'localhost', '127.0.0.1', '::1'}
    for name in ('ORCHESTRATOR_API_BASE_URL', 'ORCHESTRATOR_URL'):
        host = urlparse(os.getenv(name, '') or '').hostname
        if host:
            allowed.add(host)
    return parsed.hostname in allowed

async def poll_equity_once(repo, client, base, now=None, cache=None, quiet=None):
    """Check live prices for active equity ideas; emit state-change events. ``quiet`` (market_schedule.quiet_since of
    ``now``): the market is closed, so no quote is read and the last observation stands."""
    now = now or datetime.now(timezone.utc)
    parsed = urlparse(base)
    if not trusted_orchestrator(base):
        raise ValueError('Tracker uses a configured local Orchestrator only')
    terminal = {'TARGET_HIT', 'STOP_HIT', 'CLOSED', 'EXPIRED'}
    for row in await asyncio.to_thread(repo.tracked_equity_setups):   # T-374 (M-003): SQLite off the loop
        if row['state'] in terminal:
            continue
        setup = EquityIdea.model_validate(row['setup'])
        expired = equity_expired(setup, now)
        if expired:
            await asyncio.to_thread(repo.expire_equity, setup.idea_id, now, expired)
            continue
        if quiet is not None:
            continue
        try:
            params = {'instrument_token': setup.instrument_token, 'symbol': setup.symbol}
            if cache is not None:
                data = await cache.get_json(client, base + '/api/orchestrator/equity-quote', params)
            else:
                response = await client.get(base + '/api/orchestrator/equity-quote', params=params)
                response.raise_for_status()
                data = response.json()
            observed_at = datetime.fromisoformat(str(data['observed_at']).replace('Z', '+00:00'))
            # T-222 (F-05-4): same guard as options; a stale/invalid quote degrades, never targets or stops.
            problem = equity_quote_problem(setup, observed_at, data.get('quality'), data.get('mode'), now)
            if problem:
                await asyncio.to_thread(repo.equity_monitoring_state, setup.idea_id, 'DATA_DEGRADED', now, problem)
                continue
            # Compare with the previous quote's own time; a repeated quote is not a new observation.
            if row['last_observed_at'] and observed_at <= datetime.fromisoformat(
                    row['last_observed_at'].replace('Z', '+00:00')):
                continue
            await asyncio.to_thread(repo.observe_equity, setup.idea_id, float(data['price']), data['event_id'], now, observed_at)
        except Exception as error:
            await asyncio.to_thread(repo.equity_monitoring_state, setup.idea_id, 'DATA_DEGRADED', now, type(error).__name__)


async def poll_once(repo,client,base,now=None,cache=None,quiet=None):
    """Option trades: as poll_equity_once (``quiet``: no quote read while the market is closed)."""
    now=now or datetime.now(timezone.utc)
    parsed=urlparse(base)
    if not trusted_orchestrator(base):
        raise ValueError('Tracker uses a configured local Orchestrator only')
    terminal={'TARGET_2_HIT','STOP_HIT','INVALIDATED','EXPIRED'}
    for row in await asyncio.to_thread(repo.tracked_trades):
        if row['state'] in terminal:
            continue
        setup=TrackedSetup.model_validate(row['setup'])
        if now>=setup.expiry:
            await asyncio.to_thread(repo.monitoring_state,setup.trade_id,'EXPIRED',now,'CONTRACT_EXPIRED')
            continue
        if quiet is not None:
            continue
        try:
            params={'instrument_token':setup.instrument_token,'provider_symbol':setup.provider_symbol,'underlying':setup.underlying,'option_type':setup.option_type,'expiry':setup.expiry.date().isoformat()}
            if cache is not None:
                payload=await cache.get_json(client,base+'/api/orchestrator/tracker-quote',params)
            else:
                response=await client.get(base+'/api/orchestrator/tracker-quote',params=params)
                response.raise_for_status()
                payload=response.json()
            observation=PriceObservation.model_validate(payload)
            # Repeated timestamps do not invent a new price observation.
            if row['last_observed_at'] and observation.observed_at<=datetime.fromisoformat(row['last_observed_at']):
                continue
            await asyncio.to_thread(repo.observe,setup.trade_id,observation,now)
        except Exception as error:
            await asyncio.to_thread(repo.monitoring_state,setup.trade_id,'DATA_DEGRADED',now,type(error).__name__)
