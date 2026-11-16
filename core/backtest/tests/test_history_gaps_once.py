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
from datetime import date, datetime, timedelta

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
    evening = {**early, **gaps.note_answers("minute", [SESSION], set(), SAME_EVENING)}
    # review 17 Nov: an empty answer of the same evening is not settled (Kite's overnight transients): asked again
    assert gaps.still_missing("minute", days, set(), evening, NEXT_WEEK) == [SESSION, date(2026, 11, 9)]
    late = {**early, **gaps.note_answers("minute", [SESSION], set(), NEXT_WEEK)}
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


# ------------------------------------------------------------------------------------------- the backtest night fetch
def test_the_night_fetch_asks_whole_days_with_the_shared_corporate_action_reread(tmp_path):
    """Old code: day windows ran from a session's open to "now" (an exact window at market-data: a Kite call every
    time, even for days ideas had read) and the overlap check was a Kite read of its own every night."""
    try:
        from . import test_t2797_t2798_night_fetch as night
    except ImportError:                                                 # pragma: no cover
        import test_t2797_t2798_night_fetch as night

    class Market(night.Market):
        def __init__(self):
            super().__init__()
            self.params = []

        async def get(self, url, headers=None, params=None):
            if "/historical/" in url:
                self.params.append(dict(params))
            return await super().get(url, headers, params)
    night.root_with(tmp_path, night.WINDOW[:-2])
    market = Market()
    night.run(tmp_path, market)
    assert market.params
    assert all(p["from"].endswith("00:00:00") and p["to"].endswith("23:59:59") for p in market.params)
    assert all(p.get("recheck") == "true" for p in market.params)      # the overlap rides on market-data's re-read


# ------------------------------------------------------------------------------------------- the replay universe
class UniverseKite:
    """market-data in small for fetch_universe: one NSE name; history answers ``rows`` and records each window."""
    def __init__(self, rows):
        self.rows, self.windows = rows, []

    def handler(self, request):
        if request.url.path == "/api/market/instruments/NSE":
            return httpx.Response(200, json={"provider": "KITE", "exchange": "NSE", "instruments": [
                {"instrument_token": 101, "tradingsymbol": "AAA", "segment": "NSE"}]})
        self.windows.append((request.url.path.rsplit("/", 1)[1], request.url.params["from"], request.url.params["to"]))
        return httpx.Response(200, json={"provider": "KITE", "candles": self.rows})

    def factory(self):
        return lambda: httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


def _universe(tmp_path, monkeypatch, days, close=lambda d: 100.0, asked=None):
    """A replay universe of one name, AAA, whose day and 15-minute files hold one candle on each of ``days``."""
    from backtest.tools import fetch_universe
    (tmp_path / "catalogue").mkdir(exist_ok=True)
    (tmp_path / "catalogue" / "nifty_total_market.json").write_text(json.dumps({"rows": [{"symbol": "AAA"}]}))
    monkeypatch.setattr(fetch_universe, "option_underlyings", lambda: set())
    for interval in ("day", "15minute"):
        folder = tmp_path / "universe" / interval
        folder.mkdir(parents=True, exist_ok=True)
        stamp = "00:00" if interval == "day" else "09:15"
        rows = [[f"{d.isoformat()}T{stamp}:00+0530", close(d), close(d), close(d), close(d), 1] for d in days]
        (folder / "AAA.json").write_text(json.dumps({"candles": rows, **({"asked": asked} if asked else {})}))
    return fetch_universe


def _sessions(first: date, last: date) -> list[date]:
    import shared.session
    return [first + timedelta(days=k) for k in range((last - first).days + 1)
            if shared.session.may_be_session(first + timedelta(days=k))]


def _run_universe(fetch_universe, tmp_path, kite, now=NEXT_WEEK, end="2026-11-06"):
    return asyncio.run(fetch_universe.main("2026-10-16", end, 30, client_factory=kite.factory(), data_dir=tmp_path,
                                           now=now))


def test_the_replay_universe_asks_once_from_the_overlap_and_never_reasks_an_empty_session(tmp_path, monkeypatch):
    """Old code: a file not reaching the end date was downloaded WHOLE again (450 days of day candles), and a name with
    no candle on the end date (suspended) was asked again every night."""
    held = _sessions(date(2026, 9, 1), date(2026, 11, 5))
    fetch_universe = _universe(tmp_path, monkeypatch, held)
    first = UniverseKite([])                                            # suspended on 6 Nov: Kite has nothing
    assert _run_universe(fetch_universe, tmp_path, first)["due"] == 2
    # one read per file from the re-adjust overlap before the newest stored day, never the whole window
    assert sorted(first.windows) == [("15minute", "2026-10-29 00:00:00", "2026-11-06 23:59:59"),
                                     ("day", "2026-10-29 00:00:00", "2026-11-06 23:59:59")]
    again = UniverseKite([])
    assert _run_universe(fetch_universe, tmp_path, again)["due"] == 0 and again.windows == []   # settled: not asked
    stored = json.loads((tmp_path / "universe" / "day" / "AAA.json").read_text())
    assert len(stored["candles"]) == len(held)                         # nothing lost


