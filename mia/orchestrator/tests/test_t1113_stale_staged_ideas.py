from datetime import date, datetime

import market_schedule
from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.service import TRACKING_ENDED, ended_untracked_ideas, option_lane_tracks
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore
from orchestrator.ideas.simulate import session_close_at

MIN_SESSIONS = 3   # config/ideas.yaml relative_volume.min_sessions


def idea(idea_id, opened, status, family="STAGED_BREAKOUT"):
    entry_at = datetime.combine(opened, datetime.min.time(), IST).replace(hour=10)
    return Idea(idea_id=idea_id, kind="OPTION", symbol="ADANIENT", side="BUY", family=family,
                horizon="OPTION", entry=0.0, entry_at=entry_at, stop=0.0, targets=[], reasons=[],
                opened_session=opened, status=status,
                contract={"label": "ADANIENT OCT 2650 CE", "tradingsymbol": "ADANIENT OCT 2650 CE"})


def stored(tmp_path, ideas, now):
    store = IdeaStore(tmp_path / "ideas.sqlite3", "REPLAY")
    store.initialize()
    store.save_ideas(ideas, detected_at=now)
    return store


def test_previous_session_untriggered_staged_ideas_expire_at_their_close(tmp_path):
    friday = date(2026, 10, 16)
    monday = date(2026, 10, 19)
    now = datetime(2026, 10, 19, 9, 20, tzinfo=IST)
    store = stored(tmp_path, [
        idea("old-pending", friday, "PENDING"),
        idea("old-watch-only", friday, "WATCH_ONLY", "STAGED_BREAKDOWN"),
        idea("old-equity", friday, "PENDING", "BREAKOUT"),
        idea("today-pending", monday, "PENDING"),
    ], now)

    assert ended_untracked_ideas(store, datetime(2026, 10, 16, 15, 34, tzinfo=IST), MIN_SESSIONS) == []
    expired = ended_untracked_ideas(store, now, MIN_SESSIONS)
    assert {row.idea_id for row in expired} == {"old-pending", "old-watch-only"}
    assert all(row.status == "EXPIRED" for row in expired)
    assert all(row.events[-1].type == "IDEA_EXPIRED" for row in expired)
    assert all(row.events[-1].at == session_close_at(friday) for row in expired)

    store.save_ideas(expired, detected_at=now, live_session=monday)
    rows = {row["idea_id"]: row for row in store.ideas(limit=20, events="full")}
    assert rows["old-pending"]["status"] == "EXPIRED"
    assert rows["old-pending"]["events"][-1]["type"] == "IDEA_EXPIRED"
    assert rows["old-equity"]["status"] == "PENDING"
    assert rows["today-pending"]["status"] == "PENDING"
    assert ended_untracked_ideas(store, now, MIN_SESSIONS) == []


def test_t1886_option_lane_window_follows_the_schedule_holiday_and_weekend():
    """20 Oct 2026 is an NSE holiday (Dussehra) and 24-25 Oct a weekend: the 7-day 5-minute window and the 3 earlier
    sessions the relative-volume profile needs decide how long a carried idea is re-derived."""
    schedule = market_schedule.load()
    assert schedule.is_trading_day(date(2026, 10, 20)) is False
    tracks = lambda opened, day: option_lane_tracks(opened, day, MIN_SESSIONS, schedule)  # noqa: E731
    assert tracks(date(2026, 10, 19), date(2026, 10, 21)) is True    # 14, 15, 16 before it
    assert tracks(date(2026, 10, 19), date(2026, 10, 22)) is False   # only 15, 16 left in the window
    assert tracks(date(2026, 10, 23), date(2026, 10, 26)) is True    # Friday's idea is still followed on Monday
    assert tracks(date(2026, 10, 23), date(2026, 10, 27)) is False


