"""T-2439 part 1: the Research contract search (ideas/contract_search.py) finds SENSEX / BANKEX options. The watch catalogue read
only the NSE and NFO instrument lists, so a BSE F&O (BFO) contract was never found. Now it also reads BFO, keeps only the
BSE index options there (a BSE stock option never joins an NSE stock's contracts), and a BFO list that cannot be read
leaves the NSE / NFO rows answering. Fails on the old code: no BFO row in the catalogue, so the search finds nothing.
A fake catalogue port only (no Insight, no Kite); fixed day."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone

import pytest

from ideas import watch_market
from ideas.ideas import ports
from ideas.contract_search import search

DAY = date(2026, 11, 2)


def _row(exchange, symbol, name, *, side=None, strike=0, expiry='', segment=None):
    return {'instrument_token': abs(hash((exchange, symbol))) % 10_000_000 + 1, 'tradingsymbol': symbol, 'name': name,
            'expiry': expiry, 'strike': strike, 'lot_size': 20, 'instrument_type': side or 'EQ',
            'segment': segment or (f'{exchange}-OPT' if side else exchange), 'exchange': exchange, 'tick_size': 0.05}


class Port:
    label = 'test'

    def __init__(self, bfo_fails=False):
        self.bfo_fails = bfo_fails

    async def instruments(self, exchange):
        if exchange == 'NSE':
            return [_row('NSE', 'RELIANCE', 'RELIANCE')]
        if exchange == 'NFO':
            return [_row('NFO', 'NIFTY25N0422750CE', 'NIFTY', side='CE', strike=22750, expiry='2026-11-04')]
        if self.bfo_fails:
            raise ValueError('Insight instrument catalogue unavailable (503)')
        return [_row('BFO', 'SENSEX25N0681000CE', 'SENSEX', side='CE', strike=81000, expiry='2026-11-06'),
                _row('BFO', 'RELIANCE25N271400CE', 'RELIANCE', side='CE', strike=1400, expiry='2026-11-27')]


@pytest.fixture(autouse=True)
def _day(monkeypatch):
    # the whole clock is fixed: the catalogue load dates its lists by clk.now (a real 5 Nov dropped the 4 Nov expiry)
    fixed = datetime(DAY.year, DAY.month, DAY.day, 4, 30, tzinfo=timezone.utc)   # 10:00 IST
    monkeypatch.setattr(watch_market.clk, 'now', lambda tz=timezone.utc: fixed.astimezone(tz))
    monkeypatch.setattr(watch_market.clk, 'today', lambda: DAY)


def _load(port):
    market = watch_market.WatchMarket(manager=None)
    with ports.use(catalogue=port):
        return asyncio.run(market._load())


def test_a_sensex_option_is_found_and_a_bse_stock_option_is_not_added():
    rows = _load(Port())
    hits = search(rows, 'SENSEX 81000 CE', DAY)
    assert [h['exchange'] for h in hits] == ['BFO'] and hits[0]['underlying'] == 'SENSEX'
    assert not [r for r in rows if r['exchange'] == 'BFO' and r['underlying'] == 'RELIANCE']   # NSE stocks keep NFO only
    assert search(rows, 'NIFTY 22750 CE', DAY)[0]['exchange'] == 'NFO'


def test_a_bfo_list_that_cannot_be_read_leaves_nse_and_nfo_answering():
    rows = _load(Port(bfo_fails=True))
    assert search(rows, 'NIFTY 22750 CE', DAY)[0]['exchange'] == 'NFO'
    assert search(rows, 'SENSEX 81000 CE', DAY) == []
