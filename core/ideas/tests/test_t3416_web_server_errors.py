"""T-3416 (from T-3414): the web server's own errors (core/web/instrumentation.js, service WEB_SERVER) are accepted by
the events intake and read back on the Logs page under web, as errors. Fixture database; no services, no network."""
from datetime import datetime, timezone

from ideas import operations_logs as logs
from ideas.operations import Operations
from ideas.storage import Repository


def test_a_web_server_error_lands_under_web(tmp_path):
    """Old code: 'Unknown telemetry service' (WEB_SERVER was not a service) and nothing reached the store."""
    ops = Operations(Repository(tmp_path / 'o.sqlite3'), {})
    ops.accept({'event_id': 'w1', 'service': 'WEB_SERVER', 'event': 'application_log',
                'timestamp': '2026-11-13T01:00:00+00:00',
                'data': {'level': 'ERROR', 'logger': 'next.server', 'error_type': 'TypeError',
                         'message': 'cannot read rows of undefined', 'fields': {'path': '/trades'}}})
    ops.writer.flush()
    model = logs.read(ops.store.connect, tmp_path, since='1h', now=datetime(2026, 11, 13, 1, 5, tzinfo=timezone.utc))
    row = next(r for r in model['items'] if 'rows of undefined' in (r.get('message') or ''))
    assert (row['service'], row['level']) == ('web', 'ERROR')
    # T-3807: counted under web at its owner level (an ERROR the owner need not act on is a WARN)
    assert row['owner_level'] == 'WARN' and model['counts']['web'] == {'WARN': 1}
    assert 'web' in {n['service'] for n in model['not_collected']}   # plain console lines
