"""T-3766: unusual single-strike activity and its record (backtest.research.strike_activity). Hand-counted fixtures; no store, no clock.
The old code had no detector of one strike against its own time-matched norm."""
from __future__ import annotations

from backtest.research import strike_activity as sa


def norm(values):
    return {"oi_change": list(values), "volume": [v * 10 for v in values]}


PAST = list(range(1, 21))                       # 1..20: its 95th percentile is 19.05


def test_a_strike_is_unusual_above_the_95th_percentile_of_its_own_side_and_distance():
    norms = {("CE", 0): norm(PAST), ("PE", 0): norm(PAST), ("CE", 1): norm(PAST)}
    now = {("CE", 0): {"strike": 24000, "oi_change": 25, "volume": 50, "price_change": 4.0},     # OI above 19.05, volume 50 below 190.5
           ("PE", 0): {"strike": 24000, "oi_change": 19.05, "volume": 300, "price_change": -2.0},  # OI at the edge: not above; volume above
           ("CE", 1): {"strike": 24050, "oi_change": 3, "volume": 20, "price_change": 1.0}}
    got = sa.detect(now, norms)
    assert [(e["side"], e["steps_from_atm"], e["metric"]) for e in got] == [("CE", 0, "oi_change"), ("PE", 0, "volume")]
    assert got[0]["edge"] == 19.05 and got[0]["above"] == "p95" and got[0]["sessions"] == 20
    assert got[0]["buildup"] == "LONG_BUILDUP" and got[1]["buildup"] == "SHORT_BUILDUP"   # PE: OI up, price down
    assert sa.LABEL.startswith("RESEARCH / UNCALIBRATED")


def test_the_pe_event_names_its_buildup_from_price_and_oi():
    now = {("PE", 0): {"strike": 24000, "oi_change": 25, "volume": 1, "price_change": -2.0}}
    assert sa.detect(now, {("PE", 0): norm(PAST)})[0]["buildup"] == "SHORT_BUILDUP"
    assert [sa.buildup(p, o) for p, o in ((1, 1), (-1, 1), (1, -1), (-1, -1), (0, 1), (1, None))] == [
        "LONG_BUILDUP", "SHORT_BUILDUP", "SHORT_COVERING", "LONG_UNWINDING", None, None]


def test_a_norm_with_fewer_than_twenty_sessions_or_no_norm_judges_nothing():
    now = {("CE", 0): {"strike": 24000, "oi_change": 1e9, "volume": 1e9, "price_change": 1.0}}
    assert sa.detect(now, {("CE", 0): norm(PAST[:19])}) == [] and sa.detect(now, {}) == []
    assert sa.detect(now, {("CE", 0): {"oi_change": PAST + [None] * 5, "volume": PAST}})[0]["metric"] in ("oi_change", "volume")


def test_toward_means_nearer_the_strike_than_where_it_fired():
    assert sa.toward(24100, 24040, 24000) is True and sa.toward(24100, 24160, 24000) is False and sa.toward(24100, 24100, 24000) is False


def test_the_record_says_not_measured_yet_under_forty_events_and_counts_toward_moves_after():
    few = [{"index": "NIFTY", "strike": 24000, "price": 24100, "close": 24050}] * 39
    got = sa.grade_events(few, 0.5)
    assert got["indices"]["NIFTY"] == {"events": 39, "measured": False, "words": "not measured yet (39 of 40 events)"}
    rows = ([{"index": "NIFTY", "strike": 24000, "price": 24100, "close": 24050}] * 30
            + [{"index": "NIFTY", "strike": 24000, "price": 24100, "close": 24200}] * 10
            + [{"index": "BANKNIFTY", "strike": 52000, "price": 52100, "close": 52050}] * 5)
    got = sa.grade_events(rows, 0.5)
    nifty = got["indices"]["NIFTY"]
    assert nifty["measured"] is True and (nifty["toward"], nifty["toward_pct"], nifty["base_pct"]) == (30, 75.0, 50.0)
    assert nifty["interval"][0] < 0.75 < nifty["interval"][1]
    assert got["indices"]["BANKNIFTY"]["measured"] is False
