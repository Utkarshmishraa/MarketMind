"""SIMULATED schemas representing the public Insight option-chain contract."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from orchestrator.insight_options import option_metrics
from orchestrator.providers import ProviderManager
from orchestrator.storage import Repository
from orchestrator.tests.test_runtime import make_settings

NOW = datetime(2026, 10, 5, 4, tzinfo=timezone.utc)


def payload():
    return {'symbol':'NIFTY', 'source':'NSE_LIVE', 'timestamp':NOW.isoformat(),
            'expiry':'2026-10-06', 'strikes':[{'strikePrice':22400, 'expiryDate':'2026-10-06',
            'CE':{'openInterest':0, 'totalTradedVolume':0},
            'PE':{'openInterest':20, 'totalTradedVolume':30}}]}


def test_actual_schema_and_zero_values():
    result = option_metrics(payload(), 22400, 'CE', now=NOW)
    assert result['open_interest'] == result['volume'] == 0
    assert result['expiry'] == '2026-10-06'
    assert option_metrics(payload(), 22400, 'PE', now=NOW)['volume'] == 30


@pytest.mark.parametrize('field,value', [('symbol','BANKNIFTY'), ('source','MARKET_CLOSED'),
    ('source','UNKNOWN_LIVE'), ('timestamp',None), ('timestamp','2026-10-05T04:00:00'),
    ('timestamp',(NOW-timedelta(seconds=61)).isoformat()),
    ('timestamp',(NOW+timedelta(seconds=6)).isoformat())])
def test_rejects_untimed_or_unverified_feed(field, value):
    data = payload(); data[field] = value
    with pytest.raises(ValueError):
        option_metrics(data, 22400, 'CE', now=NOW)


def test_no_first_strike_substitution_or_duplicate_atm():
    data = payload()
    with pytest.raises(ValueError, match='exactly one'):
        option_metrics(data, 22500, 'CE', now=NOW)
    data['strikes'].append(deepcopy(data['strikes'][0]))
    with pytest.raises(ValueError, match='exactly one'):
        option_metrics(data, 22400, 'CE', now=NOW)


@pytest.mark.parametrize('field,value', [('strikePrice',22500), ('strikePrice',True),
                                      ('expiryDate','2026-10-13')])
def test_nested_contract_identifiers_must_match(field, value):
    data=payload(); data['strikes'][0]['CE'][field]=value
    with pytest.raises(ValueError):
        option_metrics(data, 22400, 'CE', now=NOW)


def test_explicit_payload_expiry_must_match_row():
    data=payload(); data['expiry']='2026-10-13'
    with pytest.raises(ValueError,match='expiry identifiers'):
        option_metrics(data,22400,'CE',now=NOW)


@pytest.mark.parametrize('expiry', ['CURRENT', '2026-10-01', None])
def test_requires_real_unexpired_expiry(expiry):
    data = payload(); data['expiry'] = expiry; data['strikes'][0]['expiryDate'] = expiry
    with pytest.raises(ValueError, match='expiry'):
        option_metrics(data, 22400, 'CE', now=NOW)


@pytest.mark.parametrize('value', [True, -1, float('nan'), float('inf'), '100', None])
def test_rejects_invalid_option_metrics(value):
    data = payload(); data['strikes'][0]['CE']['openInterest'] = value
    with pytest.raises(ValueError, match='finite nonnegative'):
        option_metrics(data, 22400, 'CE', now=NOW)


@pytest.mark.asyncio
async def test_insight_request_uses_published_symbol_route(tmp_path):
    seen = []
    def handler(request):
        seen.append(request.url.path)
        assert not request.url.query
        return httpx.Response(200,json=payload())
    settings=make_settings(tmp_path/'test.db')
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        manager=ProviderManager(settings,Repository(settings.database_path),client)
        assert (await manager.fetch_insight_options(22400))['strikes']
    assert seen == ['/api/market/option-chain/NIFTY']
