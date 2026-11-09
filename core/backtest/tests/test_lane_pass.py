"""The options alert lane in a Test-a-day replay: the tape quote read at the replay instant (NO_TAPE labelled, never a
made-up price), every decision written to lane.jsonl, a failed close recorded while the next close carries on, and
``run_day.drive`` running the lane at every 1-minute close (alone with ``--lanes option_lane``). A stub lane and service,
a fixed clock. Before this change backtest.sandbox.lane_pass did not exist and run_day never ran the lane."""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from backtest.sandbox import lane_pass, run_day
from ideas import clock as clk
from ideas.clock import IST, ManualClock
from ideas.ideas.option_lane import runner
from ideas.ideas.option_lane.types import LaneResult

AT = datetime(2026, 11, 6, 9, 25, 5, tzinfo=IST)


class FakeTape:
    symbols = ["TITAN26NOV3300CE", "LATE26NOV100CE"]

    def quote_at(self, name, at, relabel=True):
        assert relabel is False   # the recorded source is kept: the price test judges the feed live had
        if name == "TITAN26NOV3300CE":
            return {"tradingsymbol": name, "source": "KITE_LIVE", "timestamp": (at - timedelta(seconds=3)).isoformat(),
                    "leg": {"bidprice": 10, "askPrice": 10.1}}
        return {"tradingsymbol": name, "source": "KITE_LIVE", "timestamp": (at + timedelta(seconds=30)).isoformat()}


def read(names):
    quotes = lane_pass.TapeQuotes(FakeTape())
    with clk.use(ManualClock(AT)):
        got = asyncio.run(quotes([{"tradingsymbol": n} for n in names]))
    return quotes, got


def test_tape_quotes_answer_at_the_replay_instant_and_label_no_tape():
    quotes, got = read(["TITAN26NOV3300CE", "NEVER26NOV1CE", "LATE26NOV100CE"])
    assert got["TITAN26NOV3300CE"][0]["leg"]["askPrice"] == 10.1 and got["TITAN26NOV3300CE"][1] is None
    assert got["NEVER26NOV1CE"] == (None, lane_pass.NO_TAPE_WORDS)
    assert got["LATE26NOV100CE"][0] is None   # stamped after the clock: never served
    assert quotes.missing == {("NEVER26NOV1CE", AT.timestamp()), ("LATE26NOV100CE", AT.timestamp())}


def result(contract: str, state: str = "RETRY") -> LaneResult:
    return LaneResult(symbol="TITAN", side="CE", family="INTRADAY_BREAKOUT", source="watchlist", level=3300.0,
                      bar_close_at=AT - timedelta(seconds=5), contract=contract, quote={},
                      check={"passed": False, "failed_check": "price", "words": "Price could not be read"},
                      state=state, fired_at=AT, delay_s=5.0, work_s=0.1)


@dataclass
class FakeLive:
    calls: list = field(default_factory=list)

    async def deps(self):
        from ideas.ideas.option_lane.types import LaneDeps
        self.calls.append(1)
        return LaneDeps(params={"option_lane": {"quote_max_age_s": 15}}, tokens={}, contracts={}, index_tokens={}, bars=None, quote_reader=None,
                        watchlist=lambda d: None, prev_levels=lambda d, r: {}, signals=None, clock=None,
                        monotonic=None, recorder=None)


class FakeService:
    def __init__(self):
        self.option_lane = FakeLive()
        self.state: dict = {}
        self.catalogue_reads = 0

    async def catalogue(self):
        self.catalogue_reads += 1
        return {}, {}

    async def fast_pass(self):
        raise AssertionError("a lane-only run never runs the old lanes")

    slow_pass = fast_pass


def test_lane_pass_writes_every_decision_with_its_tape_label_and_survives_a_failed_close(tmp_path, monkeypatch):
    seen = []

    async def fake_run(at, deps):
        seen.append(deps)
        if len(seen) == 2:
            raise ValueError("boom")
        names = await deps.quote_reader([{"tradingsymbol": "NEVER26NOV1CE"}, {"tradingsymbol": "TITAN26NOV3300CE"}])
        assert names["NEVER26NOV1CE"][0] is None
        return [result("NEVER26NOV1CE"), result("TITAN26NOV3300CE", "ALERTED")]
    monkeypatch.setattr(runner, "run_bar_close", fake_run)
    lane = lane_pass.LanePass(FakeService(), FakeTape(), tmp_path)
    with clk.use(ManualClock(AT)):
        asyncio.run(lane.run(AT))
        asyncio.run(lane.run(AT + timedelta(minutes=1)))
    info = lane.close()
    assert seen[0].quote_reader is lane.quotes and seen[0].clock is clk.now   # the replay's quote read and clock
    rows = lane_pass.read_lane(tmp_path)
    assert [(r["contract"], r["tape"], r["state"]) for r in rows] == [
        ("NEVER26NOV1CE", "NO_TAPE", "RETRY"), ("TITAN26NOV3300CE", "TAPE", "ALERTED")]
    assert info["decisions"] == 2 and info["failed_closes"] == 1 and "boom" in info["errors"][0]["error"]


