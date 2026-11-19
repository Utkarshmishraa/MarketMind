"""T-4007 / T-4008: every index the app follows has its own company list, from its index owner, dated and sourced.

Live 17-19 Nov 2026: GET /kite/dashboard/members answered UNSUPPORTED for NIFTY MID SELECT, NIFTY FPI 150, SENSEX,
BANKEX and SNSX50 (the member map held 14 NSE files, none of these), so Home said "no company list recorded" and the
market mood counted the whole F&O market (218 names) as each of these indices' breadth.
Now: the two NSE indices are in the member map (NSE Indices' official files, read once a day as every other list) and
the three BSE indices answer from their dated hand-read lists (core/config/index_members.json, BSE Index Services'
constituent pages), each priced on NSE and said so. No network: a download is a stub."""
import json
import re
import threading
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from src.services.market_data import dashboard_market as market

lists = market._constituents()
STATED = {'MIDCPNIFTY': 25, 'NIFTYFPI': 150, 'SENSEX': 30, 'BANKEX': 14, 'SENSEX50': 50}   # the index's stated number
READ_ON = date(2026, 11, 19)


@pytest.fixture(autouse=True)
def store(monkeypatch, tmp_path):
    market._cache.clear(); market._member_failures.clear(); market._refreshing.clear()
    monkeypatch.setattr(market, '_members_dir', lambda: tmp_path)
    yield tmp_path
    for worker in list(market._refreshing.values()):
        worker.join(5)
    market._cache.clear(); market._member_failures.clear(); market._refreshing.clear()


def _no_network(request):
    raise AssertionError(f'no download expected: {request.url}')


def test_each_hand_read_list_holds_the_stated_number_of_companies_with_its_source_and_date():
    assert sorted(lists.index_list_keys()) == sorted(STATED)
    for key, stated in STATED.items():
        got = lists.load_index_list(key, today=READ_ON)
        assert got.verified and len(got.rows) == got.expected_count == stated, (key, got.reasons)
        assert len(set(got.symbols)) == stated and got.retrieved_on == READ_ON and got.price_exchange == 'NSE'
        assert got.source_title and re.match(r'https://(archives\.nseindia\.com|www\.bseindices\.com)/', got.source_url)
    nse = [r for key in ('MIDCPNIFTY', 'NIFTYFPI') for r in lists.load_index_list(key, today=READ_ON).rows]
    assert all(re.fullmatch(r'INE[A-Z0-9]{8}\d', r['isin']) for r in nse)                 # NSE's own ISIN column
    bse = {key: lists.load_index_list(key, today=READ_ON) for key in ('SENSEX', 'BANKEX', 'SENSEX50')}
    assert all(g.list_owner == 'BSE' and all(re.fullmatch(r'\d{6}', r['bse_code']) for r in g.rows) for g in bse.values())
    assert set(bse['SENSEX'].symbols) < set(bse['SENSEX50'].symbols)                      # the 30 are among the 50


def test_a_list_is_stale_past_its_re_read_limit_and_a_short_or_unsourced_one_is_not_served(tmp_path):
    fresh = lists.load_index_list('SENSEX', today=READ_ON + timedelta(days=30))
    old = lists.load_index_list('SENSEX', today=READ_ON + timedelta(days=31))
    assert fresh.status == 'FRESH' and old.status == 'STALE' and not old.verified and len(old.rows) == 30
    assert 'may have missed an index change' in old.reasons[0]
    doc = json.loads(lists.INDEX_LISTS_FILE.read_text(encoding='utf-8'))
    doc['lists']['SENSEX']['rows'].pop()                                                  # 29 of the stated 30
    doc['lists']['BANKEX']['source_url'] = ''
    doc['lists']['SENSEX50']['rows'][1]['symbol'] = doc['lists']['SENSEX50']['rows'][0]['symbol']
    path = tmp_path / 'index_members.json'
    path.write_text(json.dumps(doc), encoding='utf-8')
    short = lists.load_index_list('SENSEX', path, today=READ_ON)
    assert short.status == 'MISSING' and short.rows == () and short.reasons == ('expected 30 companies, got 29',)
    assert lists.load_index_list('BANKEX', path, today=READ_ON).reasons == ('the list names no source page',)
    assert lists.load_index_list('SENSEX50', path, today=READ_ON).reasons == ('a company is repeated or has no symbol',)
    assert lists.load_index_list('NIFTY', path, today=READ_ON).reasons == ('no list recorded for this index',)
    assert lists.load_index_list('SENSEX', tmp_path / 'absent.json').status == 'MISSING' and lists.index_list_keys(tmp_path / 'absent.json') == []


