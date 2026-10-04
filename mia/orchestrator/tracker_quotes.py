"""Read-only verified quotes for already selected contracts; no decisions."""
from datetime import datetime, timezone
from hashlib import sha256
from fastapi import APIRouter, HTTPException
from orchestrator.watch_market import related_instruments
from orchestrator.session import MarketSessionEngine


def router(manager, catalogue):
    routes = APIRouter()

    @routes.get('/api/orchestrator/equity-quote')
    async def equity_quote(instrument_token: int, symbol: str):
        """Live spot price for a cash-equity stock; used by Trade Tracker for idea monitoring."""
        if not MarketSessionEngine().is_trading_active():
            raise HTTPException(503, 'Market session is not active')
        try:
            provider_symbol = f'NSE:{symbol}'
            quotes = await manager.fetch_zerodha_quotes([provider_symbol])
            mapped = {item['instrument']: item for item in quotes}
            row = mapped.get(provider_symbol)
            if row is None or row.get('status') != 'VALID':
                raise ValueError('Quote unavailable or invalid')
            observed = datetime.fromisoformat(row['timestamp'])
            now = datetime.now(timezone.utc)
            if abs((now - observed).total_seconds()) > 60:
                raise ValueError('Quote is stale')
            identity = sha256(f"{instrument_token}:{observed.isoformat()}:{row['last_price']}".encode()).hexdigest()
            return {'event_id': identity, 'observed_at': observed.isoformat(),
                    'instrument_token': str(instrument_token), 'symbol': symbol,
                    'price': row['last_price'], 'quality': 'VALID', 'mode': 'LIVE'}
        except Exception as error:
            raise HTTPException(503, f'Equity quote unavailable ({type(error).__name__})') from error

    @routes.get('/api/orchestrator/tracker-quote')
    async def quote(instrument_token:int, provider_symbol:str, underlying:str, option_type:str, expiry:str):
        if not MarketSessionEngine().is_trading_active():
            raise HTTPException(503,'Market session is not active')
        try:
            contract = await catalogue.resolve(instrument_token)
            if contract['exchange'] != 'NFO' or contract['option_type'] not in {'CE','PE'}:
                raise ValueError('Tracker quote requires a listed option')
            if any(contract[key] != value for key,value in [('provider_symbol',provider_symbol),('underlying',underlying),('option_type',option_type),('expiry',expiry)]):
                raise ValueError('Tracked contract identity differs from current catalogue')
            related = related_instruments(contract,await catalogue.catalogue())
            # First related instrument must be the actual underlying, not just benchmark.
            names={'NIFTY':'NIFTY 50','BANKNIFTY':'NIFTY BANK','FINNIFTY':'NIFTY FIN SERVICE',
                'MIDCPNIFTY':'NIFTY MID SELECT','NIFTYNXT50':'NIFTY NEXT 50'}
            wanted=names.get(contract['underlying'],contract['underlying'])
            underlying=next((row for row in related if row['symbol']==wanted and row['exchange']=='NSE'),None)
            if not underlying:
                raise ValueError('Exact underlying mapping unavailable')
            quotes=await manager.fetch_zerodha_quotes([contract['provider_symbol'],underlying['provider_symbol']])
            mapped={item['instrument']:item for item in quotes}
            option,spot=mapped[contract['provider_symbol']],mapped[underlying['provider_symbol']]
            timestamps=[datetime.fromisoformat(item['timestamp']) for item in (option,spot)]
            now=datetime.now(timezone.utc)
            if any(item['status']!='VALID' for item in (option,spot)) or any(not 0 <= (now-time).total_seconds() <= 60 for time in timestamps):
                raise ValueError('Critical quote missing, stale or invalid')
            observed=min(timestamps)
            identity=sha256(f"{instrument_token}:{observed.isoformat()}:{option['last_price']}:{spot['last_price']}".encode()).hexdigest()
            return {'event_id':identity,'observed_at':observed.isoformat(),'instrument_token':str(instrument_token),
                'provider_symbol':contract['provider_symbol'],'underlying':contract['underlying'],
                'premium':option['last_price'],'spot':spot['last_price'],'quality':'VALID','mode':'LIVE'}
        except Exception as error:
            raise HTTPException(503,f'Tracker quote unavailable ({type(error).__name__})') from error
    return routes
