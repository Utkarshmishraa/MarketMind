from datetime import datetime, timedelta, timezone

from ideas.paper_timing_audit import drawdown, entry_decision, exit_walk, first_fires, summarise, timing_screen


def test_audit_joins_by_session_and_earliest_aware_fire():
    alerts = first_fires([
        ("2026-12-03", "a", "2026-12-03T09:30:00"),
        ("2026-12-03", "a", "2026-12-03T09:30:10+05:30"),
        ("2026-12-03", "a", "2026-12-03T04:00:00+00:00"),
    ])
    row = {"session": "2026-12-03", "idea_id": "a", "entry_at": "2026-12-03T04:00:05+00:00",
           "entry_quote_at": "2026-12-03T04:00:05+00:00", "entry_fill_basis": "TAPE", "net_r": 1}
    screen = timing_screen([row, {**row, "session": "2026-12-04"}], alerts, (0, 5, 15))
    assert screen["matched_scored_rows"] == 1
    assert screen["median_alert_minus_entry_seconds"] == -5
    assert screen["by_delay_seconds"][0] == {"TIMING_SCREEN_ONLY": 1, "NO_ENTRY_ALERT": 1}
    assert screen["by_delay_seconds"][5] == screen["by_delay_seconds"][0]
    assert screen["by_delay_seconds"][15] == {"BEFORE_ALERT_OR_DELAY": 1, "NO_ENTRY_ALERT": 1}


def test_audit_excludes_legacy_fallbacks_and_mismatched_quote_times():
    session = "2026-12-03"
    base = {"session": session, "entry_at": "2026-12-03T04:00:01+00:00", "entry_fill_basis": "FALLBACK"}
    alerts = first_fires([(session, key, "2026-12-03T04:00:00+00:00") for key in ("a", "b", "c")])
    alerts[(session, "d")] = None
    screen = timing_screen([
        {**base, "idea_id": "a"},
        {**base, "idea_id": "b", "entry_fill_basis": "ALERT_QUOTE", "entry_quote_at": "2026-12-03T04:00:02+00:00"},
        {**base, "idea_id": "c", "entry_at": None},
        {**base, "idea_id": "d"},
    ], alerts, (0,))
    assert screen["by_delay_seconds"][0] == {
        "NO_TIMESTAMPED_SIDE_QUOTE": 1, "QUOTE_TIME_DIFFERS_FROM_ENTRY": 1,
        "MISSING_ENTRY_TIMESTAMP": 1, "MISSING_ALERT_TIMESTAMP": 1,
    }


T0 = datetime(2026, 12, 4, 10, 0, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
ROW = {"idea_id": "i1", "kind": "OPTION", "side": "BUY", "tradingsymbol": "X", "card_entry": 100.0, "stop": 90.0,
       "target_1": 120.0, "lot_size": 10}


class Tape:
    def __init__(self, quotes):   # (seconds after T0, bid, ask)
        self.quotes = quotes

    def quotes_between(self, symbol, start, end):
        for s, bid, ask in self.quotes:
            at = T0 + timedelta(seconds=s)
            if start <= at <= end:
                yield {"leg": {"bidprice": bid, "askPrice": ask}, "replay": {"recorded_at": at.isoformat()}}


def status(quotes, delay=0, fired=T0, row=ROW, **limits):
    return entry_decision(row, Tape(quotes), fired, delay, **limits)["status"]


def test_executable_entry_never_precedes_alert_plus_delay_and_rejects_are_named():
    got = entry_decision(ROW, Tape([(-5, 99, 100), (20, 99, 101)]), T0, 15)
    assert got["status"] == "FILLED" and got["ask"] == 101 and got["at"] == T0 + timedelta(seconds=20)
    assert status([(1, 99, 100)], fired=None) == "NO_ALERT" and status([]) == "NO_QUOTE"
    assert status([(45, 99, 100)]) == "STALE_QUOTE"
    assert status([(1, 119, 121)]) == "TARGET_REACHED" and status([(1, 88, 89)]) == "INVALIDATED"
    assert status([(1, 108, 109)]) == "ENTRY_CHASED"
    assert status([(1, 104, 105)], min_rr=2.0) == "RR_DESTROYED" and status([(1, 104, 105)]) == "FILLED"
    assert status([], row={**ROW, "kind": "EQUITY"}) == "NOT_MODELLED" and status([], row={**ROW, "stop": None}) == "NO_LEVELS"


def test_exit_is_a_recorded_bid_stop_first_and_open_stays_open():
    far = T0 + timedelta(hours=1)
    stop = exit_walk(ROW, Tape([(5, 95, 96), (10, 85, 86), (20, 125, 126)]), T0, None, far)
    assert stop["exit_type"] == "STOP" and stop["bid"] == 85
    assert exit_walk(ROW, Tape([(5, 95, 96), (10, 121, 122)]), T0, None, far)["exit_type"] == "TARGET"
    timed = exit_walk(ROW, Tape([(5, 100, 101), (60, 104, 105), (600, 80, 81)]), T0, T0 + timedelta(seconds=120), far)
    assert timed["exit_type"] == "RECORDED_EXIT" and timed["bid"] == 104
    assert exit_walk(ROW, Tape([(5, 100, 101)]), T0, None, far)["exit_type"] == "OPEN"


def test_summary_keeps_rejections_apart_and_drawdown_marks_open_positions():
    got = summarise([{"status": "NO_QUOTE"}, {"status": "FILLED_OPEN", "marks": [], "entry_fill": 1, "lot": 1},
                     {"status": "FILLED_CLOSED", "net_rupees_1_lot": 50.0, "marks": [], "entry_fill": 1, "lot": 1},
                     {"status": "FILLED_CLOSED", "net_rupees_1_lot": -20.0, "marks": [], "entry_fill": 1, "lot": 1}])
    assert got["closed"] == 2 and got["wins"] == 1 and got["net_rupees_1_lot"] == 30.0
    assert got["profit_factor"] == 2.5 and got["executable_rate"] == 0.75
    open_row = {"status": "FILLED_OPEN", "idea_id": "a", "entry_fill": 100.0, "lot": 10,
                "marks": [(T0, 100.0), (T0 + timedelta(minutes=1), 90.0), (T0 + timedelta(minutes=2), 95.0)]}
    assert drawdown([open_row]) == -100.0 and drawdown([{"status": "NO_QUOTE"}]) is None
