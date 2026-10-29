"""T-991: the near-ban warning fact on option cards, from NSE's MWPL / Future Equivalent OI (combineoi file).

Rules (primary sources, retrieved 29 Oct 2026): NSE/SURV/71090 Annexure 1 item 1.4 (alert once FutEq OI exceeds 60% of
MWPL); SEBI/HO/MRD/TPD-1/P/CIR/2025/79 paras 5.2.6 / 5.3.1 (ban when FutEq OI exceeds 95% of MWPL; trade only to
reduce). SIMULATED data in the file's real column layout, fixed dates. Fails on the old code: no parser, store or fact.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from market_events.sources import SourceUnavailable, parse_combined_oi
from orchestrator.ban_list import BAN_PCT, NEAR_BAN_ALERT_PCT, BanListStore, near_ban_fact

DAY = date(2026, 10, 27)
CSV = ("Date, ISIN, Scrip Name, NSE Symbol, MWPL, Open Interest, Future Equivalent Open Interest, Limit for Next Day\n"
       "27-OCT-2026,INE000S01011,SIMULATED NEAR LTD,SIMNEAR,1000000,900000,724000.5,250000\n"
       "27-OCT-2026,INE000S01029,SIMULATED BAN LTD,SIMBAN,1000000,1100000,962000,No Fresh Positions\n"
       "27-OCT-2026,INE000S01037,SIMULATED CALM LTD,SIMCALM,1000000,300000,150000,800000\n")


def test_parser_reads_the_combined_oi_layout():
    day, rows = parse_combined_oi(CSV)
    assert day == DAY
    by = {r["symbol"]: r for r in rows}
    assert by["SIMNEAR"] == {"symbol": "SIMNEAR", "mwpl": 1000000.0, "oi": 900000.0, "futeq_oi": 724000.5,
                             "no_fresh_positions": False, "next_day_limit": 250000.0}
    assert by["SIMBAN"]["no_fresh_positions"] is True and by["SIMBAN"]["next_day_limit"] is None


@pytest.mark.parametrize("bad", [
    CSV.replace("Future Equivalent Open Interest", "Delta OI"),                       # unknown header
    CSV.replace("724000.5", "n/a"),                                                   # unreadable figure
    CSV + "28-OCT-2026,INE000S01045,SIMULATED OTHER LTD,SIMOTH,10,1,1,9\n",           # two trade dates
])
def test_parser_fails_closed(bad):
    with pytest.raises(SourceUnavailable):
        parse_combined_oi(bad)


def test_fact_near_ban_text_with_as_of_date():
    fact = near_ban_fact("SIMNEAR", {"symbol": "SIMNEAR", "as_of_date": "2026-10-27", "mwpl": 1000000,
                                     "futeq_oi": 724000.5, "no_fresh_positions": False})
    assert fact["state"] == "NEAR" and fact["pct"] == 72.4 and fact["as_of"] == "2026-10-27"
    assert fact["text"] == ("Near the F&O ban: open interest at 72.4% of the market-wide limit (NSE, as of 2026-10-27); "
                            "new positions are barred at 95%")
    assert fact["information_only"] is True
    assert (NEAR_BAN_ALERT_PCT, BAN_PCT) == (60.0, 95.0)


def test_fact_in_ban_and_rounding_never_reaches_95_early():
    banned = near_ban_fact("SIMBAN", {"as_of_date": "2026-10-27", "mwpl": 1000000, "futeq_oi": 962000,
                                      "no_fresh_positions": True})
    assert banned["state"] == "BAN" and banned["text"].startswith("In the F&O ban: open interest at 96.2%")
    edge = near_ban_fact("X", {"as_of_date": "2026-10-27", "mwpl": 100000, "futeq_oi": 94997, "no_fresh_positions": False})
    assert edge["state"] == "NEAR" and edge["pct"] == 94.9


@pytest.mark.parametrize("level", [
    None,                                                                              # unknown
    {"as_of_date": "2026-10-27", "mwpl": 1000000, "futeq_oi": 150000},                 # 15%: below NSE's 60% alert
    {"as_of_date": "2026-10-27", "mwpl": 0, "futeq_oi": 5},                            # no limit: never a made-up %
    {"as_of_date": "2026-10-27", "mwpl": None, "futeq_oi": None},
    {"mwpl": 100, "futeq_oi": 90},                                                     # undated
])
def test_fact_shows_nothing_when_unknown_or_below_the_alert_level(level):
    assert near_ban_fact("SIM", level) is None


def test_store_round_trip_and_age_limit(tmp_path):
    store = BanListStore(tmp_path / "orchestrator.sqlite3")
    store.initialize()
    _, rows = parse_combined_oi(CSV)
    assert store.set_mwpl_levels(DAY, rows, source_url="https://example.invalid/combineoi_27102026.zip",
                                 fetched_at=datetime(2026, 10, 27, 13, 0, tzinfo=timezone.utc)) == 3
    level = store.mwpl_level("simnear", date(2026, 10, 28))
    assert level["as_of_date"] == "2026-10-27" and level["no_fresh_positions"] is False
    assert near_ban_fact("SIMNEAR", level)["pct"] == 72.4
    assert store.mwpl_level("SIMNEAR", date(2026, 10, 26)) is None       # never a later file for an earlier day
    assert store.mwpl_level("SIMNEAR", date(2026, 11, 5)) is None        # older than MWPL_MAX_AGE_DAYS: unknown
    assert store.mwpl_level("NOTLISTED", date(2026, 10, 28)) is None
    store.set_mwpl_levels(DAY, rows[:1])                                  # a reload replaces that day's rows
    assert store.mwpl_level("SIMBAN", date(2026, 10, 28)) is None