def test_t1886_ideas_no_live_pass_follows_end_with_an_honest_reason(tmp_path):
    """Live 25 Oct: staged ideas of 15-23 Oct and intraday option ideas of 19-23 Oct were still ACTIVE on Sunday."""
    sunday = datetime(2026, 10, 25, 11, 0, tzinfo=IST)
    friday, thursday, monday19 = date(2026, 10, 23), date(2026, 10, 22), date(2026, 10, 19)
    store = stored(tmp_path, [
        idea("staged-fri", friday, "ACTIVE"),
        idea("staged-15", date(2026, 10, 15), "ACTIVE", "STAGED_BREAKDOWN"),
        idea("intraday-fri", friday, "ACTIVE", "INTRADAY_BREAKDOWN"),
        idea("intraday-thu", thursday, "ACTIVE", "INTRADAY_BREAKDOWN"),
        idea("intraday-19", monday19, "ACTIVE", "INTRADAY_BREAKOUT"),
        idea("equity-fri", friday, "ACTIVE", "BREAKOUT"),
    ], sunday)

    # Friday after the close (a trading day): Friday's ideas are that session's own, nothing of Friday ends yet
    assert {i.idea_id for i in ended_untracked_ideas(store, datetime(2026, 10, 23, 15, 40, tzinfo=IST),
                                                     MIN_SESSIONS)} == {"staged-15", "intraday-19"}

    ended = {i.idea_id: i for i in ended_untracked_ideas(store, sunday, MIN_SESSIONS)}
    assert set(ended) == {"staged-fri", "staged-15", "intraday-thu", "intraday-19"}
    assert all(i.status == "CLOSED" and i.events[-1].type == TRACKING_ENDED and i.events[-1].price is None
               for i in ended.values())
    assert ended["staged-fri"].events[-1].at == session_close_at(friday)
    assert ended["staged-15"].events[-1].at == session_close_at(date(2026, 10, 15))
    assert ended["intraday-thu"].events[-1].at == session_close_at(friday)          # followed through Friday
    assert ended["intraday-19"].events[-1].at == session_close_at(date(2026, 10, 21))   # the holiday shortened it
    assert "21" in ended["intraday-19"].events[-1].detail["reason"]

    store.save_ideas(list(ended.values()), detected_at=sunday, live_session=date(2026, 10, 26))
    rows = {row["idea_id"]: row for row in store.ideas(limit=20, events="full")}
    assert rows["staged-fri"]["status"] == "CLOSED"
    assert rows["staged-fri"]["events"][-1]["type"] == TRACKING_ENDED
    assert rows["intraday-fri"]["status"] == "ACTIVE"     # D-001: carried, Monday's pass still follows it
    assert rows["equity-fri"]["status"] == "ACTIVE"
    assert ended_untracked_ideas(store, sunday, MIN_SESSIONS) == []

    # Tuesday: Friday's intraday idea left the window after Monday, so it ends at Monday's close
    tuesday = ended_untracked_ideas(store, datetime(2026, 10, 27, 9, 0, tzinfo=IST), MIN_SESSIONS)
    assert [(i.idea_id, i.events[-1].at) for i in tuesday] == [("intraday-fri", session_close_at(date(2026, 10, 26)))]


def test_t1886_unknown_schedule_ends_no_entered_idea(tmp_path):
    class Unknown:
        def is_trading_day(self, day):
            return None

    sunday = datetime(2026, 10, 25, 11, 0, tzinfo=IST)
    store = stored(tmp_path, [idea("staged-fri", date(2026, 10, 23), "ACTIVE"),
                              idea("intraday-19", date(2026, 10, 19), "ACTIVE", "INTRADAY_BREAKOUT")], sunday)
    assert ended_untracked_ideas(store, sunday, MIN_SESSIONS, Unknown()) == []


def test_t1886_worker_sweeps_before_the_kite_check_and_at_most_every_interval():
    """Root cause part 2: off-market without a Kite login no pass ran, so nothing ever ended these rows. The worker
    sweep needs no Kite and runs before the credentials check, at most every UNTRACKED_SWEEP_S."""
    import asyncio

    from orchestrator.ideas import service as service_module

    svc = service_module.IdeasService.__new__(service_module.IdeasService)
    svc.clock = lambda: datetime(2026, 10, 25, 11, 0, tzinfo=IST)
    svc.state = {}
    svc._sweep_due = 0.0
    calls = []

    async def end(now):
        calls.append(now)
        return 0
    svc._end_untracked = end

    asyncio.run(svc._sweep_untracked())
    asyncio.run(svc._sweep_untracked())
    assert calls == [datetime(2026, 10, 25, 11, 0, tzinfo=IST)]
    assert svc._sweep_due > service_module.clk.monotonic() + service_module.UNTRACKED_SWEEP_S - 5
