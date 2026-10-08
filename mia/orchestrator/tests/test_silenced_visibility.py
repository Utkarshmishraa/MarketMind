"""8 Oct 2026 (live: "F&O notifications were missing completely"): ideas the notification budget keeps out of the inbox
are counted with the rule that kept them out (GET /monitor ``silenced``, read-only), and a withdrawal notice is stamped
in IST like every other event. SIMULATED ideas only; the budget values themselves are the user's setting (untouched)."""
from __future__ import annotations

import copy
from datetime import datetime, timezone

from orchestrator import aiad_validation
from orchestrator.ideas import monitor
from orchestrator.ideas.policy import apply_notification_budget, apply_staged_budget
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_monitor_links import DAY, build, env, make_idea  # noqa: F401 - env is a fixture
from orchestrator.tests.test_staged_alerts import PARAMS


def staged_params(ideas_cap: int) -> dict:
    params = copy.deepcopy(PARAMS)
    params["notifications"]["staged_ideas_per_session"] = ideas_cap   # test-local copy
    params["notifications"]["fno_count_limits"] = True   # the old count limits (rollback path)
    return params


def four_ideas():
    # A 10:00 (shown), B 10:05 same window as A, C 10:20 same sector as A, D 10:35 + E 10:50 after the cap of 2 is used
    ideas = [make_idea(f"i-{s}", f"X26OCT{100 + n}CE", 9100 + n, when) for n, (s, when) in
             enumerate([("A", "10:00"), ("B", "10:05"), ("C", "10:20"), ("D", "10:35"), ("E", "10:50"), ("F", "11:05")])]
    for idea, symbol in zip(ideas, "ABCDEF"):
        idea.symbol = symbol
    return ideas


SECTORS = {"A": "Auto", "B": "Banks", "C": "Auto", "D": "Pharma", "E": "IT", "F": "Metal"}


def test_policy_names_the_rule_that_silenced_each_event_without_changing_the_decision():
    ideas = four_ideas()
    apply_staged_budget(ideas, staged_params(2), SECTORS)
    shown = [i.symbol for i in ideas if i.events[0].event_id not in i.silent_events]
    assert shown == ["A", "D"]   # the same decision as before: cap 2, one per 15-minute window, one per sector
    why = {i.symbol: i.silent_reasons.get(i.events[0].event_id, {}).get("reason") for i in ideas}
    assert why == {"A": None, "B": "window", "C": "sector", "D": None, "E": "session_budget", "F": "session_budget"}
    assert ideas[4].silent_reasons[ideas[4].events[0].event_id]["cap"] == 2


def test_options_per_session_budget_is_named_too():
    params = copy.deepcopy(PARAMS)
    params["notifications"]["options_per_session"] = 1
    params["notifications"]["fno_count_limits"] = True
    ideas = four_ideas()[:2]
    for i in ideas:
        i.family = "SLOW"
    apply_notification_budget(ideas, params)
    assert [i.notify for i in ideas] == [True, False]
    assert ideas[1].silent_reasons["*"] == {"reason": "session_budget", "cap": 1}


def test_monitor_carries_todays_silenced_counts_by_reason_and_segment(env, monkeypatch):  # noqa: F811
    store, _ = env
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    ideas = four_ideas()
    apply_staged_budget(ideas, staged_params(2), SECTORS)
    store.save_ideas(ideas)
    summary = store.notify_summary(DAY)
    assert summary["shown"] == 2 and summary["total"] == 4
    assert summary["by_reason"] == {"window": 1, "sector": 1, "session_budget": 2}
    fno = summary["by_segment"]["FNO"]
    assert fno["shown"] == 2 and fno["silenced"] == 4 and fno["budget_cap"] == 2
    assert fno["budget_full_at"].startswith("2026-10-05T10:50") and fno["budget_full_at"].endswith("+05:30")
    body = build(store, "11:30")
    assert body["silenced"]["total"] == 4 and body["silenced"]["by_segment"]["FNO"]["shown"] == 2
    # read-only: the silenced events never reached the inbox
    assert store.inbox.get(ideas[1].events[0].event_id) is None


def test_silenced_is_none_when_the_store_cannot_say(tmp_path):
    class Bare:
        pass
    assert monitor._silenced(Bare(), DAY) is None


