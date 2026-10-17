"""T-332 / R-097: scheduler clock drill. Every scheduled task is run through a simulated trading day, a weekend day and an
NSE holiday on a FAKE CLOCK (nothing sleeps, nothing is started, no Kite, no network) and must fire / not fire at the
right times. Systemd timers are evaluated from their unit files (deploy/systemd, mia/deploy/systemd); the code that
those timers start is exercised through its own clock seam.

Run (WSL): cd /mnt/d/Projects/MarketMind/mia && /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ../tests/ops/test_scheduler_clockdrill.py

Day types (2026 calendar in mia/config/market_calendar.json): TRADING Tue 6 Oct, WEEKEND Sat 10 Oct, HOLIDAY Tue 20 Oct.
Known gaps that the drill documents (xfail / characterisation) are listed in evidence/testing/2026-10-06/coldstart-drill.md.
"""
from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
import sys
import types
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT / "mia", ROOT / "scripts"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import launch_tasks  # noqa: E402
import mm_policy  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc
TRADING, WEEKEND, HOLIDAY = date(2026, 10, 6), date(2026, 10, 10), date(2026, 10, 20)
DAYS = {"trading": TRADING, "weekend": WEEKEND, "holiday": HOLIDAY}
CONF = mm_policy.load_conf()
UNIT_DIRS = (ROOT / "mia" / "deploy" / "systemd", ROOT / "deploy" / "systemd")


def at(day: date, hh: int, mm: int = 0, ss: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, ss, tzinfo=IST)


# ------------------------------------------------------------------------------------------------ systemd timers
def unit(name: str) -> Path:
    for folder in UNIT_DIRS:
        if (folder / name).exists():
            return folder / name
    raise FileNotFoundError(name)


_DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def calendar_specs(timer: str) -> list[tuple[set[int], str, str]]:
    """OnCalendar lines as (weekday numbers, HH:MM, zone). Only the `Dow..Dow HH:MM Zone` and (T-978, every day)
    `*-*-* HH:MM Zone` shapes these units use."""
    specs = []
    for line in unit(timer).read_text(encoding="utf-8").splitlines():
        m = re.match(r"^OnCalendar=(\w{3})\.\.(\w{3}) (\d\d:\d\d) (\S+)\s*$", line)
        if m:
            lo, hi = _DOW.index(m.group(1)), _DOW.index(m.group(2))
            specs.append((set(range(lo, hi + 1)), m.group(3), m.group(4)))
        m = re.match(r"^OnCalendar=\*-\*-\* (\d\d:\d\d) (\S+)\s*$", line)
        if m:
            specs.append((set(range(7)), m.group(1), m.group(2)))
    assert specs, f"{timer}: no parseable OnCalendar line"
    return specs


