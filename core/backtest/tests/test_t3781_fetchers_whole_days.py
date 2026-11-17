"""T-3781 second part (owner 16 Nov 2026: Kite history is fetched once, then only what changed is appended). Audit 17 Nov
2026 (local-data/reviews/2026-11-17-db-backend-audit.md section 4): the minute archive, the backtest night fetch, the VIX
job, the day close re-read and the manual history tool each kept their own window rule; windows ending at 16:00 or at
``fetch_end`` (15:40) end ON a bar open, so market-data took them as exact windows and asked Kite every time, also for
days it already held; the VIX job froze the evening's provisional day close for good; and the backfill ledger took one
same-evening empty answer as final. Now every one plans with shared.contracts.history_gaps.

SIMULATED market-data (fakes recording each history read), fixed clocks, the real session calendar, temp folders, no
network, no sleeps. Each test fails on the code before this change."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta

import httpx

import shared.session
from shared.contracts import history_gaps as gaps
from shared.contracts.kite_history import last_bar_open

IST = shared.session.IST
SESSION = date(2026, 11, 6)                                   # Fri 6 Nov 2026, a regular session
SAME_EVENING = datetime(2026, 11, 6, 19, 0, tzinfo=IST)       # closed and settled; the day candle still provisional
THAT_NIGHT = datetime(2026, 11, 7, 1, 30, tzinfo=IST)         # before the settle instant (7 Nov 08:03)
NEXT_EVENING = datetime(2026, 11, 9, 19, 0, tzinfo=IST)       # Mon 9 Nov, after its close
NEXT_WEEK = datetime(2026, 11, 13, 20, 0, tzinfo=IST)


def _whole_day(params: dict) -> bool:
    return params["from"].endswith("00:00:00") and params["to"].endswith("23:59:59")


# ------------------------------------------------------------------------------------------- the one window rule
def test_the_one_window_runs_midnight_to_23_59_59_and_never_ends_on_a_bar_open():
    start, end = gaps.window(date(2026, 10, 29), SESSION)
    assert (start, end) == (datetime(2026, 10, 29, tzinfo=IST), datetime(2026, 11, 6, 23, 59, 59, tzinfo=IST))
    for interval in ("minute", "5minute", "15minute", "60minute"):
        assert last_bar_open(interval, end) != end                    # strictly inside a bar: never an exact window
    assert gaps.covered_sessions([SESSION], start, end) == [SESSION]
    assert [w[0].date() for w in gaps.windows(date(2026, 11, 1), date(2026, 11, 10), 4)] == [
        date(2026, 11, 1), date(2026, 11, 5), date(2026, 11, 9)]
    # a window ending one second before the trading end still covers the session (no bar opens at fetch_end)
    assert gaps.covered_sessions([SESSION], start, shared.session.fetch_end(SESSION) - timedelta(seconds=1)) == [SESSION]


def test_a_same_evening_empty_answer_waits_for_the_settle_then_is_asked_once_more():
    """Old rule: asked again on every run of the same evening and night, though each answer was as unsettled."""
    record = gaps.note_answers("minute", [SESSION], set(), SAME_EVENING)
    assert gaps.still_missing("minute", [SESSION], set(), record, THAT_NIGHT) == []        # waits: old code [SESSION]
    assert gaps.still_missing("minute", [SESSION], set(), record, NEXT_WEEK) == [SESSION]   # asked once more
    settled = gaps.note_answers("minute", [SESSION], set(), NEXT_WEEK)
    assert gaps.still_missing("minute", [SESSION], set(), settled, NEXT_WEEK + timedelta(days=3)) == []
    assert not gaps.settled_empty("minute", SESSION, record)                               # never final by itself


# ------------------------------------------------------------------------------------------- the minute archive
class MinuteMarket:
    """market-data for fetch_minute_history: one NSE stock AAA (token 7); history answers ``rows`` and records params."""
    def __init__(self, rows):
        self.rows, self.params = rows, []

    def handler(self, request):
        if request.url.path == "/api/market/instruments/NSE":
            return httpx.Response(200, json={"provider": "KITE", "exchange": "NSE", "instruments": [
                {"instrument_token": 7, "tradingsymbol": "AAA", "segment": "NSE"}]})
        self.params.append(dict(request.url.params))
        return httpx.Response(200, json={"provider": "KITE", "candles": self.rows})

    def factory(self):
        return lambda: httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


def _minutes(day: date, n: int = 3, close: float = 100.0) -> list:
    t = datetime.combine(day, datetime.min.time()).replace(hour=9, minute=15)
    return [[(t + timedelta(minutes=k)).strftime("%Y-%m-%dT%H:%M:%S+0530"), close, close, close, close, 10]
            for k in range(n)]


def test_the_minute_archive_asks_its_overlap_in_whole_days_as_the_shared_reread(tmp_path, monkeypatch):
    """Old code: the overlap ran from midnight to 16:00 (a bar open): an exact window, a Kite call on every run, and
    the re-adjust check was a Kite read of its own."""
    from backtest.tools import fetch_minute_history as fmh
    monkeypatch.setattr(fmh, "option_underlyings", lambda: {"AAA"})
    monkeypatch.setattr(fmh, "SECTOR_INDICES", ())
    folder = tmp_path / "minute"
    folder.mkdir()
    (folder / "AAA.json").write_text(json.dumps({"symbol": "AAA", "kind": "STOCK", "from": "2026-11-05",
                                                 "to": "2026-11-05", "candles": _minutes(date(2026, 11, 5))}))
    market = MinuteMarket(_minutes(SESSION))
    out = asyncio.run(fmh.main(SESSION, SESSION, 500, client_factory=market.factory(), out=tmp_path))
    assert out["written"] == 1 and len(market.params) == 1
    asked = market.params[0]
    assert (asked["from"], asked["to"]) == ("2026-10-29 00:00:00", "2026-11-06 23:59:59")   # old: ... 16:00:00
    assert asked.get("recheck") == "true"                                                   # old: no recheck
    stored = json.loads((folder / "AAA.json").read_text())
    assert len(stored["candles"]) == 6                                                      # appended, nothing lost


def test_the_backfill_ledger_settles_an_empty_session_only_by_a_second_answer_after_the_settle(tmp_path):
    """Old code: one empty answer of the same evening made the row settled for good (never asked again); and the read's
    window ended at 16:00 (an exact window at market-data)."""
    from backtest.tools import fetch_minute_history as fmh
    try:
        from .test_t3187_minute_backfill import FakeMarketData
    except ImportError:                                                     # pragma: no cover
        from test_t3187_minute_backfill import FakeMarketData
    job = fmh.BackfillJob(fmh.NON_FNO, "AAVAS", (SESSION.isoformat(),))
    ledger = {"rows": {}}
    fake = FakeMarketData(nse={"AAVAS": 1}, candles={})                     # suspended: Kite has no minute

    def ask(now):
        row = asyncio.run(fmh.backfill_one(fake, None, job, tmp_path, 1, SESSION, now))
        fmh.ledger_row(ledger, job, now.isoformat(timespec="seconds"), row)
        return ledger["rows"][job.key]
    first = ask(SAME_EVENING)
    assert first["sessions"][SESSION.isoformat()]["why"] == fmh.KITE_EMPTY
    assert _whole_day(fake.reads[0][1])                                      # old: to 16:00:00
    assert fmh.row_settled(first, job, THAT_NIGHT)                          # not asked again before the settle
    assert not fmh.row_settled(first, job, NEXT_WEEK)                       # old code: settled for good
    second = ask(NEXT_WEEK)
    assert fmh.row_settled(second, job, NEXT_WEEK + timedelta(days=1)) and len(fake.reads) == 2


# ------------------------------------------------------------------------------------------- the VIX job
class VixMarket:
    """market-data for vix_history: INDIA VIX; ``bars[interval][day]`` are the candles Kite has now, served by window."""
    def __init__(self):
        self.bars: dict[str, dict[str, list]] = {"day": {}, "5minute": {}}
        self.reads: list[tuple[str, str, str]] = []

    def handler(self, request):
        if request.url.path == "/api/market/instruments/NSE":
            return httpx.Response(200, json={"provider": "KITE", "exchange": "NSE", "instruments": [
                {"instrument_token": 264969, "tradingsymbol": "INDIA VIX", "segment": "INDICES"}]})
        interval = request.url.path.rsplit("/", 1)[1]
        lo, hi = request.url.params["from"][:10], request.url.params["to"][:10]
        self.reads.append((interval, request.url.params["from"], request.url.params["to"]))
        rows = [r for day, rows in sorted(self.bars[interval].items()) if lo <= day <= hi for r in rows]
        return httpx.Response(200, json={"provider": "KITE", "candles": rows})

    def factory(self):
        return lambda: httpx.AsyncClient(transport=httpx.MockTransport(self.handler))

    def set(self, day: str, close: float) -> None:
        self.bars["day"][day] = [[f"{day}T00:00:00+0530", close, close + 1, close - 1, close, 0]]
        self.bars["5minute"][day] = [[f"{day}T09:15:00+0530", close, close, close, close, 0]]


def test_vix_replaces_the_provisional_evening_close_once_and_then_asks_nothing(tmp_path):
    """Old code: both windows ended at 16:00 (a Kite call on every run) and the evening's day close (15.73, final
    15.76: 22 Oct) was kept for good."""
    from backtest.tools import vix_history as vh
    market = VixMarket()
    market.set("2026-11-06", 15.73)                                          # the evening's pre-auction close

    def run(first, last, now):
        return asyncio.run(vh.main(first, last, client_factory=market.factory(), out=tmp_path, now=now))
    run(SESSION, SESSION, SAME_EVENING)
    assert {(i, f, t) for i, f, t in market.reads} == {("day", "2026-11-06 00:00:00", "2026-11-06 23:59:59"),
                                                       ("5minute", "2026-11-06 00:00:00", "2026-11-06 23:59:59")}
    market.reads.clear()
    run(SESSION, SESSION, THAT_NIGHT)                                        # a catch-up run in the night
    assert [r[0] for r in market.reads] == ["day"]                          # the final 5-minute bars: not asked again
    market.reads.clear()
    market.set("2026-11-06", 15.76)                                          # Kite's final close (next morning)
    market.set("2026-11-09", 16.10)
    run(date(2026, 11, 9), date(2026, 11, 9), NEXT_EVENING)                 # the next session's nightly run
    assert ("day", "2026-11-06 00:00:00", "2026-11-09 23:59:59") in market.reads   # the provisional day, once more
    closes = {r["ts"].date().isoformat(): r["close"] for r in vh.load_vix("2026-11-06", "2026-11-09", out=tmp_path)}
    assert closes == {"2026-11-06": 15.76, "2026-11-09": 16.10}             # old code: 15.73 kept for good
    market.reads.clear()
    run(SESSION, SESSION, NEXT_WEEK)                                         # a re-run of a final session
    assert market.reads == []                                                # old code: two Kite reads


def test_vix_first_run_with_a_stored_history_rewrites_no_final_session(tmp_path):
    """Review S3. First fix: with no answer record yet every stored session was due, and the run rewrote every stored
    bar. Now the record is seeded from the stored files: only the newest stored day candle (the one evening read that
    may be provisional) and the sessions still missing are asked."""
    from backtest.tools import vix_history as vh
    stored = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05"]
    for interval in ("day", "5minute"):
        stamp = "00:00" if interval == "day" else "09:15"
        vh.append_bars(interval, [[f"{d}T{stamp}:00+0530", 15.0, 15.0, 15.0, 15.0, 0] for d in stored], tmp_path)
    market = VixMarket()
    for d in stored + ["2026-11-06"]:
        market.set(d, 20.0)                                                  # Kite answers other values for all
    asyncio.run(vh.main(SESSION, SESSION, client_factory=market.factory(), out=tmp_path, now=NEXT_WEEK))
    assert sorted(market.reads) == [("5minute", "2026-11-06 00:00:00", "2026-11-06 23:59:59"),
                                    ("day", "2026-11-05 00:00:00", "2026-11-06 23:59:59")]
    day = {r["ts"].date().isoformat(): r["close"] for r in vh.load_vix("2026-11-02", "2026-11-06", out=tmp_path)}
    assert day == {"2026-11-02": 15.0, "2026-11-03": 15.0, "2026-11-04": 15.0, "2026-11-05": 20.0, "2026-11-06": 20.0}
    five = {r["ts"].date().isoformat(): r["close"]
            for r in vh.load_vix("2026-11-02", "2026-11-06", interval="5minute", out=tmp_path)}
    assert all(five[d] == 15.0 for d in stored) and five["2026-11-06"] == 20.0   # no final 5-minute bar rewritten


# ------------------------------------------------------------------------------------------- the day close re-read
def test_the_day_close_reread_asks_whole_days(tmp_path, monkeypatch):
    """Old code: 09:15 to 15:40 (a day window not at midnight / 23:59:59): an exact window at market-data, so once the
    settled read of the session was spent, every later read of those days asked Kite again."""
    try:
        from .test_t3186_day_close_reread import LOGIN, _client, _run, _seed, row
    except ImportError:                                                     # pragma: no cover
        from test_t3186_day_close_reread import LOGIN, _client, _run, _seed, row
    _seed(tmp_path)
    seen: list = []
    _run(tmp_path, _client([row("2026-11-06", 3287.2)], seen=seen), now=LOGIN, monkeypatch=monkeypatch)
    assert seen and all(_whole_day(p) and p["close_reread"] == "true" for p in seen)
    assert seen[0]["from"] == "2026-10-30 00:00:00" and seen[0]["to"] == "2026-11-06 23:59:59"


# ------------------------------------------------------------------------------------------- the backtest night fetch
def test_the_night_fetch_intraday_windows_end_inside_a_bar():
    """Old code: an intraday window of past sessions ended at fetch_end (15:40), a bar open: an exact window."""
    from backtest.core import data as bt_data
    end = NEXT_WEEK
    lo, hi = bt_data._window_bounds(date(2026, 11, 2), SESSION, end)
    assert lo == shared.session.fetch_start(date(2026, 11, 2)) and hi == datetime(2026, 11, 6, 23, 59, 59, tzinfo=IST)
    assert all(last_bar_open(i, hi) != hi for i in ("minute", "5minute", "15minute"))
    assert bt_data._window_bounds(date(2026, 11, 13), date(2026, 11, 13), end)[1] == end    # today's runs to ``end``


# ------------------------------------------------------------------------------------------- the manual history tool
def test_the_manual_history_tool_asks_whole_days(monkeypatch, tmp_path):
    """Old code: windows from ``end`` minus N days ran from and to 16:00 (or an arbitrary instant): exact windows."""
    from backtest.tools import fetch_history
    asked: list = []

    async def historical(client, token, interval, start, end, oi=False):
        asked.append((start, end))
        return []
    async def no_sleep(_seconds):
        return None
    monkeypatch.setattr(fetch_history, "historical", historical)
    monkeypatch.setattr(fetch_history.asyncio, "sleep", no_sleep)
    end = gaps.window(SESSION, SESSION)[1]
    asyncio.run(fetch_history.fetch_interval(None, 1, "5minute", 20, end))
    assert asked and all(lo.time() == datetime.min.time() and (hi.hour, hi.minute, hi.second) == (23, 59, 59)
                         for lo, hi in asked)
    assert asked[0][0].date() == SESSION - timedelta(days=19) and asked[-1][1] == end


def test_the_option_archive_window_is_whole_days():
    """Old code: midnight to 16:00 of the last session (a bar open)."""
    from backtest.tools import fetch_session_options as fso
    assert fso.request_window([date(2026, 11, 5), SESSION]) == gaps.window(date(2026, 11, 5), SESSION)
