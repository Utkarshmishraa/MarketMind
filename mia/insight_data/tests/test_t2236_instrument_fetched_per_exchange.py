"""T-2236 (live Thu 29 Oct 2026: System > Checks read 'Kite list 09:44' although market-data was up from 07:30 and the
T-1950 rule asks Kite for the day's list from 08:35): the contract facts reported ONE fetch time shared by every
exchange's list, so whichever list loaded last (a BSE / BFO list first read at 09:44 by the positions page, or an NSE
list Kite had not regenerated yet, carrying the previous session's file time) was shown as the NFO list's time, and
decisions judged the index option facts by it. Now each exchange keeps its own fetch time and the contract facts read
the NFO one. SIMULATED Kite, fixed clocks, no network."""
from __future__ import annotations

import asyncio
import os
from datetime import datetime

from insight_data.options import IST
from insight_data.tests.test_t1767_g3_time_aware import DUMP, instruments  # noqa: F401 - fixture

THU_0836 = datetime(2026, 10, 29, 8, 36, tzinfo=IST)
THU_0944 = datetime(2026, 10, 29, 9, 44, tzinfo=IST)


def test_a_later_list_of_another_exchange_does_not_change_the_nfo_lists_fetch_time(instruments):
    client, state, calls, cache = instruments
    state["now"] = THU_0836
    asyncio.run(client.instruments("NFO"))
    assert client.instruments_fetched_at["NFO"].startswith("2026-10-29T08:36")
    state["now"] = THU_0944
    asyncio.run(client.instruments("BFO"))                       # first BFO read of the day, at 09:44
    assert client.instruments_fetched_at["NFO"].startswith("2026-10-29T08:36")   # old code: 09:44 (one shared field)
    assert client.instruments_fetched_at["BFO"].startswith("2026-10-29T09:44")


def test_an_nse_list_kite_has_not_regenerated_does_not_make_the_nfo_list_look_early(instruments):
    client, state, calls, cache = instruments
    wed = cache / "instruments-NSE-2026-10-28.csv"
    wed.write_text(DUMP.format(lot=1), encoding="utf-8")
    os.utime(wed, (datetime(2026, 10, 28, 8, 40, tzinfo=IST).timestamp(),) * 2)
    state["now"] = THU_0836
    asyncio.run(client.instruments("NFO"))                       # today's NFO list (differs from any older file)
    state["answer"] = DUMP.format(lot=1)                         # Kite still serves Wednesday's NSE list
    asyncio.run(client.instruments("NSE"))
    assert client.instruments_list["NSE"]["day"] == "2026-10-28"
    assert client.instruments_fetched_at["NSE"].startswith("2026-10-28T08:40")
    assert client.instruments_fetched_at["NFO"].startswith("2026-10-29T08:36")   # old code: 2026-10-28T08:40 (EARLY)
