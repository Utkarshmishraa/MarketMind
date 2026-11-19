"""Owner 12 Nov 2026: the scanner's Next up shortlist (ideas/ideas/next_up.py), rebuilt light after the old per-minute
stage-1 scanner was deleted with the old option-alert path. Fixed data and a fixed clock; every price is SIMULATED.

Checks: the ranking (level nearness, momentum, volume, ADX/DI side, regime fit, sector strength; a crossed or far level
is not listed), the per-close work budget counted in work units (only new minutes read and resampled, a reading only
where a candle closed: nothing repeated across closes), the computations off the event loop, the Desk's one line, and
the lane feed (``option_lane.scanner_feed``: off = the baseline unchanged, on = a shortlisted crossing alerts like a
watch-list row). Fails on the code before: no ideas.ideas.next_up, no scanner_line, no scanner_feed."""
from __future__ import annotations

import asyncio
import itertools
import threading
from datetime import date, datetime, timedelta

import pytest

import shared.session
from ideas import desk_view
from ideas.candles import Candle
from ideas.ideas import my_strategies, next_up
from ideas.ideas.index_targets import NIFTY
from ideas.ideas.option_lane import check, record, runner, watch
from ideas.ideas.option_lane.types import LaneDeps
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from ideas.tests.lane_baseline import baseline_only

DAY = date(2026, 11, 6)
OPENED = shared.session.session_open_at(DAY)
AT = OPENED + timedelta(minutes=60)


def _reading(close, *, change=1.0, momentum=0.0, volume=None, adx=None, plus=None, minus=None, hi=None, lo=None):
    return next_up.Reading(close, AT, change, momentum, volume, adx, plus, minus, hi, lo)


def _day(prev, sector=None):
    return next_up.Day(DAY, {s: i + 1 for i, s in enumerate(prev)}, prev, sector or {}, 24000.0)


# -- the ranking ---------------------------------------------------------------------------------------------------

def test_the_shortlist_ranks_the_names_nearest_a_level_with_momentum_volume_trend_regime_and_sector_strength():
    prev = {"NEAR": (102.0, 90.0, 99.0), "FAR": (110.0, 90.0, 99.0), "MID": (103.0, 90.0, 99.0),
            "DOWN": (110.0, 99.0, 101.0), "DONE": (101.0, 90.0, 99.0)}
    readings = {
        # 1 % under yesterday's high, rising, double volume, ADX 30 with +DI on top
        "NEAR": _reading(101.0, momentum=0.8, volume=2.0, adx=30.0, plus=30.0, minus=10.0),
        "FAR": _reading(101.0, momentum=0.8, volume=2.0, adx=30.0, plus=30.0, minus=10.0),   # 8.9 % away: not near
        "MID": _reading(101.0),                                                             # 2 % away, nothing else
        "DOWN": _reading(99.5, change=-1.5, momentum=-0.9, adx=25.0, plus=10.0, minus=30.0),  # 0.5 % above the low
        "DONE": _reading(100.5, hi=101.5),   # an earlier candle already closed above 101: that level is done
    }
    picks = next_up.rank(_day(prev), readings, {}, "uptrend", 0.0)
    assert [p.symbol for p in picks] == ["NEAR", "DOWN", "MID"]
    near, down, mid = picks
    assert (near.side, near.level, near.level_kind, near.distance_pct) == ("CE", 102.0, "previous day", 0.99)
    assert near.parts["trend"] == 0.75 and near.parts["volume"] == 0.5 and near.parts["regime"] == 1.0
    assert (down.side, down.distance_pct) == ("PE", 0.5)
    assert down.parts["regime"] == 0.25          # a PE in an uptrend fits less
    assert mid.parts["momentum"] == 0.0 and mid.parts["trend"] == 0.0
    assert near.reasons[0] == "1.0% from the previous day high" and "ADX 30 with the side" in near.reasons


