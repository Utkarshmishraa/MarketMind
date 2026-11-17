"""T-1502: a console line never drops a field silently (the old text_line kept only the first 3 extra fields)."""
from shared.observability.console_text import TAIL_BUDGET, sentence, text_line


def test_a_five_field_event_keeps_its_error():
    line = text_line({'level': 'ERROR', 'message': 'feed_refresh_failed', 'event': 'feed_refresh_failed',
                      'fields': {'symbol': 'NIFTY', 'attempt': 3, 'source': 'kite', 'lane': 'fast',
                                 'error': 'ReadTimeout'}})
    assert line == ('WARN  Feed refresh failed (symbol NIFTY, attempt 3, source kite, lane fast, '
                    'error no answer in time [ReadTimeout])')   # T-3807: an ERROR the owner need not act on is a WARN


def test_past_the_width_budget_the_rest_is_counted_and_the_error_is_kept():
    fields = {f'field_{i}': 'x' * 40 for i in range(12)}
    fields['error'] = 'ConnectError: refused'
    line = text_line({'level': 'WARNING', 'message': 'big_event', 'event': 'big_event', 'fields': fields})
    tail = line[line.index('(') + 1:-1]
    assert 'error ConnectError: refused' in tail
    assert tail.endswith(' more') and len(tail) <= TAIL_BUDGET + len(', +99 more')
    shown = tail.count('field ')
    assert f'+{12 - shown} more' in tail and shown >= 1


def test_message_pairs_beyond_the_old_cut_are_kept():
    # unknown event: the old code kept 6 pairs; a known phrase kept 4 extra pairs
    msg = 'cache_rebuilt a=1 b=2 c=3 d=4 e=5 f=6 error=disk_full'
    assert sentence(msg).endswith('f 6, error disk full')
    assert sentence('ws_reconnected gap_seconds=4 a=1 b=2 c=3 d=4 error=x').endswith('d 4, error x)')


def test_one_long_value_is_shortened_not_dropped():
    line = text_line({'level': 'ERROR', 'message': 'x_failed', 'event': 'x_failed', 'fields': {'error': 'e' * 500}})
    assert 'error e' in line and '…' in line and 'more' not in line
