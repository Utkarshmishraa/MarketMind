"""T-1138: docker logs read as plain sentences (owner 20 Oct); JSON stays the default outside Docker; redaction first."""
import io
import json
import logging
import sys

from shared.observability import client
from shared.observability.console_text import sentence, text_line


def test_known_events_read_as_sentences_and_unknown_ones_as_words():
    assert sentence('monitor_build_slow total_s=1.296 view=full') == 'Ideas refresh took 1.296 s (target under 1 s) (view full)'
    # owner 20 Oct: the line names the slowest part of the refresh in words
    assert sentence('monitor_build_slow total_s=1.340 view=full segment=all annotate=0.170 annotate.config=0.158 build=0.951 '
                    'quote_feed=0.020 render=0.110') == 'Ideas refresh took 1.340 s (target under 1 s); slowest part: building the list 0.95 s'
    assert sentence('kite_session_invalid', 'kite_session_invalid').startswith('Kite session is not valid')
    assert sentence('schema_migrated table=ideas rows=3') == 'Schema migrated: table ideas, rows 3'
    assert sentence('Connection error: 1006 - closed') == 'Connection error: 1006 - closed'   # plain text stays
    # T-3476: the ai service's state line per news turn
    assert sentence('news_state run=OK new=3 stored=40 sources=22/24 briefing=OK next_in_s=900') == (
        'News: run OK, 3 new of 40 stories, 22/24 feeds answered, briefing OK, next run in 900 s')
    # T-4051: the feeds of that run that did not answer, named with their reasons (before: "News feeds not answering:
    # count 2, feeds SEBI updates: the site was busy..." cut at 120 characters)
    assert sentence('news_feeds_not_answering count=2 feeds=SEBI updates: the site was busy (HTTP 503), also when '
                    'asked again; Google News searches (1): no answer within 4 s') == (
        'News: feeds that did not answer (2): SEBI updates: the site was busy (HTTP 503), also when asked again; '
        'Google News searches (1): no answer within 4 s')
    # T-4149: one failing feed read "News: 1 feeds did not answer"
    assert sentence('news_feeds_not_answering count=1 feeds=SEBI updates: no answer within 4 s') == (
        'News: feeds that did not answer (1): SEBI updates: no answer within 4 s')


def test_t3865_a_slow_refresh_names_the_step_that_is_most_of_its_slowest_part():
    """T-3865 / T-4038: 66 of 79 slow refreshes said only 'building the list'; the line now adds the step inside it that is at
    least half of it ('mostly counting alerts 2.10 s'); a part with no dominant step reads as before."""
    assert sentence('monitor_build_slow total_s=3.0 segment=all build=2.800 build.finish=2.300 build.finish.alert_stats=2.100 '
                    'build.finish.queue=0.100 build.read=0.300 annotate=0.100 render=0.100') == (
        'Ideas refresh took 3.0 s (target under 1 s); slowest part: building the list 2.80 s, mostly counting alerts 2.10 s')
    assert sentence('monitor_build_slow total_s=3.0 build=2.800 build.finish.alert_stats=0.900 build.read.ideas=0.800 annotate=0.1') == (
        'Ideas refresh took 3.0 s (target under 1 s); slowest part: building the list 2.80 s')   # no step is half of it
    assert sentence('monitor_build_slow total_s=2.0 build=1.800 build.tracker=1.500 annotate=0.1').endswith(
        'slowest part: building the list 1.80 s, mostly reading your positions 1.50 s')


def test_text_line_is_the_level_and_one_sentence_docker_shows_time_and_container():
    line = text_line({'ts': '2026-10-20T04:05:02.318+00:00', 'level': 'WARNING', 'service': 'ORCHESTRATOR',
                      'logger': 'ideas.ideas.router', 'message': 'monitor_build_slow total_s=0.5'})
    assert line == 'WARN  Ideas refresh took 0.5 s (target under 1 s)'   # owner 20 Oct: no repeated time/service/logger


def _emit(monkeypatch, fmt, message):
    monkeypatch.setenv('MIA_LOG_FORMAT', fmt)
    handler = client.JsonLineHandler('TRACKER')
    buf = io.StringIO()
    monkeypatch.setattr(sys, 'stderr', buf)
    handler.emit(logging.LogRecord('trades.api', logging.INFO, __file__, 1, message, None, None))
    return buf.getvalue().strip()


def test_docker_text_mode_redacts_and_default_stays_json(monkeypatch):
    out = _emit(monkeypatch, 'text', 'login ok access_token=abcdef1234567890abcdef')
    assert out.startswith('INFO  ') and 'abcdef1234567890abcdef' not in out
    assert json.loads(_emit(monkeypatch, 'json', 'personal_sync_requested'))['service'] == 'TRACKER'
