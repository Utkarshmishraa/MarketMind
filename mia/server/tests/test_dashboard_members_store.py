"""Index member lists survive a restart and never block a read (24 Oct 2026, the post-restart 503 that rolled back
the batch-2 deploy).

Root cause: dashboard_market.members() fetched niftyindices.com inline, held the list only in memory and that host
answered a 302 loop (slow hops, then an error), so the first read after every restart took 6-12 s and ended in 503.
Now the last good list is on disk and served at once (STALE past its daily refresh), a refresh runs in the background,
and with nothing stored the read waits at most MEMBERS_FIRST_WAIT_S before an honest 503."""
import json
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.controllers import broker_controller
from src.services.market_data import dashboard_market as market

CSV = 'Company Name,Industry,Symbol,Series,ISIN Code\nNew Co,Finance,NEWCO,EQ,X\n'


@pytest.fixture(autouse=True)
def store(monkeypatch, tmp_path):
    """A fresh process: nothing in memory, the store in tmp_path; threads joined after each test."""
    market._cache.clear(); market._member_failures.clear(); market._refreshing.clear()
    monkeypatch.setattr(market, '_members_dir', lambda: tmp_path)
    yield tmp_path
    for worker in list(market._refreshing.values()):
        worker.join(5)
    market._cache.clear(); market._member_failures.clear(); market._refreshing.clear()


def _write(folder, filename, fetched_at, symbols=('OLDCO',)):
    (folder / f'{filename}.json').write_text(json.dumps({
        'schema_version': 1, 'file': filename, 'source': market.MEMBERS_SOURCE + filename,
        'fetched_at': fetched_at.isoformat(),
        'members': [{'symbol': s, 'name': s, 'sector': 'Finance', 'provider_symbol': f'NSE:{s}'} for s in symbols]}),
        encoding='utf-8')


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def _no_network(request):
    raise AssertionError(f'no download expected: {request.url}')


def test_a_restart_with_a_stored_list_answers_at_once_from_disk_without_a_download(store):
    fetched = datetime.now(timezone.utc) - timedelta(hours=2)
    _write(store, 'ind_niftybanklist.csv', fetched)
    with _client(_no_network) as client:
        started = time.monotonic()
        result = market.members('NIFTY BANK', client)
        assert time.monotonic() - started < 0.5
    assert [r['provider_symbol'] for r in result['members']] == ['NSE:OLDCO']
    assert result['quality'] == 'FRESH' and result['as_of'] == fetched.isoformat() and 'stale_reason' not in result
    assert not market._refreshing          # fresh: no refresh started


def test_a_stale_stored_list_is_served_labelled_stale_while_the_refresh_runs_in_the_background(store):
    _write(store, 'ind_niftybanklist.csv', datetime.now(timezone.utc) - timedelta(days=3))
    release = threading.Event(); asked = []

    def slow_source(request):
        asked.append(str(request.url)); release.wait(5)
        return httpx.Response(200, text=CSV)

    with _client(slow_source) as client:
        started = time.monotonic()
        result = market.members('NIFTY BANK', client)
        assert time.monotonic() - started < 0.5     # the download is still blocked: the read did not wait for it
        assert result['quality'] == 'STALE' and 'older than its daily refresh' in result['stale_reason']
        assert result['members'][0]['symbol'] == 'OLDCO'
        assert market.members('NIFTY BANK', client)['quality'] == 'STALE'
        release.set(); market._refreshing['ind_niftybanklist.csv'].join(5)
        assert asked == ['https://archives.nseindia.com/content/indices/ind_niftybanklist.csv']   # one refresh, NSE host
        fresh = market.members('NIFTY BANK', client)
    assert fresh['quality'] == 'FRESH' and fresh['members'][0]['symbol'] == 'NEWCO'
    stored = json.loads((store / 'ind_niftybanklist.csv.json').read_text(encoding='utf-8'))
    assert stored['members'][0]['symbol'] == 'NEWCO'          # the new list survives the next restart
    market._cache.clear()
    with _client(_no_network) as client:
        assert market.members('NIFTY BANK', client)['members'][0]['symbol'] == 'NEWCO'


def test_source_down_with_nothing_stored_answers_503_quickly_with_the_reason(store, monkeypatch):
    calls = []

    def down(request):
        calls.append(1); raise httpx.ConnectError('connection refused', request=request)

    app = FastAPI(); app.include_router(broker_controller.router)
    with _client(down) as client:
        real = market.members
        monkeypatch.setattr(market, 'members', lambda symbol: real(symbol, client))
        broker = TestClient(app)
        started = time.monotonic()
        response = broker.get('/broker/kite/dashboard/members', params={'symbol': 'NIFTY IT'})
        first = time.monotonic() - started
        again = broker.get('/broker/kite/dashboard/members', params={'symbol': 'NIFTY IT'})
    assert response.status_code == 503 and first < market.MEMBERS_FIRST_WAIT_S + 0.5
    assert 'ind_niftyitlist.csv failed (ConnectError' in response.json()['detail']
    assert 'no stored list yet' in response.json()['detail']
    assert again.status_code == 503 and calls == [1]      # within the retry window: no second download


def test_a_hanging_source_with_nothing_stored_answers_503_after_the_short_wait(store, monkeypatch):
    monkeypatch.setattr(market, 'MEMBERS_FIRST_WAIT_S', 0.3)
    release = threading.Event()

    def hangs(request):
        release.wait(5); return httpx.Response(200, text=CSV)

    with _client(hangs) as client:
        started = time.monotonic()
        with pytest.raises(market.MembersUnavailable, match='still downloading'):
            market.members('NIFTY IT', client)
        assert time.monotonic() - started < 1.0
        release.set(); market._refreshing['ind_niftyitlist.csv'].join(5)
        assert market.members('NIFTY IT', client)['members'][0]['symbol'] == 'NEWCO'   # the late download is kept


def test_nifty50_with_nothing_stored_is_served_from_the_shared_dated_list(store):
    release = threading.Event()

    def blocked(request):
        release.wait(5); raise httpx.ConnectError('down', request=request)

    with _client(blocked) as client:
        started = time.monotonic()
        result = market.members('NIFTY 50', client)
        assert time.monotonic() - started < 0.5
        release.set()
    official = market._constituents().load_nifty50()
    assert len(result['members']) == 50 and result['as_of'].startswith(official.fetched_on.isoformat())
    assert result['members'][0]['provider_symbol'].startswith('NSE:') and result['members'][0]['sector']


def test_an_html_or_empty_answer_never_replaces_the_stored_list(store):
    _write(store, 'ind_niftybanklist.csv', datetime.now(timezone.utc) - timedelta(days=3))
    with _client(lambda request: httpx.Response(200, text='<html>blocked</html>')) as client:
        market.members('NIFTY BANK', client)
        market._refreshing['ind_niftybanklist.csv'].join(5)
        result = market.members('NIFTY BANK', client)
    assert result['members'][0]['symbol'] == 'OLDCO' and result['quality'] == 'STALE'
    assert 'had no stocks' in result['stale_reason']