def test_withdrawal_is_stamped_in_ist_not_utc(tmp_path, monkeypatch):
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    store = IdeaStore(tmp_path / "w.sqlite3", "LIVE")
    store.initialize()
    idea = make_idea("i-w", "X26OCT100CE", 9100, "10:00")
    store.save_ideas([idea])
    when = datetime(2026, 10, 5, 7, 21, tzinfo=timezone.utc)   # 12:51 IST
    assert store.withdraw_ideas(["i-w"], "trigger gone", when) == ["i-w"]
    events = store.idea("i-w")["events"]
    withdrawn = [e for e in events if e["type"] == "IDEA_WITHDRAWN"][0]
    assert withdrawn["at"] == "2026-10-05T12:51:00+05:30"
    notice = [i for i in store.inbox.select(statuses=["ALERT_ONLY"], limit=50) if i["title"].startswith("WITHDRAWN")][0]
    assert notice["event_at"] == "2026-10-05T12:51:00+05:30"


# ── user decision 8 Oct 2026: no count limits for F&O (config/ideas.yaml notifications.fno_count_limits: false) ─────

def ten_in_one_window():
    ideas = [make_idea(f"t-{n}", f"X26OCT{100 + n}CE", 9200 + n, f"10:{n:02d}") for n in range(10)]
    for n, idea in enumerate(ideas):
        idea.symbol = f"S{n}"
    return ideas, {f"S{n}": "Auto" for n in range(10)}


def test_committed_config_has_no_fno_count_limits():
    assert PARAMS["notifications"]["fno_count_limits"] is False
    assert PARAMS["notifications"]["staged_ideas_per_session"] == 4   # kept for the rollback path


def test_without_count_limits_ten_staged_fno_ideas_in_one_window_and_sector_all_notify():
    ideas, sectors = ten_in_one_window()
    apply_staged_budget(ideas, PARAMS, sectors)
    assert all(i.events[0].event_id not in i.silent_events for i in ideas)
    params = copy.deepcopy(PARAMS)
    params["notifications"]["options_per_session"] = 1
    slow = four_ideas()
    for i in slow:
        i.family = "SLOW"
    apply_notification_budget(slow, params)
    assert all(i.notify for i in slow)


def test_with_count_limits_on_the_old_behaviour_is_identical():
    ideas, sectors = ten_in_one_window()
    apply_staged_budget(ideas, staged_params(4), sectors)
    assert [i.symbol for i in ideas if i.events[0].event_id not in i.silent_events] == ["S0"]


def test_duplicate_option_dedup_still_applies_without_count_limits():
    from orchestrator.ideas.policy import silence_duplicate_options
    first, second = make_idea("d-1", "X26OCT100CE", 9301, "10:00"), make_idea("d-2", "X26OCT101CE", 9302, "10:30")
    second.family = "OTHER"
    apply_staged_budget([first, second], PARAMS, {"X": "Auto"})
    silence_duplicate_options([first, second])
    assert second.events[0].event_id in second.silent_events
    assert second.silent_reasons[second.events[0].event_id]["reason"] == "duplicate_option"


# ── 8 Oct 2026: outside the session an old quote reads "market closed", not STALE ─────────────────────────────────────

def test_quote_state_market_closed_vs_stale(monkeypatch):
    cfg = {"quote_stale_seconds": 120}
    now = datetime(2026, 10, 5, 11, 14, tzinfo=timezone.utc)   # 16:44 IST
    monkeypatch.setattr(monitor, "_market_open", lambda n, k: False)
    assert monitor._quote_state({"kind": "OPTION"}, 5400, cfg, now, {}) == {"quote_stale": False, "quote_state": "MARKET_CLOSED"}
    monkeypatch.setattr(monitor, "_market_open", lambda n, k: True)
    assert monitor._quote_state({"kind": "OPTION"}, 5400, cfg, now, {}) == {"quote_stale": True, "quote_state": "STALE"}
    assert monitor._quote_state({"kind": "OPTION"}, 3, cfg, now, {}) == {"quote_stale": False, "quote_state": "FRESH"}
    monkeypatch.setattr(monitor, "_market_open", lambda n, k: None)   # unknown session: unchanged (fail visible)
    assert monitor._quote_state({"kind": "OPTION"}, 5400, cfg, now, {})["quote_stale"] is True
    # the Tracker's own quote.state for a personal leg wins
    assert monitor._quote_state({"kind": "OPTION", "quote": {"state": "MARKET_CLOSED"}}, 5400, cfg, now, {})["quote_state"] == "MARKET_CLOSED"


