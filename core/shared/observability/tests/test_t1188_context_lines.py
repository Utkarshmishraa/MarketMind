"""T-1188 (spec 16): the new context events read as one plain sentence in the existing console format (T-1138)."""
from shared.observability.console_text import sentence, text_line


def test_decision_outcome_reads_as_a_sentence_without_its_ids():
    # T-3807: ids and hashes stay in the central record; a code reads as words
    msg = ("decision_outcome decision_id=d-1 symbol=NIFTY outcome=BLOCK reasons=NO_LIVE_SOURCE strategy=pipeline-v1 "
           "policy=abc123def456")
    assert sentence(msg) == "Decision BLOCK for NIFTY (reasons no live source, strategy pipeline-v1)"


def test_desk_action_reads_as_a_sentence():
    assert (text_line({'level': 'INFO', 'message': 'desk_action item=ev-9 action=APPROVE symbol=RELIANCE status=APPROVED'})
            == 'INFO  Ideas APPROVE on RELIANCE (item ev-9, status APPROVED)')


def test_feed_and_research_events_use_their_phrase_plus_the_record_fields():
    assert (text_line({'level': 'INFO', 'message': 'ws_connected', 'event': 'ws_connected',
                       'fields': {'subscribed': 180, 'watch': 2, 'reconnects': 0}})
            == 'INFO  Kite live feed connected (subscribed 180, watch 2, reconnects 0)')
    assert (text_line({'level': 'INFO', 'message': 'backtest_gate_certify_started', 'event': 'backtest_gate_certify_started',
                       'fields': {'config_version': 'v1', 'trades': 10, 'certify': True}})
            == 'INFO  Research: certification run started (config version v1, trades 10, certify yes)')
    assert sentence('backtest_gate_certify', 'backtest_gate_certify') == 'Research: certification run finished'
    assert sentence('backtest_gate_cache_started', 'backtest_gate_cache_started') == 'Research: gate cache build started'
    assert sentence('backtest_gate_cache_written', 'backtest_gate_cache_written') == 'Research: gate cache written'
