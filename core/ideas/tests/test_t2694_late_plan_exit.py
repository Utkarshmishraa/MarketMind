"""T-2694 (live 2 Nov 2026): the 15:15 flat-by-close TIME_EXIT missed 5 ideas still ACTIVE at 16:20 while 32 others
closed at 15:15. The untracked sweep (ended_untracked_ideas, run every 15 min, off-market and through the after-close
chain) closes an ACTIVE paper trial idea past its plan exit with a labelled late TIME_EXIT at the plan exit. Options-lane
ideas end only through their own stored levels, never through this sweep (owner 8 Nov 2026)."""
from datetime import date, datetime, timedelta

from ideas.ideas import paper_trials
from ideas.ideas.lifecycle import PLAN_EXIT_REASON, TRACKING_ENDED, Idea
from ideas.ideas.messages import render
from shared.contracts.ideas_params import load_params
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.untracked import PLAN_EXIT_LATE_REASON, ended_untracked_ideas
from ideas.ideas.store import IdeaStore

TRIAL = sorted(paper_trials.FAMILIES)[0]
DAY = date(2026, 11, 2)
PARAMS = load_params()
TOKEN = 991


def _at(hh, mm, day=DAY):
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def _active(idea_id, entry=20.0, family=TRIAL):
    idea = Idea(idea_id=idea_id, kind="OPTION", symbol="ABCAPITAL", side="BUY", family=family,
                horizon="OPTION", entry=entry, entry_at=_at(11, 5), stop=entry * 0.8, targets=[entry * 1.3, entry * 1.6],
                reasons=[], opened_session=DAY, status="ACTIVE",
                contract={"label": "ABCAPITAL 385 CE", "tradingsymbol": "ABCAPITAL26NOV385CE", "instrument_token": TOKEN})
    idea.emit("ACTIVATED", _at(11, 5), entry, stop=idea.stop, targets=list(idea.targets))
    return idea


def _bars(_row):
    """1-minute premium bars 11:00-15:39: the bar 15:14-15:15 is the last that ends by the plan exit (close 23.4)."""
    out, t = [], _at(11, 0)
    while t < _at(15, 40):
        close = 23.4 if t == _at(15, 14) else 22.0
        out.append(Bar(t, 22.0, 22.5, 21.5, close, 100))
        t += timedelta(minutes=1)
    return out, 1


def _store(tmp_path):
    store = IdeaStore(tmp_path / "ideas.sqlite3", "REPLAY")
    store.initialize()
    return store


def test_a_trial_idea_past_its_plan_exit_gets_the_late_time_exit_and_a_lane_idea_never_does(tmp_path):
    store = _store(tmp_path)
    store.save_ideas([_active("plain"), _active("lane", family="STAGED_BREAKOUT")], detected_at=_at(11, 6))
    assert ended_untracked_ideas(store, _at(15, 50), params=PARAMS, premium_bars=_bars) == []   # exit window open
    ended = {i.idea_id: i for i in ended_untracked_ideas(store, _at(16, 20), params=PARAMS, premium_bars=_bars)}
    assert set(ended) == {"plain"}                         # an options-lane idea walks its own stored levels
    idea = ended["plain"]
    last = idea.events[-1]
    assert idea.status == "CLOSED" and last.type == "TIME_EXIT"
    assert last.at == _at(15, 15) and last.price == 23.4
    assert last.detail["reason"] == PLAN_EXIT_REASON
    assert last.detail["late_close"]["reason"] == PLAN_EXIT_LATE_REASON
    assert "Plan exit" in render(idea, last)   # the card renders; the late label is in the event detail
    store.save_ideas([idea], detected_at=_at(16, 20), live_session=DAY)
    rows = {r["idea_id"]: r for r in store.ideas(limit=20, events="full")}
    assert rows["plain"]["status"] == "CLOSED" and rows["plain"]["events"][-1]["type"] == "TIME_EXIT"
    assert rows["lane"]["status"] == "ACTIVE"
    assert ended_untracked_ideas(store, _at(16, 35), params=PARAMS, premium_bars=_bars) == []


def test_no_premium_bar_held_ends_tracking_at_the_plan_exit_without_a_price(tmp_path):
    store = _store(tmp_path)
    store.save_ideas([_active("plain")], detected_at=_at(11, 6))
    [idea] = ended_untracked_ideas(store, _at(16, 20), params=PARAMS, premium_bars=lambda row: ([], 1))
    last = idea.events[-1]
    assert idea.status == "CLOSED" and last.type == TRACKING_ENDED and last.price is None
    assert last.at == _at(15, 15) and "late_close" in last.detail


def test_carry_plan_keeps_the_old_sweep(tmp_path):
    store = _store(tmp_path)
    store.save_ideas([_active("plain")], detected_at=_at(11, 6))
    carry = {**PARAMS, "plan_exit": {**PARAMS["plan_exit"], "flat_by_close": False}}
    assert ended_untracked_ideas(store, _at(16, 20), params=carry, premium_bars=_bars) == []
