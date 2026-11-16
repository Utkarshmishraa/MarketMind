"""Owner 16 Nov 2026: "make sure we are not doing the fetching again and again but append what has changed". Audit
17 Nov 2026 (local-data/reviews/2026-11-17-db-backend-audit.md section 4): the after-close option fetchers (session
options, traded contracts, signal contracts, watch band, near-ATM band) stored no EMPTY answer, so 15,895 of 28,483
near-ATM band contract-session reads (56 %) that came back empty were asked of Kite again on every later run.

Now one rule (shared.contracts.history_gaps) says what is still missing: a FINAL session held, or answered empty once it
was final, is never asked again; a session not yet final is. SYNTHETIC fixtures, a counting fake Kite client, fixed
clocks, no network. The fetcher tests fail on the code before this change (the second run asks Kite again)."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime

import httpx

from backtest.tools import fetch_session_options as fso
from backtest.tools import fetch_watch_band as band_tool
from shared.contracts import history_gaps as gaps
from shared.session import IST

try:
    from .test_t3291_capture import SESSION, _band_fixture
except ImportError:                                                     # pragma: no cover
    from test_t3291_capture import SESSION, _band_fixture

IN_SESSION = datetime(2026, 11, 6, 11, 0, tzinfo=IST)        # Fri 6 Nov, market open
SAME_EVENING = datetime(2026, 11, 6, 19, 0, tzinfo=IST)      # Fri 6 Nov, closed and settled
NEXT_WEEK = datetime(2026, 11, 10, 20, 0, tzinfo=IST)


class EmptyKite:
    """Answers every history read with no candles, counting the reads."""
    def __init__(self):
        self.asked = 0

    async def get(self, url, headers=None, params=None):
        self.asked += 1
        return httpx.Response(200, json={"provider": "KITE", "candles": []}, request=httpx.Request("GET", url))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


# ------------------------------------------------------------------------------------------- the one rule
def test_a_day_is_final_only_once_its_bars_can_no_longer_change():
    assert not gaps.day_final("minute", SESSION, IN_SESSION)            # still trading
    assert gaps.day_final("minute", SESSION, SAME_EVENING)              # closed and settled
    assert not gaps.day_final("day", SESSION, SAME_EVENING)             # the same-evening day candle is provisional
    assert gaps.day_final("day", SESSION, NEXT_WEEK)
    assert not gaps.day_final("minute", date(2026, 11, 9), SAME_EVENING)   # a later session


def test_a_final_day_held_or_answered_empty_after_it_was_final_is_not_missing():
    days = [date(2026, 11, 5), SESSION, date(2026, 11, 9)]
    early = gaps.note_answers("minute", days, set(), IN_SESSION)        # 5 Nov final; 6 Nov still trading: no record
    assert set(early) == {"2026-11-05"} and early["2026-11-05"]["state"] == gaps.KITE_EMPTY
    assert gaps.still_missing("minute", days, set(), early, SAME_EVENING) == [SESSION, date(2026, 11, 9)]
    late = {**early, **gaps.note_answers("minute", [SESSION], set(), SAME_EVENING)}
    assert gaps.still_missing("minute", days, set(), late, NEXT_WEEK) == [date(2026, 11, 9)]   # never asked
    assert gaps.still_missing("minute", days, {date(2026, 11, 9)}, {}, NEXT_WEEK) == [date(2026, 11, 5), SESSION]
    # an empty answer asked while the day was still trading proves nothing
    assert not gaps.settled_empty("minute", SESSION, {"state": gaps.KITE_EMPTY, "asked_at": IN_SESSION.isoformat()})


# ------------------------------------------------------------------------------------------- the band (watch / near-ATM)
def test_the_band_never_asks_kite_again_for_a_contract_session_it_answered_empty(tmp_path):
    state, data, out, params = _band_fixture(tmp_path, [SESSION])
    first = band_tool.plan([SESSION], tmp_path / "none.sqlite3", out, SESSION, state=state, data_root=data,
                           my_strategies=False, params=params, now=NEXT_WEEK)
    kite = EmptyKite()
    tally = asyncio.run(band_tool.fetch_all(first["todo"], out, client_factory=lambda: kite, now=NEXT_WEEK))
    assert tally["empty"] == len(first["todo"]) == kite.asked > 0
    assert band_tool.still_missing(first["todo"], out, NEXT_WEEK) == []       # Kite has nothing: not missing
    again = band_tool.plan([SESSION], tmp_path / "none.sqlite3", out, SESSION, state=state, data_root=data,
                           my_strategies=False, params=params, now=NEXT_WEEK)
    assert again["todo"] == {}                                                # old code: every contract asked again
    assert again["counts"]["known_empty"] == len(first["todo"])
    assert not list(out.glob("*.json"))                                       # no bar file for a contract with no bars


def test_the_band_asks_again_when_the_empty_answer_came_before_the_session_was_final(tmp_path):
    state, data, out, params = _band_fixture(tmp_path, [SESSION])
    first = band_tool.plan([SESSION], tmp_path / "none.sqlite3", out, SESSION, state=state, data_root=data,
                           my_strategies=False, params=params, now=IN_SESSION)
    asyncio.run(band_tool.fetch_all(first["todo"], out, client_factory=EmptyKite, now=IN_SESSION))
    again = band_tool.plan([SESSION], tmp_path / "none.sqlite3", out, SESSION, state=state, data_root=data,
                           my_strategies=False, params=params, now=SAME_EVENING)
    assert set(again["todo"]) == set(first["todo"]) and again["counts"]["known_empty"] == 0


# ------------------------------------------------------------------------------------------- session / traded / signal
def test_the_session_archive_asks_an_empty_contract_once(tmp_path):
    jobs = [("NIFTY26NOV25500CE", {"instrument_token": 1001}, tmp_path, "OPTION")]
    kite = EmptyKite()

    async def run(summary):
        await fso.archive_contracts(kite, jobs, SESSION, summary, now=NEXT_WEEK)
        return summary
    first = asyncio.run(run({"written": 0, "already": 0, "empty": 0, "failed": 0}))
    second = asyncio.run(run({"written": 0, "already": 0, "empty": 0, "failed": 0}))
    assert first["empty"] == 1 and second["known_empty"] == 1 and second["empty"] == 0
    assert kite.asked == 1                                                    # old code: 2
    assert json.loads(fso.asked_path(tmp_path / "NIFTY26NOV25500CE.json").read_text(encoding="utf-8"))["asked"] == {
        SESSION.isoformat(): {"state": gaps.KITE_EMPTY, "asked_at": NEXT_WEEK.isoformat(timespec="seconds")}}
