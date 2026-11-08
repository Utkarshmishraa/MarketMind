"""T-3268: the Dashboard's company map is one read (members + every quote batch), not members then quotes."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.controllers.broker_controller import router
from src.services.market_data import dashboard_market, dashboard_universe


def _members(n):
    return {'members': [{'symbol': f'S{i}', 'provider_symbol': f'NSE:S{i}', 'name': f'S{i}', 'sector': 'X'} for i in range(n)],
            'source': 'NSE index file', 'status': 'AVAILABLE', 'as_of': '2026-11-06T10:00:00+00:00', 'quality': 'FRESH'}


def test_one_read_answers_the_members_and_every_batch_side_by_side(monkeypatch):
    asked = []

    def quotes(symbols):
        asked.append(list(symbols))
        if symbols[0] == 'NSE:S50':
            raise ValueError('market data busy')
        return {'quotes': [{'instrument': s, 'status': 'VALID', 'last_price': 1.0} for s in symbols], 'source': 'KITE'}

    monkeypatch.setattr(dashboard_market, 'members', lambda symbol: _members(120))
    monkeypatch.setattr(dashboard_market, 'quotes', quotes)
    app = FastAPI(); app.include_router(router)
    body = TestClient(app).get('/kite/dashboard/universe', params={'symbol': 'NIFTY 100'}).json()
    assert len(body['members']) == 120 and body['quality'] == 'FRESH'
    assert sorted(len(a) for a in asked) == [20, 50, 50]   # batches of 50, at most dashboard_market.quotes' size
    first, second, third = body['quote_batches']
    assert len(first['quotes']) == 50 and len(third['quotes']) == 20
    assert second == {'quotes': [], 'failed': 'market data busy'}   # a failed batch says why; the others still answer


def test_no_member_list_is_a_503_with_its_reason(monkeypatch):
    def unavailable(symbol):
        raise dashboard_market.MembersUnavailable('NSE index file still downloading')

    monkeypatch.setattr(dashboard_market, 'members', unavailable)
    app = FastAPI(); app.include_router(router)
    response = TestClient(app).get('/kite/dashboard/universe', params={'symbol': 'NIFTY 50'})
    assert response.status_code == 503 and 'still downloading' in response.json()['detail']


def test_an_unsupported_index_reads_no_quotes(monkeypatch):
    monkeypatch.setattr(dashboard_market, 'members', lambda symbol: {'members': [], 'status': 'UNSUPPORTED', 'source': None})
    monkeypatch.setattr(dashboard_market, 'quotes', lambda symbols: (_ for _ in ()).throw(AssertionError('no quote read')))
    assert dashboard_universe.universe('NIFTY MID SELECT') == {'members': [], 'status': 'UNSUPPORTED', 'source': None, 'quote_batches': []}
