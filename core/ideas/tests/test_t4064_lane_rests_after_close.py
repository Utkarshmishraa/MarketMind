"""T-4064 / T-4065 (owner's ideas log, 17 Nov 2026: the ideas service restarted at 19:32 IST off-market, the collector at
its night rest): "15 My strategy setups arrived 270 min after their candle" at 19:45, "Option lane signal recheck
changed: APOLLOHOSP CE now no longer holds ... at 14:30" at 19:34, 1,410 history reads in hour 19, each failed candle
read logged twice ("symbol ?, token [REDACTED]" for SENSEX's token 265), and four "a source is unavailable" lines per
pre-market plan build.

Old code: LiveLane.start ran the lane at every minute close at any hour (the runner judged nothing outside its window,
but the My strategies scan and its warm-up ran from the lane's close and signal_hold.refresh re-derived every sent alert
of the session all night and over the weekend); HOLDS lived only in memory; candles.py logged a strict read's failure
and bar_reads logged it again; the pre-market plan said one line per source. Fixed clock, fakes, no network; the
session calendar file is the only I/O. SIMULATED."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

import shared.session
from ideas.ideas.option_lane import fire, live, signal_hold
from ideas.ideas.option_lane.live import LiveLane
from ideas.kept_on_disk import DiskKept
from shared.contracts.bar import Bar
from shared.session import IST

DAY = date(2026, 11, 17)   # a Tuesday session (F&O close 15:30)
CFG = {"level_breakout": {"exit_closes": 1, "ready_margin_pct": 0.05},
       "ema_cross": {"exit_closes": 1, "ready_margin_pct": 0.02}}


def t(hh: int, mm: int, ss: int = 0, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, ss, tzinfo=IST)


@pytest.fixture(autouse=True)
def _empty_holds():
    signal_hold.HOLDS.clear()
    yield
    signal_hold.HOLDS.clear()


class Service:
    """The parts of IdeasService the lane touches; every read is counted (none may happen while the lane rests)."""

    def __init__(self, now: datetime, store=None) -> None:
        self.now = now
        self.state: dict = {}
        self.store = store or SimpleNamespace(mode="REPLAY")
        self.sessions = SimpleNamespace(schedule=shared.session.load())
        self.reads: list = []

    def clock(self) -> datetime:
        return self.now

    async def catalogue(self):
        self.reads.append("catalogue")
        return {}, {}

    async def _prefetch(self, requests, at, urgent, deadline=None):
        self.reads.extend(requests)
        return [True] * len(requests)


def _fo_close() -> datetime:
    sched = shared.session.load()
    return sched.at(DAY, sched.close_time(DAY, "FO"))


def test_the_lane_rests_from_the_close_until_the_next_pre_open():
    sched = shared.session.load()
    close = _fo_close()   # the session owner's F&O close of the day (never a literal here)
    end = close + timedelta(minutes=2)
    assert fire.rests_from(DAY, sched) == end
    assert fire.resting(t(10, 0), sched) is None
    assert fire.resting(close + timedelta(seconds=90), sched) is None   # its last candle is final a minute after it
    assert fire.resting(end, sched) == (DAY, end)
    assert fire.resting(t(19, 32), sched) == (DAY, end)
    assert fire.resting(t(6, 30, day=date(2026, 11, 18)), sched) == (DAY, end)   # overnight: still the 17th's rest
    saturday = fire.resting(t(11, 0, day=date(2026, 11, 21)), sched)
    assert saturday is not None and saturday[0] == date(2026, 11, 20)                    # a weekend rests on Friday's
    holiday = date(2026, 12, 25)
    assert sched.day_state(holiday) == shared.session.HOLIDAY                            # the calendar's own holiday
    assert fire.resting(t(11, 0, day=holiday), sched) is not None


def test_a_restart_at_1932_judges_nothing_reads_nothing_and_says_so_once(caplog, monkeypatch):
    svc = Service(t(19, 32))
    lane = LiveLane(svc)
    judged = []

    async def never(*args, **kwargs):
        judged.append(args)
        raise AssertionError("the lane ran after the close")
    monkeypatch.setattr(live.runner, "run_bar_close", never)
    monkeypatch.setattr(signal_hold, "refresh", never)
    monkeypatch.setattr(lane.mine, "signals", never)
    with caplog.at_level(logging.INFO, logger=live.__name__):
        for minute in range(32, 60):   # a close every minute, 19:32 to 19:59 (the 19:45 15-minute close among them)
            svc.now = t(19, minute, 5)
            assert lane.start(svc.now) is None
    assert judged == [] and svc.reads == [] and lane.task is None and lane.mine.warm_task is None
    assert "option_lane_my_strategies" not in svc.state
    lines = [r.getMessage() for r in caplog.records if r.name == live.__name__]
    end = _fo_close() + timedelta(minutes=2)
    assert len(lines) == 1 and lines[0].startswith(f"Market closed (the 17 Nov session's options lane ended at {end:%H:%M})")
    assert "until the next session (Wed 18 Nov)" in lines[0]
    assert not [r for r in caplog.records if "after their candle" in r.getMessage()]   # no "arrived late" warning
    assert svc.state["option_lane_rest"]["session"] == "2026-11-17"


def test_in_session_the_lane_still_starts():
    svc = Service(t(10, 0, 5))
    lane = LiveLane(svc)
    close = _fo_close()
    assert lane.rests(t(10, 0, 5)) is False and lane.rests(close + timedelta(seconds=65)) is False
    assert lane.rests(close + timedelta(seconds=125)) is True


def _deps(rows, bars):
    async def read(token, interval, since):
        return [b for b in bars if b.ts >= since]
    return SimpleNamespace(params={"option_lane": {"signal_recheck": CFG, "pick_candle_minutes": 5}},
                           recorder=SimpleNamespace(signal_rows=lambda day: rows), index_tokens={"APOLLOHOSP": 7},
                           tokens={}, bars=read, schedule=None, mine=None)


def test_a_recheck_after_the_close_changes_and_says_nothing(caplog, monkeypatch):
    """Old code: refresh at 19:34 re-derived the alert from the day's bars and logged the 14:30 change."""
    monkeypatch.setattr("ideas.ideas.option_lane.check.settings", lambda params: {"pick_candle_minutes": 5,
                                                                                 "min_minutes_left": 15})
    rows = [{"idea_id": "IDEA-APOLLO", "source": "index", "family": "F", "symbol": "APOLLOHOSP", "side": "CE",
             "level": 8800.0, "bar_close_at": t(14, 0).isoformat()}]
    bars = [Bar(t(9, 15) + timedelta(minutes=i), 8781.5, 8782, 8781, 8781.5, 10) for i in range(375)]   # under the level
    signal_hold.HOLDS.update({
        signal_hold.RUN_KEY: {"session": "2026-11-17", "checked_at": t(15, 31, 5).isoformat(),
                              "rests_from": t(15, 32).isoformat()},
        "IDEA-APOLLO": {"session": "2026-11-17", "kind": "level_breakout", "state": "HOLDS", "reason": "", "since": None,
                        "checked_at": t(15, 31, 5).isoformat(), "judged_to": t(15, 30).isoformat()}})
    before = {k: dict(v) for k, v in signal_hold.HOLDS.items()}
    with caplog.at_level(logging.INFO, logger=signal_hold.__name__):
        assert asyncio.run(signal_hold.refresh(t(19, 34), _deps(rows, bars), signal_hold.HOLDS)) == 0
    assert signal_hold.HOLDS == before
    assert not [r for r in caplog.records if "recheck" in r.getMessage()]
    # the Desk serves the session's last re-check: never "not re-checked since 15:31" (a data row) at night
    item = {"payload": {"idea_id": "IDEA-APOLLO"}}
    facts = {"source": "index", "level": 8800.0, "fired_at": t(14, 1).isoformat()}
    assert signal_hold.desk_check(item, facts, t(19, 40)) is None
    # in session the old staleness rule still holds (the re-check stopped: a data row)
    signal_hold.HOLDS[signal_hold.RUN_KEY]["rests_from"] = t(15, 32).isoformat()
    signal_hold.HOLDS["IDEA-APOLLO"]["checked_at"] = t(14, 0).isoformat()
    assert signal_hold.desk_check(item, facts, t(14, 10))[1] == signal_hold.UNCHECKED_GROUP