def test_a_universe_hole_stays_due_until_filled_or_settled_and_its_record_is_kept(tmp_path, monkeypatch):
    """Review finding 3c: a one-night gap was recorded and then dropped from ``asked`` when newer bars arrived."""
    hole = date(2026, 11, 3)
    held = [d for d in _sessions(date(2026, 9, 1), SESSION) if d != hole]
    fetch_universe = _universe(tmp_path, monkeypatch, held)
    first = UniverseKite([])                                            # old code: current to 6 Nov, the hole never asked
    _run_universe(fetch_universe, tmp_path, first)
    assert sorted(first.windows) == [("15minute", "2026-10-30 00:00:00", "2026-11-06 23:59:59"),
                                     ("day", "2026-10-30 00:00:00", "2026-11-06 23:59:59")]
    new_day = date(2026, 11, 9)
    newer = UniverseKite([[f"{new_day.isoformat()}T00:00:00+0530", 1, 1, 1, 1, 1]])
    _run_universe(fetch_universe, tmp_path, newer, end=new_day.isoformat())   # newer bars arrive
    asked = json.loads((tmp_path / "universe" / "day" / "AAA.json").read_text())["asked"]
    assert asked[hole.isoformat()]["state"] == "KITE_EMPTY"           # kept while the day has no candle
    last = UniverseKite([])
    assert _run_universe(fetch_universe, tmp_path, last, end=new_day.isoformat())["due"] == 0 and last.windows == []


def test_the_universe_replaces_a_provisional_close_and_refetches_on_a_readjustment(tmp_path, monkeypatch):
    """Review finding 3a/3b: the evening's pre-auction day close was never corrected and a split never noticed."""
    held = _sessions(date(2026, 9, 1), SESSION)
    evening = SAME_EVENING.isoformat(timespec="seconds")
    fetch_universe = _universe(tmp_path, monkeypatch, held, close=lambda d: 100.0,
                               asked={SESSION.isoformat(): {"state": "BARS", "asked_at": evening}})
    final = UniverseKite([[f"{SESSION.isoformat()}T00:00:00+0530", 100, 100, 100, 101.5, 1]])
    _run_universe(fetch_universe, tmp_path, final)                     # 6 Nov read the same evening: due again
    day = json.loads((tmp_path / "universe" / "day" / "AAA.json").read_text())
    assert day["candles"][-1][4] == 101.5 and "readjusted" not in day  # the newest close corrected, no re-adjustment
    split = UniverseKite([[f"{d.isoformat()}T00:00:00+0530", 50, 50, 50, 50.0, 1]
                          for d in _sessions(date(2026, 10, 1), SESSION)])
    fresh = date(2026, 11, 9)
    _run_universe(fetch_universe, tmp_path, split, end=fresh.isoformat())   # a new session is due; closes moved
    day = json.loads((tmp_path / "universe" / "day" / "AAA.json").read_text())
    assert day["readjusted"]["moved"] and {c[4] for c in day["candles"]} == {50.0}   # the file was replaced


# ------------------------------------------------------------------------------------------- the minute history archive
def test_the_minute_archive_counts_a_session_kite_answered_empty_as_answered():
    """Old code: a stock with no minute on a session (suspended) never covered its span, so every pass asked again."""
    from backtest.tools import fetch_minute_history as fmh
    first, last = date(2026, 11, 5), SESSION
    meta = {"from": first.isoformat(), "to": last.isoformat(), "candles": []}
    assert not fmh.covers(meta, first, last, "STOCK", now=NEXT_WEEK)
    assert set(fmh.empty_answers(first, last, [], IN_SESSION)) == {"2026-11-05"}   # 6 Nov still trading: no record
    meta["asked"] = fmh.empty_answers(first, last, [], NEXT_WEEK)
    assert fmh.covers(meta, first, last, "STOCK", now=NEXT_WEEK)


# ------------------------------------------------------------------------------------------- review 17 Nov: the option jobs
def test_an_empty_answer_of_the_night_is_asked_again_once_settled(tmp_path):
    """Review finding 2: the evening jobs run right after the close, and Kite answered the 4 Nov day candle with nothing
    at 01:37 on 5 Nov (a transient): an empty answer before the next morning is not final."""
    jobs = [("NIFTY26NOV25500CE", {"instrument_token": 1001}, tmp_path, "OPTION")]
    kite = EmptyKite()

    async def run(now):
        summary = {"written": 0, "already": 0, "empty": 0, "failed": 0}
        await fso.archive_contracts(kite, jobs, SESSION, summary, now=now)
        return summary
    asyncio.run(run(datetime(2026, 11, 7, 1, 30, tzinfo=IST)))           # the night run
    asyncio.run(run(NEXT_WEEK))                                          # old fix: never asked again
    third = asyncio.run(run(NEXT_WEEK))
    assert kite.asked == 2 and third["known_empty"] == 1


def test_a_window_that_misses_an_evening_special_session_records_nothing_for_it():
    """Review finding 2: a fixed 00:00-16:00 window said nothing about an evening special session (Muhurat 1 Nov 2024),
    yet its empty answer was recorded for good. The window now runs to the session's own end, and only sessions it
    wholly covered are recorded."""
    import shared.session
    muhurat = date(2024, 11, 1)                                          # 18:00-19:00 (Sun 8 Nov 2026 ended 15:40)
    end = shared.session.fetch_end(muhurat)
    assert end.hour >= 16                                                # an evening session
    start, stop = fso.request_window([muhurat])
    assert stop >= end and gaps.covered_sessions([muhurat], start, stop) == [muhurat]
    fixed = (datetime(2024, 11, 1, 0, 0, tzinfo=IST), datetime(2024, 11, 1, 16, 0, tzinfo=IST))
    assert gaps.covered_sessions([muhurat], *fixed) == []
