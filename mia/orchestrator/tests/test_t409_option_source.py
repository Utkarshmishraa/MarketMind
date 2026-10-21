"""T-409: NIFTY option evidence (premium, bid/ask spread, OI, volume) is read only from MIA's Kite-built Insight data
service on loopback (:8004). Owner 20 Oct: INSIGHT_DATA_BASE_URL (Settings.insight_data_url) is the one Insight setting;
the remote reference feed and its INSIGHT_API_BASE_URL are retired, and a non-local address is refused.

Live evidence (decision evidence 5-7 Oct 2026, every NIFTY cycle): insight_option_evidence = UNAVAILABLE
'Insight option chain failed: Provider returned HTTP 404' -> OPTION_PREMIUM/SPREAD/OI/VOLUME_UNAVAILABLE, while :8004
recorded a full NIFTY chain every session minute. The old code sent the request to
`insight_option_base_url or insight_base_url`. All payloads below are SIMULATED; no network is used."""
import asyncio
from dataclasses import replace
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import httpx

from orchestrator import pipeline
from orchestrator.candles import Candle, CandleManager
from orchestrator.direction import DirectionBias
from orchestrator.forecast import ForecastEngine
from orchestrator.instruments import IST, insight_contract_fetch
from orchestrator.levels import LevelTracker
from orchestrator.providers import INSIGHT_DATA_DEFAULT, ProviderManager, insight_data_base
from orchestrator.risk import RiskEngine
from orchestrator.storage import Repository
from orchestrator.tests.test_contract_facts_refresh import _fresh_nifty_store
from orchestrator.tests.test_runtime import make_settings

REMOTE = "http://137.23.42.11:8000"   # the remote reference feed from deploy/env/orchestrator.env.example
OPTION_CODES = ('OPTION_PREMIUM_UNAVAILABLE', 'OPTION_SPREAD_UNAVAILABLE', 'OPTION_OI_UNAVAILABLE',
                'OPTION_VOLUME_UNAVAILABLE')


def _chain(now, close):
    """SIMULATED :8004 chain in the live row shape seen on 8 Oct (lastPrice, bidprice, askPrice, units)."""
    atm = int(round(close / 50) * 50)
    expiry = (now + timedelta(days=1)).date().isoformat()
    return atm, {'symbol': 'NIFTY', 'source': 'KITE_LIVE', 'timestamp': now.isoformat(), 'expiry': expiry,
                 'strike_step': 50.0, 'lot_size': 65, 'atm_strike': float(atm),
                 'strikes': [{'strikePrice': float(atm + k * 50), 'expiryDate': expiry,
                              'CE': {'openInterest': 3278015, 'totalTradedVolume': 47161335, 'lastPrice': 135.35,
                                     'bidprice': 135.35, 'askPrice': 135.95},
                              'PE': {'openInterest': 2293915, 'totalTradedVolume': 109327205, 'lastPrice': 151.5,
                                     'bidprice': 151.5, 'askPrice': 152.25}}
                             for k in range(-20, 21)]}


def _run(tmp_path, monkeypatch, settings):
    now = datetime.now(IST)
    candles = [Candle(now - timedelta(minutes=5 * (100 - i)), now - timedelta(minutes=5 * (99 - i)),
                      25000 + i, 25002 + i, 24998 + i, 25001 + i, 1000, True, "5m") for i in range(90)]
    atm, chain = _chain(now, candles[-1].close)
    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(f"{request.url.scheme}://{request.url.netloc.decode()}{request.url.path}")
        if request.url.host == "127.0.0.1" and request.url.port == 8004 \
                and request.url.path == "/api/market/option-chain/NIFTY":
            return httpx.Response(200, json=chain)
        return httpx.Response(404, json={"detail": "Not Found"})   # what the 5-7 Oct cycles received

    store = _fresh_nifty_store()
    real = pipeline.determine_direction
    monkeypatch.setattr(pipeline, 'determine_direction', lambda **kw: replace(real(**kw), bias=DirectionBias.CE_BIAS))
    monkeypatch.setattr(pipeline, 'get_contract_facts', lambda: store)
    repo = Repository(tmp_path / 'pipe.db')
    repo.initialize()

    async def go():
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        manager = ProviderManager(settings, repo, client)
        with patch("orchestrator.pipeline.fetch_zerodha_candles", AsyncMock(return_value=candles)), \
             patch("orchestrator.pipeline.fetch_zerodha_batch_quotes", AsyncMock(return_value=[])):
            try:
                return await pipeline.run_analysis(http_client=client, settings=settings, repo=repo,
                                                   candle_manager=CandleManager(), forecast_engine=ForecastEngine(),
                                                   risk_engine=RiskEngine(contract_facts=store),
                                                   level_tracker=LevelTracker(), provider_agreement=True,
                                                   provider_manager=manager)
            finally:
                await client.aclose()
    return asyncio.run(go()), requested


def test_option_evidence_comes_from_loopback_data_service_not_the_remote_feed(tmp_path, monkeypatch):
    # a non-local Insight address (the 5-7 Oct remote shape) is refused: the local data service answers
    settings = replace(make_settings(tmp_path / 'pipe.db'), insight_data_url=REMOTE)
    result, requested = _run(tmp_path, monkeypatch, settings)
    chain_calls = [u for u in requested if '/option-chain/' in u]
    assert chain_calls == [f"{INSIGHT_DATA_DEFAULT}/api/market/option-chain/NIFTY"], chain_calls
    evidence = result['insight_option_evidence']
    assert evidence['status'] == 'VALID', evidence
    assert evidence['premium'] == 135.35 and evidence['bid_ask_spread_pct'] is not None
    assert evidence['volume_lots'] == 47161335 / 65   # T-345: units -> lots
    assert not set(OPTION_CODES) & set(result['risk']['blocks'])
    # U1 (user 8 Oct 2026): the pipeline is the market-context card and has no option plan by design; the plan codes
    # are no longer reported as if a trade engine were failing.
    assert not {'OPTION_STOP_UNAVAILABLE', 'OPTION_TARGET_UNAVAILABLE'} & set(result['risk']['blocks'])
    assert result['risk']['entry_plan'].startswith('NONE_BY_DESIGN')


def test_explicit_loopback_option_base_is_used_and_non_loopback_is_refused(tmp_path):
    base = make_settings(tmp_path / 'x.db')
    assert insight_data_base(replace(base, insight_data_url="http://127.0.0.1:9104/")) == "http://127.0.0.1:9104"
    assert insight_data_base(replace(base, insight_data_url=REMOTE)) == INSIGHT_DATA_DEFAULT
    assert insight_data_base(replace(base, insight_data_url="")) == INSIGHT_DATA_DEFAULT


def test_contract_facts_fetch_uses_the_same_loopback_base(tmp_path):
    seen = []

    class Manager:
        settings = replace(make_settings(tmp_path / 'x.db'), insight_data_url=REMOTE)

        async def _get_json(self, url):
            seen.append(url)
            return {}
    asyncio.run(insight_contract_fetch(Manager())('NIFTY'))
    assert seen == [f"{INSIGHT_DATA_DEFAULT}/api/instruments/NIFTY"]