def test_the_evening_list_level_wins_and_a_closed_beyond_level_is_at_level():
    prev = {"ABC": (105.0, 90.0, 99.0)}
    at_level = next_up.rank(_day(prev), {"ABC": _reading(100.2)}, {("ABC", "CE"): 100.0}, "sideways", None)
    assert (at_level[0].level, at_level[0].level_kind, at_level[0].distance_pct) == (100.0, "list", 0.0)
    assert at_level[0].reasons[0] == "closed beyond the list high"


def test_strength_is_measured_against_the_sector_with_enough_peers_else_against_nifty():
    prev = {s: (101.0, 90.0, 100.0) for s in ("A", "B", "C", "D")}
    sector = {s: "Banks" for s in prev}
    readings = {"A": _reading(100.5, change=2.5), "B": _reading(100.5, change=0.5), "C": _reading(100.5, change=0.5),
                "D": _reading(100.5, change=0.5)}
    picks = {p.symbol: p for p in next_up.rank(_day(prev, sector), readings, {}, "unknown", 0.0)}
    assert picks["A"].parts["sector"] == 1.0 and picks["B"].parts["sector"] == 0.0   # median 0.5: A is 2 % stronger
    assert picks["A"].parts["regime"] == 0.0                                           # unknown regime: the lane alerts nothing
    assert "2.0% stronger than its sector" in picks["A"].reasons
    alone = next_up.rank(_day({"A": prev["A"]}, sector), {"A": readings["A"]}, {}, "unknown", 1.5)
    assert alone[0].parts["sector"] == 0.5 and "1.0% stronger than NIFTY" in alone[0].reasons


# -- the scanner: incremental, budgeted, off the loop --------------------------------------------------------------

NAMES = ("AAA", "BBB", "CCC")
TOKENS = {"AAA": 11, "BBB": 12, "CCC": 13}


def _minute(i: int, base: float, step: float) -> Candle:
    t = OPENED + timedelta(minutes=i)
    price = base + step * i
    return Candle(t, t + timedelta(minutes=1), price, price + 0.2, price - 0.2, price, 1000.0, True, "1m")


class _Store:
    def daily_bars_since(self, symbols, since):
        prev = shared.session.previous_session(DAY)
        ts = datetime.combine(prev, datetime.min.time(), shared.session.IST)
        rows = {"AAA": (101.0, 95.0, 99.0), "BBB": (110.0, 98.5, 100.0), "CCC": (130.0, 70.0, 100.0),
                "NIFTY_50": (24100.0, 23900.0, 24000.0)}
        return {s: [Bar(ts, r[2], r[0], r[1], r[2], 1)] for s, r in rows.items() if s in symbols}


class _Cache:
    def bars(self, token, interval, start):
        return []


class _Lane:
    def watchlist(self, day):
        return None


class _Service:
    def __init__(self):
        self.store, self.cache, self.option_lane = _Store(), _Cache(), _Lane()
        self.sessions = None

    async def catalogue(self):
        chain = [Contract(f"{s}26NOVCE", 900 + i, s, date(2026, 11, 24), 100.0, "CE", 500, 0.05, "NFO")
                 for i, s in enumerate(NAMES)]
        return {**TOKENS, "NOOPT": 99}, {s: [c for c in chain if c.underlying == s] for s in NAMES}

    async def members(self):
        return {s: {"industry": "Metals"} for s in NAMES}

    def params(self):
        return load_params()


