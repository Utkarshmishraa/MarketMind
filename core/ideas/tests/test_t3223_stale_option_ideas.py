"""T-3223: option ideas of the old option families still ACTIVE weeks after their plan exit (live 12 Nov 2026: POWERINDIA
INTRADAY_BREAKDOWN 30 Oct, ICICIBANK STAGED_BREAKOUT 29 Oct, NATIONALUM STAGED_BREAKOUT 26 Oct).
Root cause: the old option path's carry follow (T-1887 carry_starts) was deleted with that path (T-3266, 8 Nov); since then
only marked, options-lane, engine-paper and My strategy option ideas walked their stored levels, so a carried option
idea of the old families was walked by nobody. Now every open option idea of an earlier session walks its own stored
levels (IdeaStore.own_levels_open ``before``) and ends by the one lifecycle.
Ideas, prices and times are SIMULATED (fixed clock); no Kite, no network, no orders. The first test fails on the old code
(own_levels_open(before=...) read only stock ideas: the 30 Oct option idea stayed ACTIVE)."""
from __future__ import annotations

from datetime import date

from ideas.ideas import paper_trials
from ideas.ideas.lifecycle import open_idea
from ideas.tests.fake_kite import at_ist
from ideas.tests.test_t1491_own_stored_levels import APOLLO_DAY, CONTRACT, TODAY, _bar, _Pass, _stored
from ideas.tests.test_t2014_side_cap_and_direction import _config, _screen

NEXT_SESSION = date(2026, 11, 2)   # Fri 30 Oct -> Mon 2 Nov


def _carried(family: str = "INTRADAY_BREAKOUT", idea_id: str = "sim-powerindia-pe"):
    """Opened 30 Oct under the carry rules (before T-2348): its last stored event is after that day's plan exit."""
    idea = open_idea(idea_id=idea_id, kind="OPTION", symbol="APOLLOHOSP", side="BUY", family=family,
                     horizon="OPTION", entry=50.0, entry_at=at_ist(APOLLO_DAY, "14:10"), stop=40.0,
                     targets=[60.0, 70.0, 80.0], reasons=["SIMULATED"], opened_session=APOLLO_DAY,
                     contract=dict(CONTRACT))
    idea.targets_hit, idea.stop = 1, 50.0
    idea.emit("TARGET_1_HIT", at_ist(APOLLO_DAY, "15:40"), 60.0, return_pct=20.0, new_stop=50.0, final=False)
    return idea


def test_a_carried_option_idea_of_an_earlier_session_ends_by_its_plan_exit(tmp_path, monkeypatch):
    run = _Pass(tmp_path, monkeypatch, {777: [_bar(NEXT_SESSION, "09:15", 58.0, 59.0, 55.0, 56.0)]})
    _config(monkeypatch)
    idea = _carried()
    run.service.store.save_ideas([idea], verdicts=_screen(idea), detected_at=idea.entry_at, live_session=APOLLO_DAY)

    open_count, _ = run.run()

    assert open_count == 1 and (777, "5m", at_ist(APOLLO_DAY, "09:15")) in run.requests
    row = _stored(run.service.store, idea.idea_id)
    assert row["status"] == "CLOSED"
    ended = row["events"][-1]
    # flat by the plan exit: no bar of 30 Oct after its last event, so the first price after it (lifecycle.plan_exit)
    assert ended["type"] == "TIME_EXIT" and ended["price"] == 58.0
    assert ended["at"].startswith(NEXT_SESSION.isoformat())
    assert run.run() == (0, 0)   # ended: out of the read


def test_todays_option_ideas_and_forward_paper_trials_are_not_walked(tmp_path, monkeypatch):
    run = _Pass(tmp_path, monkeypatch, {})
    _config(monkeypatch)
    store = run.service.store
    today = open_idea(idea_id="sim-today", kind="OPTION", symbol="APOLLOHOSP", side="BUY", family="INTRADAY_BREAKOUT",
                      horizon="OPTION", entry=50.0, entry_at=at_ist(TODAY, "10:00"), stop=40.0, targets=[60.0],
                      reasons=["SIMULATED"], opened_session=TODAY, contract=dict(CONTRACT))
    trial = _carried(family=sorted(paper_trials.FAMILIES)[0], idea_id="sim-trial")
    for one in (today, trial):
        store.save_ideas([one], verdicts=_screen(one), detected_at=one.entry_at, live_session=one.opened_session)
    assert store.own_levels_open(before=TODAY) == []   # today's pass owns today; a trial ends in untracked.py
    old = _carried()
    store.save_ideas([old], verdicts=_screen(old), detected_at=old.entry_at, live_session=APOLLO_DAY)
    assert [r["idea_id"] for r in store.own_levels_open(before=TODAY)] == [old.idea_id]


def test_the_dry_run_names_each_stale_option_idea_and_the_end_the_walk_gives_it(tmp_path, monkeypatch, capsys):
    from ideas.ideas import stale_open_ideas
    from ideas.tests.test_t1491_own_stored_levels import _params
    run = _Pass(tmp_path, monkeypatch, {})
    _config(monkeypatch)
    store = run.service.store
    idea = _carried()
    store.save_ideas([idea], verdicts=_screen(idea), detected_at=idea.entry_at, live_session=APOLLO_DAY)
    before = store.ideas(limit=5, idea_ids=[idea.idea_id], events="full")

    [head, line] = stale_open_ideas.report(store, TODAY, _params())

    assert head.startswith("open ideas of sessions before 2026-11-06 the slow pass will walk: 1 (dry run")
    assert line.startswith("2026-10-30 APOLLOHOSP INTRADAY_BREAKOUT APOLLOHOSP26NOV7000CE last TARGET_1_HIT 30 Oct 15:40")
    assert "plan exit 30 Oct 15:15 passed before its last event" in line and "first price after it" in line
    expired = {**before[0], "contract": {**CONTRACT, "expiry": "2026-11-05"}}
    assert "contract expired" in stale_open_ideas.planned_end(expired, TODAY, _params())
    assert store.ideas(limit=5, idea_ids=[idea.idea_id], events="full") == before   # nothing written
    assert stale_open_ideas.main(["--db", str(store.database_path), "--today", TODAY.isoformat()]) == 0
    assert "APOLLOHOSP26NOV7000CE" in capsys.readouterr().out
