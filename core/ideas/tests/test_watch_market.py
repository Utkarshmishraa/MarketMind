from datetime import date
import pytest
from ideas.watch_market import parse_instruments

HEADER = 'instrument_token,tradingsymbol,name,expiry,strike,lot_size,instrument_type,segment,exchange\n'

def test_index_discovery_and_contract_identity():
    rows = parse_instruments(HEADER +
        '10,NIFTY NEXT 50,NIFTY NEXT 50,,0,1,EQ,INDICES,NSE\n'
        '11,RELIANCE26OCT2400CE,RELIANCE,2026-10-27,2400,250,CE,NFO-OPT,NFO\n'
        '12,RELIANCE26OCT2400PE,RELIANCE,2026-10-27,2400,250,PE,NFO-OPT,NFO\n', date(2026,10,2))
    assert rows[0]['segment'] == 'INDICES'
    assert rows[0]['option_type'] is None
    assert {row['option_type'] for row in rows[1:]} == {'CE','PE'}
    assert rows[1]['underlying'] == 'RELIANCE'
    assert rows[1]['instrument_token'] != rows[2]['instrument_token']

@pytest.mark.parametrize('row', [
    '11,EXPIRED,NIFTY,2026-09-01,23000,25,CE,NFO-OPT,NFO',
    '11,BAD,NIFTY,2026-10-27,nan,25,CE,NFO-OPT,NFO',
    '11,FUT,NIFTY,2026-10-27,0,25,FUT,NFO-FUT,NFO',
    '0,BAD,NIFTY,2026-10-27,23000,25,CE,NFO-OPT,NFO',
])
def test_invalid_or_expired_contract_rejected(row):
    assert parse_instruments(HEADER + row + '\n', date(2026,10,2)) == []


@pytest.mark.asyncio
async def test_catalogue_cache_and_exact_resolution():
    import httpx
    from types import SimpleNamespace
    from ideas.watch_market import WatchMarket
    calls=[]
    def respond(request):
        calls.append(request.url.path)
        exchange = 'NSE' if request.url.path.endswith('NSE') else 'NFO'
        rows = ([{"instrument_token": "10", "tradingsymbol": "NIFTY NEXT 50", "name": "NIFTY NEXT 50",
                  "expiry": "", "strike": "0", "lot_size": "1", "instrument_type": "EQ",
                  "segment": "INDICES", "exchange": "NSE"}] if exchange == 'NSE' else
                [{"instrument_token": "11", "tradingsymbol": "RELIANCECE", "name": "RELIANCE",
                  "expiry": "2099-10-27", "strike": "2400", "lot_size": "250", "instrument_type": "CE",
                  "segment": "NFO-OPT", "exchange": "NFO"}])
        return httpx.Response(200, json={"provider": "KITE", "exchange": exchange, "instruments": rows})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        manager=SimpleNamespace(client=client, settings=SimpleNamespace(zerodha_api_base_url='http://kite.test'),
            zerodha_credentials=lambda:('key','token'))
        market=WatchMarket(manager)
        assert (await market.resolve(10))['option_type'] is None
        assert (await market.resolve(11))['underlying'] == 'RELIANCE'
        await market.catalogue()
        assert calls == ['/api/market/instruments/NSE','/api/market/instruments/NFO','/api/market/instruments/BFO']   # T-2439: BFO too
        with pytest.raises(ValueError):
            await market.resolve(99)
