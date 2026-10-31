import httpx
import pytest
from src.services import broker_positions as bp


def test_gtt_read_is_get_only_and_omits_account_and_results(monkeypatch):
    monkeypatch.setattr(bp, '_headers', lambda: {})
    monkeypatch.setattr(bp, '_kite_wait', lambda family: None)
    calls = []
    def respond(request):
        calls.append((request.method, request.url.path))
        return httpx.Response(200, json={'status': 'success', 'data': [{
            'id': 1, 'user_id': 'PRIVATE_SYNTHETIC', 'status': 'active', 'type': 'single',
            'condition': {'exchange': 'NSE', 'tradingsymbol': 'SYNTHETIC', 'trigger_values': [8]},
            'orders': [{'exchange': 'NSE', 'tradingsymbol': 'SYNTHETIC', 'transaction_type': 'SELL',
                        'product': 'CNC', 'quantity': 1, 'price': 7.9, 'result': {'account_id': 'PRIVATE'}}]}]})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        out = bp.gtts(client)
    assert calls == [('GET', '/gtt/triggers')]
    assert 'PRIVATE' not in str(out)
    assert out['items'][0]['legs'][0]['trigger'] == 8
    assert out['items'][0]['legs'][0]['price'] == 7.9


def test_malformed_gtt_snapshot_fails_closed(monkeypatch):
    monkeypatch.setattr(bp, '_headers', lambda: {})
    monkeypatch.setattr(bp, '_kite_wait', lambda family: None)
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={'status': 'success', 'data': {}}))) as client:
        with pytest.raises(bp.KiteUnavailable):
            bp.gtts(client)