def timer_fires(timer: str, day: date) -> list[str]:
    """HH:MM IST at which the timer would fire on `day`, by stepping a fake clock minute by minute."""
    specs, fired = calendar_specs(timer), []
    for minute in range(24 * 60):
        now = at(day, minute // 60, minute % 60)
        for days, hhmm, zone in specs:
            local = now.astimezone(ZoneInfo(zone))
            if local.weekday() in days and local.strftime("%H:%M") == hhmm:
                fired.append(now.strftime("%H:%M"))
    return fired


TIMERS = {  # timer -> (trading-day firings, whether a weekend day fires anything)
    "mia-recorder.timer": ["08:50"],
    "marketmind-preopen-check.timer": ["08:35"],
    "mia-ban-list.timer": ["07:30", "07:50", "08:05", "08:20", "08:40", "08:55", "17:30", "19:00", "21:30"],
    # T-978: the night slots (backtest jobs for the previous session) fire every day; 16:45 replaced 17:05
    "mia-batches.timer": ["01:30", "02:00", "16:00", "16:20", "16:45", "20:00"],
    "aiad-warm.timer": ["08:55"],
    "aiad-cool.timer": ["16:00"],
    "aiad-reference-daily.timer": ["16:30"],
}


@pytest.mark.parametrize("timer,expected", sorted(TIMERS.items()))
def test_timer_fires_at_the_documented_times_on_a_trading_day(timer, expected):
    assert timer_fires(timer, TRADING) == expected


@pytest.mark.parametrize("timer", sorted(set(TIMERS) - {"mia-batches.timer"}))
def test_timers_never_fire_on_a_weekend(timer):
    assert timer_fires(timer, WEEKEND) == [] and timer_fires(timer, WEEKEND + timedelta(days=1)) == []


def test_batches_fire_only_their_night_slots_on_a_weekend():
    # T-978: Saturday 01:30 is the night after Friday's session; the runner finds nothing new on Sunday / Monday nights.
    assert timer_fires("mia-batches.timer", WEEKEND) == ["01:30", "02:00"]
    assert timer_fires("mia-batches.timer", WEEKEND + timedelta(days=1)) == ["01:30", "02:00"]


def test_timers_are_not_holiday_aware_so_the_service_itself_must_be_a_noop_on_a_holiday():
    # systemd OnCalendar fires on a weekday holiday; R-095 puts the holiday check inside the started code (tests below).
    assert timer_fires("mia-recorder.timer", HOLIDAY) == ["08:50"]
    assert timer_fires("marketmind-preopen-check.timer", HOLIDAY) == ["08:35"]


@pytest.mark.parametrize("timer", ["mia-recorder.timer", "marketmind-preopen-check.timer", "mia-ban-list.timer",
                                   "marketmind-session-bundle.timer", "mia-batches.timer"])
def test_timers_replay_a_slot_missed_while_the_machine_was_off(timer):
    # R-095 P0: a late launch must not lose the day's recorder / ban list / pre-open check / bundle.
    assert re.search(r"^Persistent=true\s*$", unit(timer).read_text(encoding="utf-8"), re.M)


@pytest.mark.skipif(not shutil.which("systemd-analyze"), reason="systemd-analyze not available")
@pytest.mark.parametrize("timer", sorted(TIMERS) + ["marketmind-session-bundle.timer"])
def test_every_oncalendar_line_is_valid_for_systemd(timer):
    for line in unit(timer).read_text(encoding="utf-8").splitlines():
        if line.startswith("OnCalendar="):
            r = subprocess.run(["systemd-analyze", "calendar", line.split("=", 1)[1]], capture_output=True, text=True)
            assert r.returncode == 0, f"{timer}: {line}: {r.stderr.strip()}"


# ------------------------------------------------------------------------------------------------ pre-open 08:35, recorder 08:50
@pytest.mark.parametrize("hh,mm,expected", [(8, 29, []), (8, 30, ["go-no-go"]), (8, 35, ["go-no-go"]), (10, 0, ["go-no-go"]), (15, 30, ["go-no-go"]),
                                            (15, 31, [])])
def test_preopen_check_runs_inside_its_window_on_a_trading_day(hh, mm, expected):
    assert launch_tasks.plan("preopen", at(TRADING, hh, mm), "live", CONF)[0] == expected


@pytest.mark.parametrize("day", ["weekend", "holiday"])
def test_preopen_and_launch_tasks_do_nothing_on_a_weekend_or_holiday(day):
    for hh, mm in ((8, 35), (8, 50), (10, 0), (15, 0)):
        assert launch_tasks.plan("preopen", at(DAYS[day], hh, mm), "live", CONF)[0] == []
        assert launch_tasks.plan("launch", at(DAYS[day], hh, mm), "live", CONF)[0] == []


@pytest.mark.parametrize("hh,mm,recorder", [(8, 49, False), (8, 50, True), (12, 0, True), (15, 30, True), (15, 31, False)])
def test_recorder_starts_from_08_50_to_15_30_on_a_trading_day(hh, mm, recorder):
    cmds = launch_tasks.plan("launch", at(TRADING, hh, mm), "live", CONF)[0]
    assert ("systemctl start --no-block mia-recorder.service" in cmds) is recorder


def test_dev_machine_never_runs_launch_tasks():
    assert launch_tasks.plan("launch", at(TRADING, 10, 0), "dev", CONF)[0] == []
    assert launch_tasks.plan("preopen", at(TRADING, 9, 0), "dev", CONF)[0] == []


# ------------------------------------------------------------------------------------------------ ban-list slots
def test_ban_list_slots_fetch_on_trading_days_and_skip_closed_days(monkeypatch):
    ban = pytest.importorskip("market_events.ban_retry")
    monkeypatch.delenv("MARKET_EVENTS_BAN_PUSH_URL", raising=False)
    config = {"sources": {"nse_fo_ban": {"evening_cutoff_ist": "16:00"}}}
    trading = lambda d: mm_policy.is_trading_day(d, CONF)  # noqa: E731

    def skip(day, hhmm):
        h, m = (int(x) for x in hhmm.split(":"))
        return ban.skip_reason(config, now=at(day, h, m), is_trading_day=trading)

    for slot in ("08:05", "08:40", "17:30"):
        assert skip(TRADING, slot) is None, slot                                  # fetch
    for slot in ("08:05", "08:40"):
        assert skip(WEEKEND, slot) == "not a trading day"
        assert skip(HOLIDAY, slot) == "not a trading day"
    # the evening list is for the NEXT trading day: 1 Oct evening targets Mon 5 Oct (2 Oct holiday, then a weekend)
    assert ban.target_date(at(date(2026, 10, 1), 17, 30), trading) == date(2026, 10, 5)
    assert ban.target_date(at(TRADING, 8, 5), trading) == TRADING
    assert ban.target_date(at(TRADING, 17, 30), trading) == date(2026, 10, 7)


# ------------------------------------------------------------------------------------------------ orchestrator decision scheduler
class StopSim(Exception):
    pass


class FakeClock:
    def __init__(self, start: datetime, end: datetime):
        self.now, self.end = start.astimezone(UTC), end.astimezone(UTC)

    def __call__(self) -> datetime:
        return self.now

    @property
    def ts(self) -> float:
        return self.now.timestamp()

    async def sleep(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)
        if self.now >= self.end:
            raise StopSim


class FakeRunner:
    def __init__(self, clock: FakeClock):
        self.clock, self.runs = clock, []
        self.running, self.state = False, {}

    async def run(self, trigger: str) -> dict:
        self.runs.append(self.clock.now.astimezone(IST))
        return {}


def drive_scheduler(monkeypatch, day: date, start=(8, 0), end=(16, 0)):
    ds = pytest.importorskip("orchestrator.decision_scheduler")
    clock = FakeClock(at(day, *start), at(day, *end))
    monkeypatch.setattr(ds, "time", types.SimpleNamespace(monotonic=lambda: clock.ts, time=lambda: clock.ts))
    for name in ("DECISION_SCHEDULER_ENABLED", "DECISION_SCHEDULER_INTERVAL_SECONDS",
                 "DECISION_SCHEDULER_PREOPEN_INTERVAL_SECONDS", "DECISION_SCHEDULER_IDLE_POLL_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    runner = FakeRunner(clock)
    sched = ds.DecisionScheduler(runner, clock=clock, sleep=clock.sleep)
    with pytest.raises(StopSim):
        asyncio.run(sched.loop())
    return sched, runner.runs


# T-360 (config/session_schedule.yaml): decisions follow the published INDEX continuous session. Before 3 Aug 2026 it
# ran 09:15-15:30; from 3 Aug 2026 (NSE/CMTR/74466 closing auction 15:15-15:35, index frozen per NSE/CMTR/73362) it
# ends at 15:15 and CLOSING_AUCTION (15:15-15:40, F&O still trading per NSE/FAOP/74467) makes no new decisions.
PRE_CAS_TRADING = date(2026, 7, 28)     # Tuesday, era NSE-PRE-CAS (no 2026 holiday in July)


@pytest.mark.parametrize("day,last_run,live_minutes", [
    (TRADING, (15, 14, 30), 6 * 60),            # CAS era: last cycle 15:14:30, index close 15:15
    (PRE_CAS_TRADING, (15, 29, 30), 6 * 60 + 15),   # pre-CAS era: unchanged 09:00-15:29:30
])
def test_decision_scheduler_runs_from_09_00_to_the_index_close_on_a_trading_day(monkeypatch, day, last_run, live_minutes):
    sched, runs = drive_scheduler(monkeypatch, day)
    assert runs, "no cycles on a trading day"
    assert runs[0] == at(day, 9, 0) and runs[-1] == at(day, *last_run)
    pre = [r for r in runs if r < at(day, 9, 15)]
    live = [r for r in runs if r >= at(day, 9, 15)]
    assert len(pre) == 15 and {(b - a).total_seconds() for a, b in zip(pre, pre[1:])} == {60.0}   # pre-open every 60 s
    assert len(live) == live_minutes * 2 and {(b - a).total_seconds() for a, b in zip(live, live[1:])} == {30.0}
    assert sched.session == "POST_MARKET" and "no cycles outside market hours" in sched.idle_reason


@pytest.mark.parametrize("day", ["weekend", "holiday"])
def test_decision_scheduler_stays_idle_all_day_on_a_weekend_or_holiday(monkeypatch, day):
    sched, runs = drive_scheduler(monkeypatch, DAYS[day], start=(0, 0), end=(23, 59))
    assert runs == [] and sched.idle_reason


def test_decision_scheduler_is_idle_when_the_calendar_year_is_unverified(monkeypatch):
    _, runs = drive_scheduler(monkeypatch, date(2027, 1, 5))   # no 2027 calendar: fail closed
    assert runs == []


@pytest.mark.parametrize("hh,mm,expected", [(8, 59, "CLOSED"), (9, 0, "PRE_MARKET"), (9, 14, "PRE_MARKET"), (9, 15, "OPENING"),
                                            (9, 30, "ACTIVE"), (14, 44, "ACTIVE"), (14, 45, "LATE_SESSION"), (15, 4, "LATE_SESSION"),
                                            (15, 5, "CLOSING"), (15, 14, "CLOSING"), (15, 15, "CLOSING_AUCTION"),
                                            (15, 39, "CLOSING_AUCTION"), (15, 40, "POST_MARKET")])
def test_session_engine_boundaries(hh, mm, expected):
    # CAS era (6 Oct 2026): index close 15:15 (late = close-30, closing = close-10), F&O close 15:40 ends the auction phase
    from orchestrator.session import MarketSessionEngine
    assert MarketSessionEngine().current_session(at(TRADING, hh, mm)).value == expected


@pytest.mark.parametrize("hh,mm,expected", [(8, 59, "CLOSED"), (9, 0, "PRE_MARKET"), (9, 15, "OPENING"), (9, 30, "ACTIVE"),
                                            (14, 59, "ACTIVE"), (15, 0, "LATE_SESSION"), (15, 20, "CLOSING"),
                                            (15, 29, "CLOSING"), (15, 30, "POST_MARKET")])
def test_session_engine_boundaries_before_the_closing_auction(hh, mm, expected):
    # pre-CAS era keeps the old fixed table exactly (no CLOSING_AUCTION phase: index and F&O both closed at 15:30)
    from orchestrator.session import MarketSessionEngine
    assert MarketSessionEngine().current_session(at(PRE_CAS_TRADING, hh, mm)).value == expected


# ------------------------------------------------------------------------------------------------ picks board
def picks_mod():
    return pytest.importorskip("orchestrator.ideas.picks")


def test_picks_board_reranks_exactly_at_each_configured_time(tmp_path):
    picks = picks_mod()
    cfg = picks.load_config()
    times = [t.strftime("%H:%M") for t in cfg["rescore"]]
    assert times == ["09:30", "09:45", "10:15", "11:00", "12:00", "13:00"]
    srcs = {(f"S{i}", "BUY"): picks.build_source(
        {"symbol": f"S{i}", "company": "x", "side": "BUY", "family": "BREAKOUT", "score": 90 - i, "distance_atr": 0.3,
         "distance_pct": 0.5, "fno": False, "reasons": [], "levels_if_triggered": {"entry": 100.0, "target": 108.0, "stop": 96.0},
         "contract_to_watch": None}, "BUY", None, [], cfg) for i in range(3)}
    live = {f"S{i}": {"ltp": 99.0, "change_pct": 1.0, "rel_volume": 2.0, "tags": [], "tick_age_s": 1.0, "instrument_token": 7}
            for i in range(3)}
    state = picks.new_state(TRADING.isoformat())
    picks.step(state, srcs, {}, live, None, at(TRADING, 9, 20), cfg)           # board formed at 09:20: 09:30.. still ahead
    assert state["done_slots"] == []
    rescores = lambda: sum(1 for e in state["events"] if e["event"] == "RESCORE")  # noqa: E731
    for n, slot in enumerate(times, start=1):
        h, m = (int(x) for x in slot.split(":"))
        before = at(TRADING, h, m) - timedelta(seconds=1)
        picks.step(state, srcs, {}, live, None, before, cfg)
        assert rescores() == n - 1, f"fired before {slot}"
        picks.step(state, srcs, {}, live, None, at(TRADING, h, m), cfg)
        assert rescores() == n, f"did not fire at {slot}"
        picks.step(state, srcs, {}, live, None, at(TRADING, h, m, 30), cfg)   # once only
        assert rescores() == n
    assert state["done_slots"] == times


def make_picks_service(tmp_path, when):
    from orchestrator.ideas.store import IdeaStore
    picks = picks_mod()
    scan_row = {"symbol": "AAA", "company": "AAA Ltd.", "side": "BUY", "family": "BREAKOUT", "score": 80.0, "distance_atr": 0.3,
                "distance_pct": 0.5, "fno": False, "reasons": ["r1"], "contract_to_watch": None,
                "levels_if_triggered": {"entry": 100.0, "target": 108.0, "stop": 96.0}}
    scan = {"scan_id": "s1", "created_at": "2026-10-05T12:00:00+00:00", "as_of": "2026-10-05", "config_version": "x",
            "buy": [scan_row], "sell": []}
    scanner = {"as_of": "x", "session_open": True, "stale": False, "context": [], "falling": [],
               "rising": [{"symbol": "AAA", "instrument_token": 11, "ltp": 99.4, "change_pct": 1.8, "rel_volume": 2.3,
                           "tags": [], "tick_age_s": 1.2}]}

    async def fetch(path):
        return (200, scanner) if path.startswith("/scanner") else None

    class Ban:
        def banned_symbols(self, day):
            return frozenset()

    class Svc:
        ban_list = Ban()

    live = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    live.initialize()
    live.save_scan(scan)
    service = picks.PicksService(live, Svc(), fetch=fetch, now=lambda: when)
    service.backtest_lookup = lambda *a, **k: {"status": "UNAVAILABLE", "reason": "none"}
    return service


def test_picks_service_forms_a_board_on_a_trading_day_and_not_on_a_weekend(tmp_path):
    (tmp_path / "t").mkdir()
    board = asyncio.run(make_picks_service(tmp_path / "t", at(TRADING, 10, 0)).evaluate(force=True))
    assert [p["symbol"] for p in board["picks"]] == ["AAA"]
    (tmp_path / "w").mkdir()
    off = asyncio.run(make_picks_service(tmp_path / "w", at(WEEKEND, 10, 0)).evaluate(force=True))
    assert off["picks"] == [] and any("Weekend" in n for n in off["notes"])


def test_picks_service_forms_no_board_on_an_nse_holiday(tmp_path):
    view = asyncio.run(make_picks_service(tmp_path, at(HOLIDAY, 10, 0)).evaluate(force=True))
    assert view["picks"] == []


# ------------------------------------------------------------------------------------------------ ideas worker calendar
def last_completed(now: datetime) -> date:
    svc = pytest.importorskip("orchestrator.ideas.service")
    from orchestrator.session import MarketSessionEngine
    return svc.IdeasService.last_completed_session(types.SimpleNamespace(sessions=MarketSessionEngine()), now)


@pytest.mark.parametrize("now,expected", [
    (at(TRADING, 15, 34), date(2026, 10, 5)),       # CAS era: official close known 15:35 (auction matching ends)
    (at(TRADING, 15, 35), TRADING),                 # at the official close today's scan becomes due
    (at(PRE_CAS_TRADING, 15, 29), date(2026, 7, 27)),   # pre-CAS era: official close 15:30
    (at(PRE_CAS_TRADING, 15, 30), PRE_CAS_TRADING),
    (at(WEEKEND, 11, 0), date(2026, 10, 9)),        # Saturday -> Friday
    (at(date(2026, 10, 5), 8, 0), date(2026, 10, 1)),   # Mon after a Friday holiday (2 Oct) -> Thu
    (at(HOLIDAY, 16, 0), date(2026, 10, 19)),       # a holiday never counts as a completed session
])
def test_ideas_worker_last_completed_session(now, expected):
    assert last_completed(now) == expected


# ------------------------------------------------------------------------------------------------ batches (after-close jobs)
def test_after_close_batches_become_due_at_their_time_and_never_on_closed_days():
    runner_mod = pytest.importorskip("batch_scheduler.runner")
    jobs = pytest.importorskip("batch_scheduler.jobs")
    settings = jobs.load_settings()
    runner = runner_mod.Runner(settings)
    assert settings.jobs, "no batch jobs configured"

    def state_except(target: date) -> dict:   # every other recent session already succeeded: only `target` can be due
        days = [target - timedelta(days=i) for i in range(1, 12)]
        return {"jobs": {j.name: {d.isoformat(): {"status": runner_mod.SUCCESS} for d in days} for j in settings.jobs}}

    for job in settings.jobs:
        if not job.trading_days_only:
            continue
        due = job.due_at(TRADING, settings.market_close)
        names = lambda when: [(j.name, d) for j, d in runner.plan(when, state_except(TRADING)) if j.name == job.name and d == TRADING]  # noqa: E731
        assert names(due - timedelta(minutes=1)) == [], f"{job.name} due early"
        assert names(due) == [(job.name, TRADING)], f"{job.name} not due at {due:%H:%M}"
        for closed in (WEEKEND, HOLIDAY):
            when = job.due_at(closed, settings.market_close) + timedelta(minutes=1)
            assert not [1 for j, d in runner.plan(when, state_except(closed)) if d == closed], f"{job.name} planned for {closed}"


# ------------------------------------------------------------------------------------------------ signal engine session + scanner
def engine_mod():
    for name in ("pyarrow", "polars", "duckdb", "numba"):
        pytest.importorskip(name)
    return pytest.importorskip("signal_engine.service")


def engine_calendar() -> dict:
    return engine_mod().load_calendar()


@pytest.mark.parametrize("day,hh,mm,ss,expected", [
    ("trading", 9, 14, 59, False), ("trading", 9, 15, 0, True), ("trading", 12, 0, 0, True), ("trading", 15, 14, 59, True),
    ("trading", 15, 15, 0, False),            # CAS era: F&O-stock continuous session ends 15:15 (auction is not continuous)
    ("pre_cas", 15, 29, 59, True), ("pre_cas", 15, 30, 0, False),   # pre-CAS era: 09:15-15:30
    ("weekend", 11, 0, 0, False), ("holiday", 11, 0, 0, False)])
def test_scanner_session_open_flag(day, hh, mm, ss, expected):
    service = engine_mod()
    when = PRE_CAS_TRADING if day == "pre_cas" else DAYS[day]
    assert service.session_open(at(when, hh, mm, ss), engine_calendar()) is expected


def test_engine_session_loop_opens_at_watch_from_and_closes_once_at_idle_after():
    service = engine_mod()
    from signal_engine import config as C
    cfg = C.load_config()
    assert (cfg.sessions.watch_from, cfg.sessions.idle_after) == ("08:45", "15:40")

    def simulate(day: date):
        clock = [at(day, 8, 0)]
        calls = {"start": [], "end": []}

        class Stub:
            pass

        stub = Stub()
        stub.cfg, stub.calendar, stub.now = cfg, engine_calendar(), lambda: clock[0]
        stub.session_day = stub.eod_done = None
        stub.last_flush = 1e18      # never flush
        stub.disk = {}

        async def start_session(d):
            stub.session_day = d
            calls["start"].append(clock[0])

        async def end_session(d):
            stub.eod_done = d
            calls["end"].append(clock[0])

        async def flush_bars(d):
            return None

        stub.start_session, stub.end_session, stub.flush_bars = start_session, end_session, flush_bars

        async def run():
            while clock[0] < at(day, 17, 0):
                await service.Engine._session_tick(stub)
                clock[0] += timedelta(seconds=10)    # the real loop sleeps 10 s between ticks
        asyncio.run(run())
        return calls

    trading = simulate(TRADING)
    assert trading["start"] == [at(TRADING, 8, 45)] and trading["end"] == [at(TRADING, 15, 40)]
    for closed in (WEEKEND, HOLIDAY):
        assert simulate(closed) == {"start": [], "end": []}


def test_engine_session_loop_late_launch_starts_the_session_at_once_and_after_idle_never():
    service = engine_mod()
    from signal_engine import config as C
    cfg = C.load_config()
    started = []

    def tick(day, hh, mm):
        stub = types.SimpleNamespace(cfg=cfg, calendar=engine_calendar(), now=lambda: at(day, hh, mm), session_day=None, eod_done=None,
                                     last_flush=1e18, disk={})

        async def start_session(d):
            started.append((hh, mm))

        async def end_session(d):
            return None

        async def flush_bars(d):
            return None
        stub.start_session, stub.end_session, stub.flush_bars = start_session, end_session, flush_bars
        asyncio.run(service.Engine._session_tick(stub))
    tick(TRADING, 11, 27)     # launched mid-session: warm-up starts on the first tick
    assert started == [(11, 27)]
    tick(TRADING, 15, 41)     # launched after idle_after: nothing to start
    assert started == [(11, 27)]


# ------------------------------------------------------------------------------------------------ insight minute recorder
@pytest.mark.parametrize("day,hh,mm,expected", [
    ("trading", 9, 14, False), ("trading", 9, 15, True), ("trading", 15, 30, True), ("trading", 15, 39, True),
    ("trading", 15, 40, False),               # CAS era: F&O (option chain) trades 09:15-15:40 (NSE/FAOP/74467)
    ("pre_cas", 15, 29, True), ("pre_cas", 15, 30, False),   # pre-CAS era: F&O 09:15-15:30, end-exclusive
    ("weekend", 11, 0, False), ("holiday", 11, 0, False)])
def test_insight_snapshot_recorder_gate(day, hh, mm, expected):
    chain = pytest.importorskip("insight_data.chain")
    when = PRE_CAS_TRADING if day == "pre_cas" else DAYS[day]
    assert chain.market_session(at(when, hh, mm))["is_market_open"] is expected


# ------------------------------------------------------------------------------------------------ alerts quiet window
def test_opening_quiet_window_is_off_now_that_the_owner_rule_is_removed():
    # T-874 (owner 16 Oct: no personal rules): the opening no-trade window (and the alert quiet window that followed it)
    # is removed, so no time of day is quiet
    ab = pytest.importorskip("orchestrator.alert_budget")
    cfg = ab.load_config()
    risk = yaml.safe_load((ROOT / "mia" / "config" / "risk.yaml").read_text(encoding="utf-8"))
    assert risk["session_rules"]["opening_session_no_trade_minutes"] is None and cfg["opening_quiet_minutes"] == 0
    for day in DAYS.values():
        for hh, mm in ((9, 15), (9, 20), (12, 0)):
            assert not ab.in_quiet_window(at(day, hh, mm), cfg)


# ------------------------------------------------------------------------------------------------ nightly bundle 19:20, study 19:45
def test_nightly_bundle_timer_matches_its_documented_times_and_fires_on_the_right_days():
    assert timer_fires("marketmind-session-bundle.timer", TRADING) == ["08:00", "19:20"]            # Tuesday: morning rerun + night
    assert timer_fires("marketmind-session-bundle.timer", date(2026, 10, 5)) == ["19:20"]           # Monday: no morning rerun
    assert timer_fires("marketmind-session-bundle.timer", WEEKEND) == ["08:00"]                     # Saturday: rerun of Friday only
    assert timer_fires("marketmind-session-bundle.timer", date(2026, 10, 11)) == []                 # Sunday
    logging_cfg = yaml.safe_load((ROOT / "mia" / "config" / "logging.yaml").read_text(encoding="utf-8"))["bundle"]
    assert (logging_cfg["bundle_at_ist"], logging_cfg["morning_rerun_at_ist"]) == ("19:20", "08:00")


@pytest.mark.parametrize("now,expected", [
    (at(TRADING, 19, 20), "2026-10-06"),               # night run: today's session
    (at(date(2026, 10, 7), 8, 0), "2026-10-06"),       # next-morning rerun: yesterday's session
    (at(WEEKEND, 8, 0), "2026-10-09"),                 # Saturday rerun: Friday
    (at(date(2026, 10, 5), 19, 20), "2026-10-05"),
])
def test_nightly_bundle_picks_the_right_session_day(now, expected):
    sb = pytest.importorskip("session_bundle")
    assert sb.default_day(now) == expected


def test_nightly_bundle_day_skips_nse_holidays():
    # R-095: default_day() walks back over weekends AND the exchange calendar (2 Oct 2026 is a holiday).
    sb = pytest.importorskip("session_bundle")
    assert sb.default_day(at(date(2026, 10, 2), 19, 20)) == "2026-10-01"
    assert sb.default_day(at(date(2026, 10, 3), 8, 0)) == "2026-10-01"                  # Saturday after the holiday
    assert sb.default_day(at(date(2026, 10, 20), 19, 20)) == "2026-10-19"               # holiday Tue 20 Oct
    assert sb.default_day(at(date(2026, 10, 21), 8, 0)) == "2026-10-19"                 # morning rerun after it
    assert sb.default_day(at(date(2026, 10, 21), 19, 20)) == "2026-10-21"


def test_evening_study_task_runs_after_the_bundle_on_weekdays():
    text = (ROOT / "scripts" / "Install-StudySchedule.ps1").read_text(encoding="utf-8")
    at_ = re.search(r"\$At = '(\d\d:\d\d)'", text).group(1)
    rerun = re.search(r"\$RerunAt = '(\d\d:\d\d)'", text).group(1)
    assert (at_, rerun) == ("19:45", "08:00")
    assert at_ > "19:20"                                                  # the study needs the nightly bundle first
    assert "-DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At $local" in text
    assert "Tuesday, Wednesday, Thursday, Friday, Saturday -At $rerunLocal" in text
    assert "-StartWhenAvailable" in text                                  # a missed slot runs when the machine is back
