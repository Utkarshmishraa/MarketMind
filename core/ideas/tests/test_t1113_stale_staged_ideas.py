"""T-1113 / T-1886: the paper trial ideas no live pass advances again end with an honest reason; every other idea (equity,
and the options lane's index and stock ideas, which walk their own stored levels) is never ended here."""
from datetime import date, datetime

from ideas.ideas.lifecycle import TRACKING_ENDED, Idea
from ideas.ideas.series import IST
from ideas.ideas.simulate import session_close_at
from ideas.ideas.store import IdeaStore
from ideas.ideas.untracked import UNTRACKED_SWEEP_S, ended_untracked_ideas

TRIAL = "TRIAL_NIFTY_ORB60"


def idea(idea_id, opened, status, family=TRIAL):
    entry_at = datetime.combine(opened, datetime.min.time(), IST).replace(hour=10)
    return Idea(idea_id=idea_id, kind="OPTION", symbol="NIFTY", side="BUY", family=family,
                horizon="OPTION", entry=0.0, entry_at=entry_at, stop=0.0, targets=[], reasons=[],
                opened_session=opened, status=status,
                contract={"label": "NIFTY OCT 25000 CE", "tradingsymbol": "NIFTY26OCT25000CE"})


def stored(tmp_path, ideas, now):
    store = IdeaStore(tmp_path / "ideas.sqlite3", "REPLAY")
    store.initialize()
    store.save_ideas(ideas, detected_at=now)
    return store


def test_previous_session_untriggered_trial_ideas_expire_at_their_close(tmp_path):
    friday = date(2026, 10, 16)
    monday = date(2026, 10, 19)
    now = datetime(2026, 10, 19, 9, 20, tzinfo=IST)
    store = stored(tmp_path, [
        idea("old-pending", friday, "PENDING"),
        idea("old-lane-pending", friday, "PENDING", "STAGED_BREAKOUT"),
        idea("old-equity", friday, "PENDING", "BREAKOUT"),
        idea("today-pending", monday, "PENDING"),
    ], now)

    assert ended_untracked_ideas(store, datetime(2026, 10, 16, 15, 34, tzinfo=IST)) == []
    expired = ended_untracked_ideas(store, now)
    assert {row.idea_id for row in expired} == {"old-pending"}
    assert all(row.status == "EXPIRED" and row.events[-1].type == "IDEA_EXPIRED" for row in expired)
    assert all(row.events[-1].at == session_close_at(friday) for row in expired)

    store.save_ideas(expired, detected_at=now, live_session=monday)
    rows = {row["idea_id"]: row for row in store.ideas(limit=20, events="full")}
    assert rows["old-pending"]["status"] == "EXPIRED"
    assert rows["old-lane-pending"]["status"] == "PENDING"     # the options lane ends its own ideas
    assert rows["old-equity"]["status"] == "PENDING"
    assert rows["today-pending"]["status"] == "PENDING"
    assert ended_untracked_ideas(store, now) == []


def test_t1886_an_entered_trial_idea_ends_when_a_later_session_starts_and_lane_ideas_are_left_alone(tmp_path):
    sunday = datetime(2026, 10, 25, 11, 0, tzinfo=IST)
    friday = date(2026, 10, 23)
    store = stored(tmp_path, [
        idea("trial-fri", friday, "ACTIVE"),
        idea("trial-15", date(2026, 10, 15), "ACTIVE"),
        idea("lane-index-fri", friday, "ACTIVE", "STAGED_BREAKDOWN"),
        idea("lane-stock-fri", friday, "ACTIVE", "INTRADAY_BREAKOUT"),
        idea("equity-fri", friday, "ACTIVE", "BREAKOUT"),
    ], sunday)

    # Friday after the close (a trading day): Friday's ideas are that session's own, nothing of Friday ends yet
    assert {i.idea_id for i in ended_untracked_ideas(store, datetime(2026, 10, 23, 15, 40, tzinfo=IST))} == {"trial-15"}

    ended = {i.idea_id: i for i in ended_untracked_ideas(store, sunday)}
    assert set(ended) == {"trial-fri", "trial-15"}
    assert all(i.status == "CLOSED" and i.events[-1].type == TRACKING_ENDED and i.events[-1].price is None
               for i in ended.values())
    assert ended["trial-fri"].events[-1].at == session_close_at(friday)

    store.save_ideas(list(ended.values()), detected_at=sunday, live_session=date(2026, 10, 26))
    rows = {row["idea_id"]: row for row in store.ideas(limit=20, events="full")}
    assert rows["trial-fri"]["status"] == "CLOSED"
    assert {rows[k]["status"] for k in ("lane-index-fri", "lane-stock-fri", "equity-fri")} == {"ACTIVE"}
    assert ended_untracked_ideas(store, sunday) == []


def test_t1886_unknown_schedule_ends_no_entered_idea(tmp_path):
    class Unknown:
        def is_trading_day(self, day):
            return None

    sunday = datetime(2026, 10, 25, 11, 0, tzinfo=IST)
    store = stored(tmp_path, [idea("trial-fri", date(2026, 10, 23), "ACTIVE")], sunday)
    assert ended_untracked_ideas(store, sunday, Unknown()) == []


def test_t1886_worker_sweeps_before_the_kite_check_and_at_most_every_interval():
    """Root cause part 2: off-market without a Kite login no pass ran, so nothing ever ended these rows. The worker
    sweep needs no Kite and runs before the credentials check, at most every UNTRACKED_SWEEP_S."""
    import asyncio

    from ideas.ideas import service as service_module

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
    assert svc._sweep_due > service_module.clk.monotonic() + UNTRACKED_SWEEP_S - 5