class _Collector:
    """The collector's /bars answer up to ``now`` (minutes from ``since``), counting reads and minutes served."""

    def __init__(self):
        self.now = OPENED
        self.reads: list = []
        self.served = 0
        self.ranges = {11: (100.0, 0.02), 12: (100.0, -0.02), 13: (100.0, 0.0), NIFTY.token: (24000.0, 1.0)}

    async def __call__(self, token, since):
        self.reads.append((token, since))
        base, step = self.ranges[token]
        count = int((self.now - OPENED).total_seconds() // 60)
        minutes = [_minute(i, base, step) for i in range(count) if OPENED + timedelta(minutes=i) >= since]
        self.served += len(minutes)
        return minutes, OPENED, self.now


def _scan(scanner, collector, minutes):
    collector.now = OPENED + timedelta(minutes=minutes)

    async def go():
        task = scanner.start(collector.now + timedelta(seconds=3))
        assert task is not None
        await asyncio.wait_for(task, 5)
    asyncio.run(go())
    assert scanner.error is None


def test_each_close_reads_and_resamples_only_the_new_minutes_and_rereads_only_names_with_a_new_candle():
    collector = _Collector()
    scanner = next_up.NextUpScanner(_Service(), read=collector)
    _scan(scanner, collector, 30)
    names = len(NAMES) + 1    # the F&O stocks with a previous session and NIFTY ("NOOPT" has no option: not scanned)
    assert scanner.work == {"reads": names, "minutes": 30 * names, "candles": 6 * names, "readings": names,
                            "ranked": len(NAMES)}
    assert scanner.view()["scanned"] == len(NAMES) and scanner.view()["universe"] == len(NAMES)
    assert scanner.due(collector.now + timedelta(seconds=40)) is None   # that close is scanned: nothing repeated

    _scan(scanner, collector, 35)
    # the budget of one close: one read per name, only the 5 new minutes each, one candle, one reading
    assert scanner.work == {"reads": names, "minutes": 5 * names, "candles": names, "readings": names,
                            "ranked": len(NAMES)}
    assert all(since == OPENED + timedelta(minutes=30) for _token, since in collector.reads[-names:])
    assert collector.served == 35 * names
    assert len(scanner.tapes[11].candles) == 7 and not scanner.tapes[11].pending

    collector.now = OPENED + timedelta(minutes=40)

    async def quiet(token, since):   # CCC gets nothing new: no candle, no reading
        if token == 13:
            return [], OPENED, collector.now
        return await collector(token, since)
    scanner._read = quiet
    _scan(scanner, collector, 40)
    assert scanner.work["readings"] == names - 1 and scanner.work["candles"] == names - 1


def test_the_scan_computes_off_the_event_loop_and_ranks_the_fixed_session():
    collector = _Collector()
    scanner = next_up.NextUpScanner(_Service(), read=collector)
    _scan(scanner, collector, 30)
    assert scanner.compute_threads and threading.get_ident() not in scanner.compute_threads
    view = scanner.view()
    # AAA climbs to 100.58 under yesterday's high 101 (0.4 % away), BBB falls to 99.42 near its low 98.5; CCC is flat
    # between 130 and 70 (both levels far): not listed
    assert [(p["symbol"], p["side"]) for p in view["shortlist"]] == [("AAA", "CE"), ("BBB", "PE")]
    assert view["shortlist"][0]["distance_pct"] == 0.42 and view["at"] == (OPENED + timedelta(minutes=30)).isoformat()
    rows = scanner.lane_rows(DAY)
    assert rows[0] == watch.Row("AAA", 11, "CE", "STAGED_BREAKOUT", 101.0, "Not graded", watch.SCANNER)
    assert scanner.lane_rows(DAY + timedelta(days=1)) == []


def test_the_read_serves_each_name_with_its_close_previous_close_change_and_sector():
    """Owner 12 Nov 2026: GET /api/ideas/next-up for the Charts rows; NONE before the first scan (off-market)."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    collector = _Collector()
    scanner = next_up.NextUpScanner(_Service(), read=collector)
    client = TestClient(_app := FastAPI())
    _app.include_router(next_up.build_router(scanner.view))
    assert client.get("/api/ideas/next-up").json() == {"state": "NONE", "label": "RESEARCH", "shortlist": [],
                                                        "note": "Scans the 5-minute closes of a trading session"}
    _scan(scanner, collector, 30)
    body = client.get("/api/ideas/next-up").json()
    assert body["state"] == "READY" and body["label"] == "RESEARCH"
    first = body["shortlist"][0]
    reading = scanner.readings[first["symbol"]]
    assert first["close"] == reading.close and first["close_at"] == reading.at.isoformat()
    assert first["previous_close"] == scanner.day.prev[first["symbol"]][2]
    assert first["change_pct"] == round(reading.change_pct, 2)
    assert first["sector"] == (scanner.day.sector.get(first["symbol"]) or None)


def test_the_scanner_does_not_run_outside_the_session():
    scanner = next_up.NextUpScanner(_Service(), read=_Collector())
    assert scanner.due(OPENED + timedelta(minutes=3)) is None          # the first candle has not closed
    assert scanner.due(OPENED - timedelta(hours=2)) is None            # before the open
    assert scanner.due(datetime(2026, 11, 7, 11, 0, tzinfo=shared.session.IST)) is None   # a Saturday
    assert scanner.view() is None


# -- the Desk line --------------------------------------------------------------------------------------------------

def test_the_desk_shows_the_shortlist_as_one_compact_line_with_the_scanned_count():
    view = {"at": "2026-11-06T10:15:00+05:30", "scanned": 212, "shortlist": [
        {"symbol": "TATASTEEL", "side": "CE", "distance_pct": 2.14}, {"symbol": "SBIN", "side": "PE", "distance_pct": 0.0},
        {"symbol": "INFY", "side": "CE", "distance_pct": 0.8}, {"symbol": "HDFC", "side": "PE", "distance_pct": 0.1}]}
    line = desk_view.scanner_line(view)
    assert line == {"text": "Next up: TATASTEEL CE 2.1% from level · SBIN PE at level · INFY CE 0.8% from level",
                    "scanned": 212, "at": "2026-11-06T10:15:00+05:30",
                    "ready": [{"symbol": "TATASTEEL", "side": "Up", "distance_pct": 2.14, "level": None, "needs": "a 5-minute close above its level"},
                              {"symbol": "SBIN", "side": "Down", "distance_pct": 0.0, "level": None, "needs": "a 5-minute close below its level"},
                              {"symbol": "INFY", "side": "Up", "distance_pct": 0.8, "level": None, "needs": "a 5-minute close above its level"}]}
    assert desk_view.scanner_line({**view, "shortlist": []})["text"] == "Next up: nothing near its level yet"
    assert desk_view.scanner_line(None) is None
    body = desk_view.build(None, None, "down", {"levels": {}, "live": None, "scanner": view})
    assert body["scanner"]["text"].startswith("Next up: TATASTEEL CE")
    assert desk_view.build(None, None, "down", {"levels": {}, "live": None, "scanner": None})["scanner"] is None
    assert not any(r.get("group") == "scanner" for r in body["rows"])   # a line only: never a row, never an alert


# -- the lane feed (option_lane.scanner_feed, experimental) ---------------------------------------------------------

EXPIRY = date(2026, 11, 24)
CHAIN = [Contract(f"RELIANCE26NOV{k}CE", 1000 + k, "RELIANCE", EXPIRY, float(k), "CE", 500, 0.05, "NFO")
         for k in range(1460, 1560, 20)]


def _feed_params(on: bool) -> dict:
    params = baseline_only(load_params())   # the feed is a baseline-lane input; the put scenarios (owner 16 Nov) have their own tests
    return {**params, "option_lane": {**params["option_lane"], "scanner_feed": on, "qualification": {"enabled": False}}}


def _lane_run(store, on: bool):
    ticks = itertools.count()
    at = OPENED + timedelta(minutes=10, seconds=2)
    closes = [1495.0] * 5 + [1505.0] * 30

    async def bars(token, interval, since):
        return [Bar(OPENED + timedelta(minutes=i), c, c + 1, c - 1, c, 1000) for i, c in enumerate(closes[:10])]

    async def quotes(contracts):
        now = at + timedelta(seconds=3)
        return {c["tradingsymbol"]: ({"tradingsymbol": c["tradingsymbol"], "source": "KITE_WS_LIVE",
                                      "timestamp": (now - timedelta(seconds=1)).isoformat(),
                                      "leg": {"bidprice": 24.9, "askPrice": 25.2, "openInterest": 150000, "bidQty": 100000, "askQty": 100000, "totalTradedVolume": 60000}}, None)
                for c in contracts}

    async def signals(_at):
        return []
    shortlist = [watch.Row("RELIANCE", 7, "CE", "STAGED_BREAKOUT", 1500.0, "Not graded", watch.SCANNER)]
    deps = LaneDeps(params=_feed_params(on), tokens={"RELIANCE": 7}, contracts={"RELIANCE": CHAIN}, index_tokens={},
                    bars=bars, quote_reader=quotes, watchlist=lambda day: None, prev_levels=lambda day, roots: {},
                    signals=signals, clock=lambda: at + timedelta(seconds=3), monotonic=lambda: next(ticks) * 0.01,
                    recorder=record.StoreRecorder(store), mine=my_strategies.Settings(),
                    scanner=lambda day: shortlist)
    return asyncio.run(runner.run_bar_close(at, deps))


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def test_the_lane_feed_is_off_by_default_and_the_baseline_is_unchanged(store):
    assert check.settings(load_params())["scanner_feed"] is False
    assert _lane_run(store, False) == []


def test_with_the_feed_on_a_shortlisted_crossing_reaches_the_lane_like_a_watch_list_row(store):
    (result,) = _lane_run(store, True)
    assert (result.symbol, result.side, result.source, result.state) == ("RELIANCE", "CE", "scanner", "ALERTED")
    assert record.SOURCE_WORDS["scanner"] == "Scanner (experimental)"


def test_the_feed_setting_must_be_true_or_false_and_a_watched_row_is_never_doubled():
    params = load_params()
    with pytest.raises(check.LaneConfigError):
        check.settings({**params, "option_lane": {**params["option_lane"], "scanner_feed": "yes"}})
    listed = [watch.Row("RELIANCE", 7, "CE", "INTRADAY_BREAKOUT", 1500.0, "Not tested yet", watch.WATCHLIST)]
    extra = [watch.Row("RELIANCE", 7, "CE", "STAGED_BREAKOUT", 1499.0, "Not graded", watch.SCANNER),
             watch.Row("RELIANCE", 7, "PE", "STAGED_BREAKDOWN", 1450.0, "Not graded", watch.SCANNER)]
    assert [r.source for r in watch.with_scanner(listed, extra)] == [watch.WATCHLIST, watch.SCANNER]


def test_t3973_a_shortlisted_name_is_a_quiet_getting_ready_row_with_its_level_and_what_has_to_happen():
    view = {"at": "2026-11-06T10:15:00+05:30", "scanned": 9, "shortlist": [
        {"symbol": "INFY", "side": "CE", "distance_pct": 0.8, "level": 1500.5, "level_kind": "list"},
        {"symbol": "SBIN", "side": "PE", "distance_pct": 0.0, "level": 812.0, "level_kind": "previous day"},
        {"symbol": "BAD", "side": "XX", "distance_pct": 1.0, "level": 10.0}]}
    ready = desk_view.scanner_line(view)["ready"]
    assert ready == [
        {"symbol": "INFY", "side": "Up", "distance_pct": 0.8, "level": "1,500.50",
         "needs": "a 5-minute close above 1,500.50 (the evening list's level)"},
        {"symbol": "SBIN", "side": "Down", "distance_pct": 0.0, "level": "812.00",
         "needs": "a 5-minute close below 812.00 (the previous day's low)"}]
    assert desk_view.scanner_line({**view, "shortlist": []})["ready"] == []