def test_midcap_select_and_fpi_150_name_their_official_nse_files_and_the_catalogue_says_so(monkeypatch):
    assert market.membership_file('NIFTY MID SELECT') == 'ind_niftymidcapselect_list.csv'
    assert market.membership_file('NIFTY FPI 150') == 'ind_niftyIndiaFPI150_list.csv'
    listing = {'ist_day': '2026-11-19', 'as_of': '2026-11-19T03:33:21+00:00', 'rows': [
        {'instrument_token': '288009', 'tradingsymbol': 'NIFTY MID SELECT', 'name': 'NIFTY MIDCAP SELECT (MIDCPNIFTY)', 'segment': 'INDICES'},
        {'instrument_token': '418825', 'tradingsymbol': 'NIFTY FPI 150', 'name': '', 'segment': 'INDICES'},
        {'instrument_token': '9', 'tradingsymbol': 'NIFTY MICROCAP250', 'name': '', 'segment': 'INDICES'}]}
    monkeypatch.setattr(market, '_catalogue_path', lambda: market._members_dir() / 'index_catalogue.json')
    monkeypatch.setitem(market._catalogue_state, 'version', None)   # this test's catalogue never outlives it
    monkeypatch.setitem(market._catalogue_state, 'result', None)
    rows = {r['symbol']: r['has_members'] for r in market._build_catalogue(listing)['indices'] if r.get('exchange')!='BSE'}
    assert rows == {'NIFTY MID SELECT': True, 'NIFTY FPI 150': True, 'NIFTY MICROCAP250': False}


def test_the_official_file_of_25_rows_answers_available_and_replaces_the_first_copy(store):
    csv = 'Company Name,Industry,Symbol,Series,ISIN Code\n' + ''.join(f'Co {i},Finance,MID{i},EQ,X{i}\n' for i in range(25))
    asked = []

    def source(request):
        asked.append(str(request.url)); return httpx.Response(200, text=csv)

    (store / 'ind_niftymidcapselect_list.csv.json').write_text(json.dumps({
        'schema_version': 1, 'file': 'x', 'source': 'x', 'fetched_at': (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(),
        'members': [{'symbol': 'OLD', 'name': 'OLD', 'sector': '', 'provider_symbol': 'NSE:OLD'}]}), encoding='utf-8')
    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        market.members('NIFTY MID SELECT', client)
        market._refreshing['ind_niftymidcapselect_list.csv'].join(5)
        result = market.members('NIFTY MID SELECT', client)
    assert asked == ['https://archives.nseindia.com/content/indices/ind_niftymidcapselect_list.csv']
    assert result['status'] == 'AVAILABLE' and result['quality'] == 'FRESH' and len(result['members']) == 25
    assert result['members'][0] == {'symbol': 'MID0', 'name': 'Co 0', 'sector': 'Finance', 'provider_symbol': 'NSE:MID0'}


def test_with_nothing_stored_the_dated_first_copy_is_served_at_once_while_the_official_file_is_read(store):
    release = threading.Event()

    def blocked(request):
        release.wait(5); raise httpx.ConnectError('down', request=request)

    with httpx.Client(transport=httpx.MockTransport(blocked)) as client:
        mid = market.members('NIFTY MID SELECT', client)
        fpi = market.members('NIFTY FPI 150', client)
        release.set()
    assert mid['status'] == fpi['status'] == 'AVAILABLE' and (len(mid['members']), len(fpi['members'])) == (25, 150)
    assert mid['source'] == 'https://archives.nseindia.com/content/indices/ind_niftymidcapselect_list.csv'
    assert fpi['source'] == 'https://archives.nseindia.com/content/indices/ind_niftyIndiaFPI150_list.csv'
    assert mid['as_of'].startswith('2026-11-19') and {m['provider_symbol'][:4] for m in fpi['members']} == {'NSE:'}
    assert {'symbol': 'M&M', 'name': 'Mahindra & Mahindra Ltd.', 'sector': 'Automobile and Auto Components',
            'provider_symbol': 'NSE:M&M'} in fpi['members']


@pytest.mark.parametrize('kite_name,count,page', [('SENSEX', 30, 16), ('BANKEX', 14, 53), ('SNSX50', 50, 98), ('BSE:SENSEX', 30, 16)])
def test_a_bse_index_answers_from_its_dated_hand_read_list_priced_on_nse_with_no_download(kite_name, count, page):
    with httpx.Client(transport=httpx.MockTransport(_no_network)) as client:
        result = market.members(kite_name, client)
    assert result['status'] == 'AVAILABLE' and len(result['members']) == result['expected_count'] == count
    assert result['source'] == f'https://www.bseindices.com/constituents/code/{page}' and 'BSE Index Services' in result['source_title']
    assert result['list_owner'] == 'BSE' and result['price_exchange'] == 'NSE' and result['as_of'].startswith('2026-11-19')
    assert all(m['provider_symbol'] == f"NSE:{m['symbol']}" and m['name'] and m['sector'] for m in result['members'])
    assert not market._refreshing and market.has_member_list(kite_name)


def test_a_hand_read_list_past_its_re_read_date_is_labelled_stale_and_an_unusable_one_is_unsupported(monkeypatch):
    real = lists.load_index_list
    monkeypatch.setattr(lists, 'load_index_list', lambda key, path=None, today=None: real(key, path, today=date(2026, 12, 25)))
    old = market.members('BANKEX')
    assert old['quality'] == 'STALE' and len(old['members']) == 14
    assert old['stale_words'] == 'list read on 19 Nov 2026, past its 30-day re-read'
    assert old['stale_reason'].endswith('it is read by hand from https://www.bseindices.com/constituents/code/53')
    monkeypatch.setattr(lists, 'load_index_list', lambda key, path=None, today=None: lists.IndexList(key, (), reasons=('expected 14 companies, got 13',)))
    assert market.members('BANKEX') == {'members': [], 'status': 'UNSUPPORTED', 'source': None}
    assert market.has_member_list('BANKEX') is False and market.members('NIFTY MICROCAP250')['status'] == 'UNSUPPORTED'