# T-4074 (review of kept_on_disk's format-tag exception): the kept re-checks are read back by the tag KEPT_FORMAT, not by the
# build, so a deploy keeps the session's re-checks. A change of an entry's shape without a new tag would read back entries of
# the old shape: this pin fails then, and its message says what to do.
KEPT_SHAPES = {"signal-recheck/1": {"session", "kind", "state", "reason", "since", "checked_at", "judged_to"}}


def test_t4074_a_change_of_the_kept_entrys_shape_needs_a_new_format_tag():
    shape = set(signal_hold._entry(DAY, "level_breakout", "HOLDS", t(14, 0)))
    assert signal_hold.KEPT_FORMAT in KEPT_SHAPES, "bump KEPT_FORMAT and add its shape here"
    assert shape == KEPT_SHAPES[signal_hold.KEPT_FORMAT], (
        "the kept entry's fields changed: give signal_hold.KEPT_FORMAT a new tag (old files are then ignored) and pin the new shape")


@pytest.mark.parametrize("before_state, announced", [("UNKNOWN", False), ("NONE", False), ("HOLDS", True)])
def test_t4074_a_recheck_coming_back_from_unknown_is_not_announced_as_a_change(caplog, monkeypatch, before_state, announced):
    """T-4074: an in-session restart (or a read that could not run) left the entry UNKNOWN; the next real judgement is the
    state coming back, not the signal changing, so it logs no 'recheck changed' line. A change between two real
    judgements (HOLDS to FAILED) is still said."""
    monkeypatch.setattr("ideas.ideas.option_lane.check.settings", lambda params: {"pick_candle_minutes": 5,
                                                                                 "min_minutes_left": 15})
    rows = [{"idea_id": "IDEA-APOLLO", "source": "index", "family": "F", "symbol": "APOLLOHOSP", "side": "CE",
             "level": 8800.0, "bar_close_at": t(11, 0).isoformat()}]
    bars = [Bar(t(9, 15) + timedelta(minutes=i), 8781.5, 8782, 8781, 8781.5, 10) for i in range(325)]   # under the level
    signal_hold.HOLDS["IDEA-APOLLO"] = {"session": "2026-11-17", "kind": "level_breakout", "state": before_state, "reason": "",
                                        "since": None, "checked_at": t(14, 0).isoformat(), "judged_to": None}
    with caplog.at_level(logging.INFO, logger=signal_hold.__name__):
        assert asyncio.run(signal_hold.refresh(t(14, 40), _deps(rows, bars), signal_hold.HOLDS)) == 1
    assert signal_hold.HOLDS["IDEA-APOLLO"]["state"] == "FAILED"
    said = [r.getMessage() for r in caplog.records if "signal_recheck_changed" in r.getMessage()]
    assert bool(said) is announced, said


