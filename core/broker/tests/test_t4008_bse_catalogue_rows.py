"""T-4008: the index catalogue carries the three BSE indices (SENSEX, BANKEX, SENSEX 50) with their lists.

Live 19 Nov 2026 (build 9cc2dd05): Home > SENSEX, BANKEX and SENSEX 50 read "has no company list recorded" although
their dated lists were served by /kite/dashboard/members, because the catalogue was built from Kite's NSE instrument
list only: no BSE index had a row, so Home's heatRecorded (a row with has_members for the chosen provider name) was
false. Now each BSE index with a usable hand-read list gets a row named the way Home asks for it (BSE:SENSEX,
BSE:BANKEX, BSE:SNSX50). Fixed data, no network."""
import json

import pytest

from src.services.market_data import dashboard_market as market

LISTING = {'ist_day': '2026-11-19', 'as_of': '2026-11-19T03:33:21+00:00', 'rows': [
    {'instrument_token': '256265', 'tradingsymbol': 'NIFTY 50', 'name': 'NIFTY 50', 'segment': 'INDICES'}]}


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(market, '_catalogue_path', lambda: tmp_path / 'index_catalogue.json')
    monkeypatch.setitem(market._catalogue_state, 'version', None)
    monkeypatch.setitem(market._catalogue_state, 'result', None)


def test_the_catalogue_has_a_row_for_each_bse_index_with_its_list():
    rows = {r['provider_symbol']: r for r in market._build_catalogue(LISTING)['indices']}
    assert {'BSE:SENSEX', 'BSE:BANKEX', 'BSE:SNSX50'} <= set(rows)
    assert all(rows[key]['has_members'] is True and rows[key]['exchange'] == 'BSE' for key in ('BSE:SENSEX', 'BSE:BANKEX', 'BSE:SNSX50'))
    assert rows['NSE:NIFTY 50']['has_members'] is True   # the NSE rows are as before


def test_the_name_home_asks_for_answers_with_the_stated_number_of_companies():
    for name, stated in (('BSE:SENSEX', 30), ('BSE:BANKEX', 14), ('BSE:SNSX50', 50)):
        got = market.members(name)
        assert got['status'] == 'AVAILABLE' and len(got['members']) == stated, name
        assert all(m['provider_symbol'].startswith('NSE:') for m in got['members'])   # priced on NSE, as the answer says
        assert got['price_exchange'] == 'NSE' and got['list_owner'] == 'BSE'


def test_a_bse_index_whose_list_is_not_usable_gets_no_row(monkeypatch, tmp_path):
    doc = json.loads(market._constituents().INDEX_LISTS_FILE.read_text(encoding='utf-8'))
    doc['lists']['BANKEX']['rows'].pop()   # 13 of the stated 14: never a shrunken index
    path = tmp_path / 'index_members.json'
    path.write_text(json.dumps(doc), encoding='utf-8')
    monkeypatch.setattr(market._constituents(), 'INDEX_LISTS_FILE', path)
    symbols = {r['provider_symbol'] for r in market._build_catalogue(LISTING)['indices']}
    assert 'BSE:BANKEX' not in symbols and {'BSE:SENSEX', 'BSE:SNSX50'} <= symbols
