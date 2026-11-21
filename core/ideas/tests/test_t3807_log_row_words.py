"""T-3807 reopened (live 19 Nov 2026, Logs page): lines read 'Sqlite slow' (no detail), 'Monitor build slow', 'Idea ws quote
failed: ReadTimeout', 'News in play fetch failed: ReadTimeout' and 'Watchdog incident' with no reason. Every Logs row now
carries ``words``: the ONE owner wording of shared.observability.console_text (the sentence ``docker logs`` shows), with
what it means and what happens next; a watchdog incident names its finding. Fixture database, no services, no clock."""
from datetime import datetime, timedelta, timezone

import pytest

from ideas import operations_logs as logs
from ideas.operations import Operations
from ideas.storage import Repository
from ideas.system_status import _incident_title
from shared.observability import console_text

NOW = datetime(2026, 11, 19, 6, 0, tzinfo=timezone.utc)


@pytest.fixture
def ops(tmp_path):
    return Operations(Repository(tmp_path / 'orchestrator.sqlite3'), {})


def _row(ops, minutes_ago, service, event, **data):
    at = NOW - timedelta(minutes=minutes_ago)
    ops.accept({'event_id': f'{service}-{event}-{minutes_ago}', 'service': service, 'event': event,
                'timestamp': at.isoformat(), 'data': data})


def test_a_failed_read_says_what_it_was_why_and_what_happens_next(ops, tmp_path):
    _row(ops, 1, 'ORCHESTRATOR', 'application_log', level='WARNING',
         message='idea_ws_quote_failed error=ReadTimeout repeats=counted_until_recovered')
    _row(ops, 2, 'ORCHESTRATOR', 'application_log', level='WARNING', message='news_in_play_fetch_failed error=ReadTimeout')
    ops.writer.flush()
    got = {r['message'].split()[0]: r['words'] for r in logs.read(ops.store.connect, tmp_path, now=NOW, since='1h')['items']}
    quote = got['idea_ws_quote_failed']
    assert quote.startswith('Live option prices from the collector could not be read: no answer in time')
    assert 'Ideas keeps its last good price' in quote and 'said once until it works again' in quote
    news = got['news_in_play_fetch_failed']
    assert news.startswith('The "stock in the news" labels could not be refreshed: no answer in time')
    assert 'next refresh tries again' in news


def test_a_slow_database_block_says_which_and_what_it_waited_on(ops, tmp_path):
    _row(ops, 1, 'ORCHESTRATOR', 'application_log', level='WARNING',
         message='sqlite_slow database=orchestrator caller=desk_build seconds=1.4 working_s=0.2 waiting_s=1.2 in_write=False wal_mb=3.0')
    ops.writer.flush()
    row = logs.read(ops.store.connect, tmp_path, now=NOW, since='1h')['items'][0]
    assert row['words'].startswith('Database orchestrator was slow: desk build took 1.4 s (1.2 s waiting for a free turn')
    assert row['words'] != 'Sqlite slow'


def test_a_row_the_wording_adds_nothing_to_has_no_words(ops, tmp_path):
    _row(ops, 1, 'ORCHESTRATOR', 'application_log', level='INFO', message='Ready: ideas service started')
    ops.writer.flush()
    assert logs.read(ops.store.connect, tmp_path, now=NOW, since='1h')['items'][0]['words'] is None


def test_the_wording_is_the_console_wording():
    # one wording: the page reads console_text's own sentence, never a second table
    data = {'message': 'monitor_build_slow total_s=1.3 view=full'}
    said = 'Ideas refresh took 1.3 s (target under 1 s) (view full)'
    assert logs.words_of('application_log', data) == console_text.sentence(data['message'], None, {}) == said


def test_a_watchdog_incident_names_its_finding_never_a_bare_label():
    assert _incident_title({'actions': [{'service': 'ideas', 'action': 'report'}]}) == 'ideas: report (it recorded no reason)'
    assert _incident_title({'actions': [{'service': 'collector', 'action': 'handover', 'reason': 'stream down'}]}) == \
        'collector: handover (stream down)'
    assert 'the host drive facts could not be read' in _incident_title({'disk': {'level': 'ok', 'host_facts_incident': True}})
    assert 'little memory free' in _incident_title({'heavy_work': {'vm': {'level': 'low'}}})
    assert _incident_title({}) != 'watchdog incident' and 'no named cause' in _incident_title({})
