"""Autonomous monitoring of accepted trades through Orchestrator's read-only API."""
from datetime import datetime, timezone
from urllib.parse import urlparse
from market_contracts.trades import EquityIdea, PriceObservation, TrackedSetup
from trade_tracker.lifecycle import equity_quote_problem


async def poll_equity_once(repo, client, base, now=None):
    """Check live prices for active equity ideas; emit state-change events."""
    now = now or datetime.now(timezone.utc)
    parsed = urlparse(base)
    if parsed.hostname not in {'localhost', '127.0.0.1', '::1'} or parsed.scheme not in {'http', 'https'}:
        raise ValueError('Tracker uses a configured local Orchestrator only')
    terminal = {'TARGET_HIT', 'STOP_HIT', 'CLOSED'}
    for row in repo.tracked_equity_setups():
        if row['state'] in terminal:
            continue
        setup = EquityIdea.model_validate(row['setup'])
        try:
            response = await client.get(base + '/api/orchestrator/equity-quote',
                                        params={'instrument_token': setup.instrument_token,
                                                'symbol': setup.symbol})
            response.raise_for_status()
            data = response.json()
            observed_at = datetime.fromisoformat(str(data['observed_at']).replace('Z', '+00:00'))
            # T-222 (F-05-4): same guard as options; a stale/invalid quote degrades, never targets or stops.
            problem = equity_quote_problem(setup, observed_at, data.get('quality'), data.get('mode'), now)
            if problem:
                repo.equity_monitoring_state(setup.idea_id, 'DATA_DEGRADED', now, problem)
                continue
            # Compare with the previous quote's own time; a repeated quote is not a new observation.
            if row['last_observed_at'] and observed_at <= datetime.fromisoformat(
                    row['last_observed_at'].replace('Z', '+00:00')):
                continue
            repo.observe_equity(setup.idea_id, float(data['price']), data['event_id'], now, observed_at)
        except Exception as error:
            repo.equity_monitoring_state(setup.idea_id, 'DATA_DEGRADED', now, type(error).__name__)


async def poll_once(repo,client,base,now=None):
    now=now or datetime.now(timezone.utc)
    parsed=urlparse(base)
    if parsed.hostname not in {'localhost','127.0.0.1','::1'} or parsed.scheme not in {'http','https'}:
        raise ValueError('Tracker uses a configured local Orchestrator only')
    terminal={'TARGET_2_HIT','STOP_HIT','INVALIDATED','EXPIRED'}
    for row in repo.tracked_trades():
        if row['state'] in terminal:
            continue
        setup=TrackedSetup.model_validate(row['setup'])
        if now>=setup.expiry:
            repo.monitoring_state(setup.trade_id,'EXPIRED',now,'CONTRACT_EXPIRED')
            continue
        try:
            response=await client.get(base+'/api/orchestrator/tracker-quote',params={'instrument_token':setup.instrument_token,'provider_symbol':setup.provider_symbol,'underlying':setup.underlying,'option_type':setup.option_type,'expiry':setup.expiry.date().isoformat()})
            response.raise_for_status()
            observation=PriceObservation.model_validate(response.json())
            # Repeated timestamps do not invent a new price observation.
            if row['last_observed_at'] and observation.observed_at<=datetime.fromisoformat(row['last_observed_at']):
                continue
            repo.observe(setup.trade_id,observation,now)
        except Exception as error:
            repo.monitoring_state(setup.trade_id,'DATA_DEGRADED',now,type(error).__name__)