def test_the_rechecks_survive_a_restart(tmp_path, caplog):
    kept = DiskKept(tmp_path / "ideas-kept-views", build=signal_hold.KEPT_FORMAT)
    signal_hold.HOLDS.update({
        signal_hold.RUN_KEY: {"session": "2026-11-17", "checked_at": t(15, 31, 5).isoformat(),
                              "rests_from": t(15, 32).isoformat()},
        "IDEA-APOLLO": {"session": "2026-11-17", "kind": "level_breakout", "state": "FAILED",
                        "reason": "signal gone at 14:30", "since": t(14, 30).isoformat(),
                        "checked_at": t(15, 31, 5).isoformat(), "judged_to": t(15, 30).isoformat()}})
    saved = {k: dict(v) for k, v in signal_hold.HOLDS.items()}
    assert signal_hold.keep(signal_hold.HOLDS, kept)
    signal_hold.HOLDS.clear()   # the restart
    store = SimpleNamespace(mode="LIVE", database_path=tmp_path / "ideas.sqlite3")
    with caplog.at_level(logging.INFO, logger=signal_hold.__name__):
        lane = LiveLane(Service(t(19, 32), store=store))
    assert lane.kept is not None and signal_hold.HOLDS == saved
    assert any("re-checks of 1 sent alerts of the 2026-11-17 session were read back" in r.getMessage()
               for r in caplog.records)
    item = {"payload": {"idea_id": "IDEA-APOLLO"}}
    facts = {"source": "index", "level": 8800.0, "fired_at": t(14, 1).isoformat()}
    assert signal_hold.desk_check(item, facts, t(19, 40)) == ("signal gone at 14:30", signal_hold.FAILED_GROUP)
    assert lane.rests(t(19, 33)) is True
    assert "last re-check of 1 sent alerts (15:31)" in lane.service.state["option_lane_rest"]["words"]
    # the next session never serves the 17th's re-checks (the quote checks decide until its own first refresh)
    assert signal_hold.desk_check(item, facts, t(10, 0, day=date(2026, 11, 18))) is None
    # a store that is not the live one keeps nothing on disk
    assert signal_hold.kept_for(SimpleNamespace(mode="REPLAY", database_path=tmp_path / "r.sqlite3")) is None