def test_contract_check_keeps_the_last_valid_result_with_its_time(tmp_path):
    from datetime import date as _date
    from orchestrator import contract_validity as cv
    store = IdeaStore(tmp_path / "c.sqlite3", "LIVE")
    store.initialize()   # registers the memory (the conftest fixture clears it after the test)
    day = _date(2026, 10, 5)
    c = {"tradingsymbol": "NIFTY26O1325100CE", "instrument_token": 9100, "expiry": "2026-10-13"}
    other = {"tradingsymbol": "NIFTY26O1325200CE", "instrument_token": 9200, "expiry": "2026-10-13"}
    rows = [{"instrument_token": 9100, "tradingsymbol": "NIFTY26O1325100CE"}]
    assert cv.contract_check(c, rows, day)["state"] == "VALID"
    kept = cv.contract_check(c, None, day)     # restart: the in-memory catalogue is empty
    assert kept["state"] == "VALID" and kept["kept"] is True and kept["reason"].startswith("verified ")
    assert cv.contract_check(other, None, day)["state"] == "UNVERIFIED"   # never checked successfully today
    assert cv.contract_check(c, None, _date(2026, 10, 6))["state"] == "UNVERIFIED"   # another session: not carried over
    cv.set_memory(None)
    assert cv.contract_check(c, None, day)["state"] == "UNVERIFIED"   # no memory = the old behaviour exactly


# ── alert-flow audit 9 Oct 2026: the duplicate-option owner is the first NOTIFIED ENTRY, never a notice ─────────────

def _notice_only(idea_id: str, when: str, kind: str = "APPROACHING"):
    from orchestrator.tests.test_monitor_links import at, contract
    from orchestrator.ideas.lifecycle import Idea
    idea = Idea(idea_id=idea_id, kind="OPTION", symbol="X", side="BUY", family="STAGED_BREAKOUT", horizon="OPTION",
                entry=0.0, entry_at=at(when), stop=0.0, targets=[], reasons=["SIMULATED"], opened_session=DAY,
                contract=contract("X26OCT100CE", 9401), status=kind)
    idea.emit(kind, at(when), 100.0, level=101.0, spot=100.0)
    return idea


def test_an_approaching_notice_never_silences_a_real_entry_of_another_family():
    from orchestrator.ideas.policy import silence_duplicate_options
    notice = _notice_only("a-1", "09:40")                       # staged APPROACHING, the break never came
    entry = make_idea("o-1", "X26OCT110CE", 9402, "10:00")
    entry.family = "INTRADAY_BREAKOUT"
    apply_staged_budget([notice, entry], PARAMS, {"X": "Auto"})
    silence_duplicate_options([notice, entry])
    assert not entry.silent_events                               # old rule: silenced as duplicate_option of the notice
    assert not notice.silent_events                              # the notice itself is not taken back either


def test_a_duplicate_keeps_the_notice_it_showed_before_the_owner_entry_and_loses_only_later_events():
    from orchestrator.ideas.policy import silence_duplicate_options
    from orchestrator.tests.test_monitor_links import at
    staged = _notice_only("s-1", "09:45", "WATCHLIST")
    staged.emit("IDEA", at("10:20"), 10.0, horizon="OPTION", stop=8.0, targets=[11.0, 12.0, 13.0], reasons=["SIMULATED"],
                underlying_invalidation=None, score=None, condition="above", cycle=1)
    other = make_idea("o-2", "X26OCT110CE", 9403, "10:00")
    other.family = "INTRADAY_BREAKOUT"
    silence_duplicate_options([staged, other])
    watch, idea = staged.events
    assert watch.event_id not in staged.silent_events           # shown at 09:45, before the owner's 10:00 entry
    assert idea.event_id in staged.silent_events                 # the 10:20 entry duplicates the 10:00 one
    assert staged.silent_reasons[idea.event_id]["owner"] == "o-2"
    assert not other.silent_events


def test_an_idea_whose_entry_was_kept_out_never_owns_the_duplicate_slot():
    from orchestrator.ideas.policy import silence_duplicate_options
    first, second = make_idea("k-1", "X26OCT100CE", 9404, "10:00"), make_idea("k-2", "X26OCT101CE", 9405, "10:30")
    second.family = "OTHER"
    first.silent_events.add(first.events[0].event_id)            # e.g. levels / budget kept it out of the inbox
    silence_duplicate_options([first, second])
    assert not second.silent_events