def test_a_build_without_the_lane_says_so_on_every_close(tmp_path):
    service = FakeService()
    service.option_lane = None
    lane = lane_pass.LanePass(service, None, tmp_path)
    with clk.use(ManualClock(AT)):
        asyncio.run(lane.run(AT))
    assert "no options alert lane" in lane.close()["errors"][0]["error"]


def test_drive_runs_the_lane_alone_at_every_one_minute_close(tmp_path):
    class Lane:
        def __init__(self):
            self.at, self.warmed = [], 0

        async def warm(self):
            self.warmed += 1

        async def run(self, at):
            self.at.append(at)
            return [1]
    start = datetime(2026, 11, 6, 9, 15, tzinfo=IST)
    grid = run_day.pass_grid(start, start + timedelta(minutes=10), 5.0, 5)
    clock = run_day.SimClock(start, start.date())
    lane = Lane()
    with clk.use(clock):
        passes = run_day.drive(FakeService(), clock, grid, 0, lambda r: None, None, lane, run_day.LANE_ONLY)
    fast = [at for at, name in grid if name == "fast"]
    assert lane.at == fast and lane.warmed == 1 and all(p["lane"] == "fast" for p in passes)
    assert all(p["option_lane_decisions"] == 1 for p in passes) and json.dumps(passes)


def test_drive_puts_the_real_worker_threads_back_after_the_day():
    """Old code: drive() swapped asyncio.to_thread for an inline call for the rest of the process, so a later test in the
    same run (ideas test_t1568: the catalogue is built off the loop) saw it built on the loop thread."""
    real = asyncio.to_thread
    seen = []

    class Lane:
        async def warm(self):
            pass

        async def run(self, at):
            seen.append(asyncio.to_thread is real)
            return []
    start = datetime(2026, 11, 6, 9, 15, tzinfo=IST)
    grid = run_day.pass_grid(start, start + timedelta(minutes=2), 5.0, 5)
    clock = run_day.SimClock(start, start.date())
    with clk.use(clock):
        run_day.drive(FakeService(), clock, grid, 0, lambda r: None, None, Lane(), run_day.LANE_ONLY)
    assert seen and not any(seen)            # inline while the day runs
    assert asyncio.to_thread is real          # and the real one afterwards


def test_a_contract_off_the_tape_is_priced_from_a_bar_closed_by_then_never_a_later_one():
    from collections import namedtuple
    from ideas.ideas.option_lane import check
    Candle = namedtuple("Candle", "open_time close_time close")

    class Bars:
        class recorded:
            session = AT.date()
            after_session = {"NEVER26NOV1CE"}

        def minute_closed(self, name, now):
            bars = [Candle(AT.replace(second=0) - timedelta(minutes=k + 1), AT.replace(second=0) - timedelta(minutes=k), 50 + k)
                    for k in (2, 1, 0, -1)]   # the last one closes after the clock
            return [b for b in bars if b.close_time <= now]
    quotes = lane_pass.TapeQuotes(FakeTape(), Bars())
    quotes.max_age_s = 15
    with clk.use(ManualClock(AT)):
        got = asyncio.run(quotes([{"tradingsymbol": "NEVER26NOV1CE"}]))
    quote, why = got["NEVER26NOV1CE"]
    assert why is None and quote[check.REPLAY_BARS] is True and quote["leg"] == {"lastPrice": 50.0}
    assert quote["source"] == "BARS_FETCHED_AFTER_SESSION" and quotes.label("NEVER26NOV1CE", AT) == lane_pass.BARS
    verdict = check.judge((quote, None), {"lot_size": 50}, AT, AT + timedelta(hours=2),
                          {"min_minutes_left": 15, "quote_max_age_s": 15, "max_half_spread_pct": 1.5, "min_oi_lots": 100})
    assert verdict.passed and verdict.facts["judged_on"] == "bars" and verdict.facts["spread"] == "not recorded"
    # a live quote never carries the flag: the same price without it is not a live feed and is retried
    live = {k: v for k, v in quote.items() if k != check.REPLAY_BARS}
    assert not check.judge((live, None), {"lot_size": 50}, AT, AT + timedelta(hours=2),
                           {"min_minutes_left": 15, "quote_max_age_s": 15, "max_half_spread_pct": 1.5,
                            "min_oi_lots": 100}).passed
