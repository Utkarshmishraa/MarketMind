"""T-287: upstream market-data request telemetry is metadata-only and cannot break Kite calls."""
import asyncio

from insight_data import kite as kite_module
from insight_data.kite import KiteClient


class Reply:
    status_code = 200

    def json(self):
        return {'status': 'success', 'data': {'NSE:EXAMPLE': {'last_price': 10.0}}}


class Transport:
    async def get(self, url, **kwargs):
        return Reply()


def test_quote_emits_only_family_status_and_duration_to_operations(monkeypatch, tmp_path):
    monkeypatch.setattr(kite_module, 'read_session_credentials', lambda: ('test-key', 'test-token'))
    import kite_limiter
    async def no_wait(_family):
        return None
    monkeypatch.setattr(kite_limiter, 'acquire', no_wait)
    kite = KiteClient(tmp_path, client=Transport())
    emitted = []
    kite.request_observer = lambda **fields: emitted.append(fields)

    async def run():
        return await kite.quote(['NSE:EXAMPLE'])

    assert asyncio.run(run())['NSE:EXAMPLE']['last_price'] == 10.0
    assert len(emitted) == 1
    assert emitted[0]['family'] == 'quote'
    assert emitted[0]['status'] == 200
    assert isinstance(emitted[0]['duration_ms'], float)
    assert 'path' not in emitted[0] and 'symbol' not in emitted[0]


def test_observer_failure_is_swallowed(tmp_path):
    kite = KiteClient(tmp_path, client=Transport())
    kite.request_observer = lambda **_fields: (_ for _ in ()).throw(RuntimeError('telemetry unavailable'))
    kite._observe_request('quote', 200, 1.0)
