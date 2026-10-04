from datetime import datetime, timedelta, timezone
import httpx
import pytest
from market_contracts.trades import TrackedSetup
from trade_tracker.storage import TradeRepository
from trade_tracker.monitor import poll_once


def accepted(tmp_path,now):
    repo=TradeRepository(tmp_path/'tracker.db');repo.initialize()
    setup=TrackedSetup(trade_id='test',forecast_id='forecast',decision_id='decision',underlying='NIFTY',
        instrument_token='123',provider_symbol='NFO:TESTCE',option_type='CE',strike=23000,
        expiry=now+timedelta(days=1),triggered_at=now-timedelta(minutes=5),entry=100,stop=80,
        target_1=120,target_2=140,underlying_invalidation=22900,lot_size=1,mode='PAPER')
    repo.accept_setup(setup)
    return repo,setup


@pytest.mark.asyncio
async def test_monitor_targets_and_restores_after_outage(tmp_path):
    now=datetime.now(timezone.utc);repo,setup=accepted(tmp_path,now)
    async def down(request):return httpx.Response(503)
    async with httpx.AsyncClient(transport=httpx.MockTransport(down)) as client:
        await poll_once(repo,client,'http://localhost:8001',now)
    assert repo.tracked_trades()[0]['state']=='DATA_DEGRADED'
    async def up(request):
        return httpx.Response(200,json={'event_id':'quote','observed_at':now.isoformat(),
            'instrument_token':'123','provider_symbol':setup.provider_symbol,'underlying':'NIFTY',
            'premium':141,'spot':23100,'quality':'VALID','mode':'LIVE'})
    restarted=TradeRepository(repo.database_path)
    async with httpx.AsyncClient(transport=httpx.MockTransport(up)) as client:
        await poll_once(restarted,client,'http://localhost:8001',now)
    assert restarted.tracked_trades()[0]['state']=='TARGET_2_HIT'


@pytest.mark.asyncio
async def test_monitor_expires_without_fabricating_quote(tmp_path):
    now=datetime.now(timezone.utc);repo,setup=accepted(tmp_path,now)
    async def forbidden(request):raise AssertionError('No quote required for expiry')
    async with httpx.AsyncClient(transport=httpx.MockTransport(forbidden)) as client:
        await poll_once(repo,client,'http://localhost:8001',setup.expiry+timedelta(seconds=1))
    event=repo.pending_notifications()[0]
    assert event['event_type']=='EXPIRED'
    assert event['price_available'] is False
    assert 'premium' not in event