def test_a_failed_history_read_is_one_line_with_the_instrument_name(caplog):
    """Old code: 'Kite candle fetch error for token 265 ...' and 'idea_history_failed symbol=? token=265 ...'."""
    from ideas.ideas.service import IdeasService

    def handler(request):
        raise httpx.ConnectTimeout("", request=request)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            manager = SimpleNamespace(client=client, zerodha_credentials=lambda: ("key", "token"))
            svc = IdeasService(SimpleNamespace(zerodha_api_base_url="https://api.kite.invalid"), manager, None, None)
            svc.token_names = {}
            return await svc._prefetch([(265, "15m", t(9, 15))], t(11, 0), urgent=True)
    with caplog.at_level(logging.WARNING):
        assert asyncio.run(run()) == [False]
    lines = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert lines == ["idea_history_failed instrument=BSE:SENSEX interval=15m error=ConnectTimeout"]
    from shared.observability.console_text import sentence
    assert sentence(lines[0]) == ("Price history of BSE:SENSEX (15m bars) could not be read: connection timed out "
                                  "[ConnectTimeout]; this pass skips it and the next pass reads it again")


def test_the_pre_market_plan_says_one_line_per_cause(caplog):
    from ideas.premarket_plan import PremarketPlanService

    async def down():
        raise httpx.ConnectTimeout("")

    async def ok():
        return {}
    plan = PremarketPlanService({"scanner": down, "kite_state": down, "indices": down, "picks": ok})
    with caplog.at_level(logging.WARNING, logger="ideas.premarket_plan"):
        plan._say_failed([("scanner", "ConnectTimeout"), ("kite_state", "ConnectTimeout"), ("outcomes", "ReadTimeout")])
    lines = [r.getMessage() for r in caplog.records]
    assert lines == ["premarket_plan_sources_unavailable sources=scanner, kite state error=ConnectTimeout",
                     "premarket_plan_sources_unavailable sources=outcomes error=ReadTimeout"]


def test_an_app_deploy_during_the_rest_does_not_wake_the_collector(tmp_path, caplog):
    """Old code: the deploy's awake marker (Set-MmAwakeAfterDeploy, by "mm deploy <sha>") ended the collector's rest
    for every reader, so ideas asked the stopped collector all night ("connection timed out; trying again in 300 s").
    Only the owner's ``mm start`` starts the collector again."""
    import json
    from shared import collector_state
    from shared.observability.console_text import sentence
    friday = datetime(2026, 10, 30, 18, 0, tzinfo=IST)
    collector_state._logged.clear()   # the process's "already said" memory, from any earlier test
    rest = {"collector_rested_session": "2026-10-30", "collector_rest_confirmed": "2026-10-30",
            "collector_launched_at": "2026-10-30T12:00:00+00:00"}
    (tmp_path / "state.json").write_text(json.dumps({"containers": {}, "rest": rest}), encoding="utf-8")
    awake = tmp_path / "awake"
    awake.write_text(json.dumps({"session": "2026-10-30", "since": "2026-10-30T12:30:00+00:00",
                                 "by": "mm deploy 1a2b3c4d"}), encoding="utf-8")
    with caplog.at_level(logging.INFO, logger="shared.collector_state"):
        assert collector_state.resting(friday, reader="t", state_dir=tmp_path) is True
    said = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert said == ["collector_resting session=2026-10-30"]
    assert sentence(said[0]) == ("The collector is at its night rest after the 2026-10-30 session: nothing asks it "
                                 "until the morning start")
    awake.write_text(json.dumps({"session": "2026-10-30", "since": "2026-10-30T12:40:00+00:00", "by": "mm start"}),
                     encoding="utf-8")
    assert collector_state.resting(friday, reader="t", state_dir=tmp_path) is False


def test_the_rest_line_after_midnight_names_the_session_that_comes_next_not_the_one_after():
    # Live 18 Nov 04:15 IST: the line said "until the next session (Thu 19 Nov)" while the next session was that very day
    # (Wed 18 Nov): the line counted from today's date instead of from the session the lane rests after.
    lane = LiveLane(Service(t(4, 15, day=date(2026, 11, 18))))
    words = lane._rest_words(t(4, 15, day=date(2026, 11, 18)), DAY, t(15, 42))
    assert "until the next session (Wed 18 Nov)" in words and "Thu 19 Nov" not in words
