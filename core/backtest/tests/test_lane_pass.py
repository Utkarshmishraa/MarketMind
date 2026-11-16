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


CFG = {"min_minutes_left": 15, "quote_max_age_s": 15, "max_half_spread_pct": 1.0, "min_oi_lots": 250,
       "min_volume_lots": 100, "order_lots": 1}


def bar_quotes(half_spread_pct, oi_units, volume=40000):
    """A TapeQuotes whose tape lacks the contract, with closed 1-minute bars of it and fixed estimates."""
    from collections import namedtuple
    Candle = namedtuple("Candle", "open_time close_time close volume")

    class Bars:
        class recorded:
            session = AT.date()
            after_session = {"NEVER26NOV1CE"}

        def minute_closed(self, name, now):
            bars = [Candle(AT.replace(second=0) - timedelta(minutes=k + 1), AT.replace(second=0) - timedelta(minutes=k),
                           50 + k, volume) for k in (2, 1, 0, -1)]   # the last one closes after the clock
            return [b for b in bars if b.close_time <= now]
    seen = {}

    def oi(payload, session):
        seen["oi"] = (payload["tradingsymbol"], session)
        return oi_units
    estimates = lane_pass.BarEstimates(friction=lambda name, price, at: None if half_spread_pct is None else
                                       {"pct": half_spread_pct}, open_interest=oi)
    quotes = lane_pass.TapeQuotes(FakeTape(), Bars(), estimates)
    quotes.max_age_s = 15
    return quotes, seen


def judge_bar(half_spread_pct, oi_units, volume=40000):
    from ideas.ideas.option_lane import check
    quotes, seen = bar_quotes(half_spread_pct, oi_units, volume)
    with clk.use(ManualClock(AT)):
        got = asyncio.run(quotes([{"tradingsymbol": "NEVER26NOV1CE", "underlying": "NEVER", "expiry": "2026-11-25",
                                   "strike": 1, "option_type": "CE", "lot_size": 50}]))
    quote, why = got["NEVER26NOV1CE"]
    assert why is None and quotes.label("NEVER26NOV1CE", AT) == lane_pass.BARS
    return quote, seen, check.judge((quote, None), {"lot_size": 50}, AT, AT + timedelta(hours=2), CFG)


def test_a_contract_off_the_tape_is_priced_from_a_bar_closed_by_then_with_every_check_run_on_estimates():
    from ideas.ideas.option_lane import check
    quote, seen, verdict = judge_bar(0.5, 50 * 300)
    # no look-ahead: the 09:24 bar (closed 09:25:00) prices the 09:25:05 read; the OI is the previous session's
    assert quote["leg"]["lastPrice"] == 50.0 and seen["oi"] == ("NEVER26NOV1CE", AT.date())
    assert quote["leg"]["askPrice"] == 50.25 and quote["leg"]["bidprice"] == 49.75   # close +- measured half-spread
    assert quote["source"] == "BARS_FETCHED_AFTER_SESSION" and isinstance(quote[check.REPLAY_BARS], dict)
    assert verdict.passed and verdict.facts["judged_on"] == check.BARS_ESTIMATED
    assert verdict.facts["half_spread_pct"] == 0.5 and verdict.facts["oi_lots"] == 300
    assert check.BARS_ESTIMATED in verdict.words and "spread" in verdict.facts["estimated"]


def test_a_bar_priced_contract_whose_class_spread_is_over_the_live_limit_is_refused_on_spread():
    """Review C F-1: a FINNIFTY-like class (measured mean half-spread 3.5 %) never passes a 1 % limit unjudged."""
    from ideas.ideas.option_lane import check
    _quote, _seen, verdict = judge_bar(3.5, 50 * 300)
    assert not verdict.passed and verdict.failed == check.SPREAD and verdict.final
    assert verdict.facts["judged_on"] == check.BARS_ESTIMATED


def test_a_bar_priced_contract_is_refused_on_open_interest_and_fails_closed_without_estimates():
    from ideas.ideas.option_lane import check
    assert judge_bar(0.5, 50 * 100)[2].failed == check.OI                  # 100 lots under the 250 minimum
    # no previous-session OI: not a pass. Since review A P0-2 a quote without open interest is a failed read (price), never an OI verdict
    no_oi = judge_bar(0.5, None)[2]
    assert not no_oi.passed and no_oi.failed == check.PRICE
    assert judge_bar(None, 50 * 300)[2].failed == check.PRICE              # no measured spread: no bid and ask
    assert judge_bar(0.5, 50 * 300, volume=20)[2].failed == check.VOLUME   # the day's bars traded under 100 lots


def test_the_old_true_flag_no_longer_skips_the_spread_and_oi_checks():
    """Review C F-1 / F-11: the replay flag that turned spread and OI off is gone; ``True`` is judged as a live quote."""
    from ideas.ideas.option_lane import check
    quote = {"tradingsymbol": "X", "source": "RECORDED_BARS", "timestamp": AT.isoformat(),
             "leg": {"lastPrice": 50.0}, check.REPLAY_BARS: True}
    verdict = check.judge((quote, None), {"lot_size": 50}, AT, AT + timedelta(hours=2), CFG)
    assert not verdict.passed and verdict.failed == check.PRICE and "judged_on" not in verdict.facts


def test_the_store_open_interest_is_the_latest_session_before_the_replayed_one(tmp_path):
    from backtest.tools.fo_bhavcopy import COLUMNS, Store
    store = Store(tmp_path / "fo_eod" / "fo_eod.sqlite3")
    base = dict.fromkeys(COLUMNS) | {"symbol": "NIFTY", "instrument": "OPTIDX", "expiry": "2026-11-25", "strike": 22600.0,
                                     "option_type": "CE", "close": 10.0, "source_format": "UDIFF"}
    with store.connect() as conn:
        for day, oi in (("2026-11-04", 1000), ("2026-11-05", 2000), ("2026-11-06", 9999)):   # 6 Nov = the replayed day
            conn.execute(f"INSERT INTO fo_eod ({', '.join(COLUMNS)}) VALUES ({', '.join('?' for _ in COLUMNS)})",
                         tuple((base | {"trade_date": day, "open_interest": oi})[c] for c in COLUMNS))
    est = lane_pass.BarEstimates(lane_pass.previous_oi(tmp_path, AT.date()))
    payload = {"underlying": "NIFTY", "expiry": "2026-11-25", "strike": 22600, "option_type": "CE"}
    assert est.open_interest(payload, AT.date()) == 2000.0
    assert est.open_interest({**payload, "strike": 22700}, AT.date()) is None
    assert lane_pass.previous_oi(tmp_path / "none", AT.date()) == {}
