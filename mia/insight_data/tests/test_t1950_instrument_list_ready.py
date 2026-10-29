"""T-1950 (live Mon 26 Oct 2026): decisions wants a Kite instrument list fetched after the day's list is published
(08:35) but market-data served Friday's list until the 09:00 pre-open (the quiet-spell day), and reported Friday's file
read at 06:50 as "fetched 06:50"; every index option's contract facts stayed CONTRACT_FACTS_EARLY 08:35-09:00. Now one
rule (market_schedule.instrument_list_day): today's list from 08:35 on a trading day; a list read from disk carries its
file's time; a Kite answer identical to the previous session's list is not stored as today's. SIMULATED Kite, fixed
clocks."""
from __future__ import annotations

import asyncio
import os
from datetime import datetime

import pytest

import market_schedule
from insight_data.kite import instrument_day
from insight_data.options import IST
from insight_data.tests.test_t1767_g3_time_aware import DUMP, instruments  # noqa: F401 - fixture

MON_0830 = datetime(2026, 10, 26, 8, 30, tzinfo=IST)
MON_0836 = datetime(2026, 10, 26, 8, 36, tzinfo=IST)
MON_0838 = datetime(2026, 10, 26, 8, 38, tzinfo=IST)


@pytest.mark.parametrize("now, day", [
    (MON_0830, "2026-10-23"),                                   # before the list is published: Friday's
    (MON_0836, "2026-10-26"),                                   # old code: 2026-10-23 until the 09:00 pre-open
    (datetime(2026, 10, 25, 12, 0, tzinfo=IST), "2026-10-23"),  # Sunday
    (datetime(2026, 10, 26, 16, 0, tzinfo=IST), "2026-10-26")])
def test_the_list_day_turns_when_kite_publishes_the_days_list(now, day):
    assert instrument_day(now).isoformat() == day
    assert market_schedule.instrument_list_day(now).isoformat() == day


def test_todays_list_is_fetched_after_the_ready_time_not_at_the_pre_open(instruments):
    client, state, calls, cache = instruments
    friday = cache / "instruments-NFO-2026-10-23.csv"
    friday.write_text(DUMP.format(lot=75), encoding="utf-8")
    os.utime(friday, (datetime(2026, 10, 23, 8, 40, tzinfo=IST).timestamp(),) * 2)
    state["now"] = MON_0830
    asyncio.run(client.instruments("NFO"))
    assert calls == [] and client.instruments_fetched_at["NFO"].startswith("2026-10-23T08:40")   # old: "now" (Monday 08:30)
    state["now"] = MON_0836
    rows = asyncio.run(client.instruments("NFO"))
    assert rows[0]["lot_size"] == "65" and len(calls) == 1      # old code: Friday's list, no Kite call until 09:00
    assert client.instruments_list["NFO"] == {"day": "2026-10-26", "fallback_reason": None}
    assert (cache / "instruments-NFO-2026-10-26.csv").is_file()
    assert client.instruments_fetched_at["NFO"].startswith("2026-10-26T08:36")


def test_a_list_kite_has_not_regenerated_yet_is_not_stored_as_todays(instruments):
    client, state, calls, cache = instruments
    friday = cache / "instruments-NFO-2026-10-23.csv"
    friday.write_text(DUMP.format(lot=75), encoding="utf-8")
    os.utime(friday, (datetime(2026, 10, 23, 8, 40, tzinfo=IST).timestamp(),) * 2)
    state["now"], state["answer"] = MON_0836, DUMP.format(lot=75)   # Kite still serves Friday's dump
    rows = asyncio.run(client.instruments("NFO"))
    assert rows[0]["lot_size"] == "75" and len(calls) == 1
    assert not (cache / "instruments-NFO-2026-10-26.csv").exists()   # old code: stored as Monday's, kept all day
    assert client.instruments_list["NFO"]["day"] == "2026-10-23"
    assert client.instruments_fetched_at["NFO"].startswith("2026-10-23T08:40")  # contract facts stay EARLY (fail closed)
    asyncio.run(client.instruments("NFO"))
    assert len(calls) == 1                                       # asked again only after INSTRUMENTS_RETRY_S
    client._instruments_retry_at["NFO"] = 0.0                    # the retry window has passed
    state["now"], state["answer"] = MON_0838, DUMP.format(lot=65)
    assert asyncio.run(client.instruments("NFO"))[0]["lot_size"] == "65" and len(calls) == 2
    assert (cache / "instruments-NFO-2026-10-26.csv").is_file()
