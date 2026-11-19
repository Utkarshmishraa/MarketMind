"""T-3763 wired: the scanner judges each name's closing 5-minute candle against the stored time-of-day profile and the opportunity board
says so in words. Fixed session, SIMULATED candles. The old code had the pure rule only: nothing read the stored table or flagged a live bar."""
from __future__ import annotations

from ideas import opportunities_router as orr, unusual_bars
from ideas.ideas import next_up
from ideas.tests.test_next_up_scanner import _Collector, _Service, _scan

BUCKET_OF_THE_LAST_CANDLE = 5      # a scan at 30 minutes closes the candle opened at 09:40: minutes after the open // 5


def table(volume_p95=2000.0, range_p95=5.0, sessions=20, state="OK"):
    row = {"sessions": sessions, "state": state, "volume": {"p50": 1000.0, "p95": volume_p95, "p98": volume_p95 * 1.5},
           "range_pct": {"p50": 0.1, "p95": range_p95, "p98": range_p95 * 1.2}}
    return {"built_at": "2026-11-19T16:30:00+05:30", "instruments": {"AAA": {"windows": {"20": {str(BUCKET_OF_THE_LAST_CANDLE): row}}}}}


def shortlist_after_a_scan(monkeypatch, body):
    monkeypatch.setattr(unusual_bars, "table", lambda: body)
    collector = _Collector()
    scanner = next_up.NextUpScanner(_Service(), read=collector)
    _scan(scanner, collector, 30)
    return {p["symbol"]: p for p in scanner.view()["shortlist"]}


def test_a_candle_above_the_names_own_95th_percentile_volume_for_the_hour_is_flagged_and_a_name_with_no_profile_is_not(monkeypatch):
    picks = shortlist_after_a_scan(monkeypatch, table())
    flags = picks["AAA"]["unusual"]
    assert [f["flag"] for f in flags] == ["VOLUME_UNUSUAL"]                    # 5 x 1,000 a minute against a p95 of 2,000; the range is usual
    assert flags[0]["above"] == "p95" and flags[0]["window"] == 20 and flags[0]["value"] == 5000.0
    assert all(p["unusual"] == [] for s, p in picks.items() if s != "AAA")      # BBB and CCC have no stored profile: never a flag on a guess


def test_a_bucket_with_too_few_stored_sessions_flags_nothing_and_no_stored_table_flags_nothing(monkeypatch):
    assert shortlist_after_a_scan(monkeypatch, table(sessions=12, state="NOT ENOUGH DATA"))["AAA"]["unusual"] == []
    assert shortlist_after_a_scan(monkeypatch, None)["AAA"]["unusual"] == []


def test_the_board_row_carries_the_flag_in_plain_words():
    flag = {"flag": "VOLUME_UNUSUAL", "value": 5000.0, "above": "p95", "edge": 2000.0, "window": 20, "sessions": 20}
    rows = orr.candidates([{"symbol": "AAA", "side": "CE", "distance_pct": 0.4, "unusual": [flag]},
                           {"symbol": "BBB", "side": "PE", "distance_pct": 0.4}], {})
    assert rows[0]["unusual"] == ["volume 5,000 is above 95% of this time of day over the last 20 sessions"]
    assert rows[1]["unusual"] == []
