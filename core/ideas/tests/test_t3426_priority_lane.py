"""T-3426 (owner 13 Nov 2026 00:00): (1) an alert of a setup that is switched ON and whose grade is an edge (PROVEN or SMALL EDGE,
read through the one grade function) takes the ONE priority path of T-3310: first in its Desk band with "Priority · backtest edge",
stamped ``priority`` on its alert so it always rings. Nothing is blocked (D-013): an alert without priority still alerts. (2) every
live setup has an owner on / off switch (strategy.<FAMILY>): OFF at any time, ON only outside the change freeze (the owner's rule
of 12 Nov 18:45 for scenario switches), recorded with who / when / the value it replaced, owner-only through the route; the
Backtest page's list of setups and research rules comes in a stable order (priority, grade, name).

Fails on the old code: no backtest_edge rule (priority came only from the paper list), no strategy.<FAMILY> switch (KeyError / 404),
my_strategies.load read the file only, and no switch_list. SIMULATED rows, fixed clock (ideas.clock.ManualClock), temp SQLite, the
real setups file; no Kite, no orders."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import shared.session
from ideas import backtest_view, backtest_view_parts as parts, clock as clk, desk_view, runtime_switches
from ideas.ideas import my_strategies as my, priority_list
from ideas.storage import Repository
from ideas.tests.test_t3266_desk_view import idea, monitor_result
from shared.observability.service_token import LOOPBACK_WRITE_HEADER

IST = shared.session.IST
DAY = date(2026, 11, 18)   # a Wednesday of the verified calendar (asserted in test_mvp_029_runtime_switch)
SMALL = {"grade": "SMALL EDGE", "label": "Small edge: 120 trades, +0.21 R after costs", "forward": "Going forward: 4 trades."}
PROVEN = {"grade": "PROVEN", "label": "Proven: 400 trades, t 6.1", "forward": ""}
NONE = {"grade": "NO EDGE", "label": "No edge yet: 80 trades", "forward": ""}


def _at(hours: int, minutes: int) -> datetime:
    return datetime(DAY.year, DAY.month, DAY.day, hours, minutes, tzinfo=IST)


def _in_session() -> datetime:
    start = datetime.strptime(shared.session.change_freeze(_at(12, 0))["start"], "%H:%M").time()
    return _at(start.hour, start.minute) + timedelta(minutes=30)


def _after_close() -> datetime:
    end = datetime.strptime(shared.session.change_freeze(_at(12, 0))["end"], "%H:%M").time()
    return _at(end.hour, end.minute) + timedelta(minutes=30)


@pytest.fixture
def repo(tmp_path):
    from ideas.ideas.persistence_migrations import ensure_persistence_schema
    r = Repository(tmp_path / "s.sqlite3")
    ensure_persistence_schema(r.database_path)
    runtime_switches.bind(r)
    yield r
    runtime_switches.bind(None)


def _family() -> str:
    return my.parse_file().strategies[0].family


# ── (1) the priority lane ───────────────────────────────────────────────────────────────────────────────────────────────

def test_the_rule_needs_an_edge_grade_and_the_switch_on():
    entry = priority_list.backtest_edge(True, SMALL)
    assert entry == {"label": "Priority · backtest edge", "grade": "SMALL EDGE",
                     "evidence": "Small edge: 120 trades, +0.21 R after costs Going forward: 4 trades."}
    assert priority_list.backtest_edge(True, PROVEN)["grade"] == "PROVEN"
    assert priority_list.backtest_edge(False, PROVEN) is None     # switched off: no priority
    assert priority_list.backtest_edge(True, NONE) is None        # no edge: no priority
    assert priority_list.backtest_edge(True, None) is None        # not graded: no priority


def test_listed_setups_follow_grade_switch_and_the_file_flag():
    s = lambda fam, on: SimpleNamespace(family=fam, enabled=on, watchlist=frozenset({fam}), universe="index", direction=1,   # noqa: E731
                                        config={"hold": {"horizon": "same_day"}})
    settings = SimpleNamespace(enabled=True, strategies=(s("MY_A", True), s("MY_B", False), s("MY_C", True), s("MY_D", True)))
    grades = {"MY_A": SMALL, "MY_B": PROVEN, "MY_C": NONE}
    assert set(priority_list.backtest_listed(settings, grades)) == {"MY_A"}
    assert priority_list.backtest_listed(SimpleNamespace(enabled=False, strategies=settings.strategies), grades) == {}


def test_current_is_one_list_and_a_paper_entry_wins(tmp_path):
    edge = {"MY_A": priority_list.backtest_edge(True, SMALL), "MY_B": priority_list.backtest_edge(True, PROVEN)}
    assert priority_list.current("2026-11-18", tmp_path, backtest=edge) == edge   # no paper list: the edge setups alone
    import json
    paper = {"schema": priority_list.SCHEMA, "session": "2026-11-17", "valid_until": "2026-11-19",
             "listed": [{"family": "MY_B", "label": "Priority: proven on paper", "evidence": "paper record"}]}
    (tmp_path / priority_list.FILE_NAME).write_text(json.dumps(paper), encoding="utf-8")
    got = priority_list.current("2026-11-18", tmp_path, backtest=edge)
    assert got["MY_A"]["label"] == "Priority · backtest edge" and got["MY_B"]["label"] == "Priority: proven on paper"


def _with_family(item: dict, family: str) -> dict:
    item["payload"]["family"] = family
    return item


def test_an_edge_setup_switched_on_is_first_on_the_desk_with_its_chip_and_others_still_show():
    queue = {"items": [_with_family(idea("O1", "NIFTY", "10:05"), "STAGED_BREAKOUT"),
                       _with_family(idea("S1", "RELIANCE", "10:05", kind="EQUITY"), "MY_A")],   # T-3825: same change time, so the rank below breaks the tie (newest change is first otherwise)
             "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": [], "why_none": {"text": ""}}
    on = {"MY_A": priority_list.backtest_edge(True, SMALL)}
    act = lambda body: [r["key"] for r in body["rows"] if r["band"] == "act" and r["kind"] == "idea"]  # noqa: E731
    first = desk_view.build(monitor_result(queue=queue), {"version": "m1"}, priority=on)
    assert act(first) == ["idea:S1", "idea:O1"]                      # the other alert is still there (D-013)
    s1 = next(r for r in first["rows"] if r["key"] == "idea:S1")
    assert s1["chips"][0]["text"] == "Priority · backtest edge" and s1["priority"]["label"] == "Priority · backtest edge"
    off = {"MY_A": e} if (e := priority_list.backtest_edge(False, SMALL)) else {}
    assert act(desk_view.build(monitor_result(queue=queue), {"version": "m1"}, priority=off)) == ["idea:O1", "idea:S1"]


def test_an_edge_setups_alert_is_stamped_priority_and_ranks_first():
    from ideas import alert_budget
    from ideas.ideas import desk_action
    flow = alert_budget.load_config()["idea_flow"]
    mine, other = _with_family(idea("S1", "RELIANCE", "10:20"), "MY_A"), _with_family(idea("O1", "NIFTY", "10:05"), "STAGED_BREAKOUT")
    alerts = [{"event_type": "IDEA", "idea_id": "I-S1", "tradingsymbol": "RELIANCE26N1025300CE"},
              {"event_type": "READY_TO_TAKE", "idea_id": "I-O1", "tradingsymbol": "NIFTY26N1025300CE"}]
    desk_action.stamp_idea_flow(alerts, {"items": [mine, other]}, {}, flow, {"MY_A": priority_list.backtest_edge(True, PROVEN)})
    assert alerts[0]["priority"]["label"] == "Priority · backtest edge" and "priority" not in alerts[1]
    assert alerts[0]["rank"] > alerts[1]["rank"]


# ── (2) the switches ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_off_in_session_works_is_recorded_and_the_live_pass_reads_it(repo):
    family = _family()
    name = runtime_switches.STRATEGY_PREFIX + family
    assert my.load().by_family(family).enabled is True
    with clk.use(clk.ManualClock(_in_session())):
        row = runtime_switches.set_switch(repo, name, "off", "owner on this PC")
    assert (row["value"], row["previous"], row["set_by"], row["kind"]) == (False, True, "owner on this PC", "strategy")
    assert row["set_at"].startswith(DAY.isoformat())
    assert my.load().by_family(family).enabled is False                   # no alert from it, so no priority
    assert family not in {s.family for s in my.load().live()}
    assert my.parse_file().by_family(family).enabled is True              # the setups file is untouched


def test_on_in_session_is_refused_with_the_reason_and_allowed_after(repo):
    family = _family()
    name = runtime_switches.STRATEGY_PREFIX + family
    with clk.use(clk.ManualClock(_after_close())):
        runtime_switches.set_switch(repo, name, "off", "owner on this PC")
    with clk.use(clk.ManualClock(_in_session())):
        with pytest.raises(runtime_switches.SwitchRefused) as refused:
            runtime_switches.set_switch(repo, name, "on", "owner on this PC")
    assert "A strategy can be switched on only outside market hours" in str(refused.value)
    assert my.load().by_family(family).enabled is False
    with clk.use(clk.ManualClock(_after_close())):
        row = runtime_switches.set_switch(repo, name, "on", "owner on this PC")
    assert row["value"] is True and row["previous"] is False and my.load().by_family(family).enabled is True


def test_the_route_is_owner_only_and_says_the_refusal(repo):
    name = runtime_switches.STRATEGY_PREFIX + _family()
    app = FastAPI()
    app.include_router(runtime_switches.build_router(repo))
    with clk.use(clk.ManualClock(_in_session())), TestClient(app) as client:
        client.headers.pop(LOOPBACK_WRITE_HEADER)                           # a viewer: no owner marker from the web proxy
        viewer = client.post(f"/api/ideas/ui-prefs/switches/{name}", json={"value": False})
        assert viewer.status_code == 403
        refused = client.post(f"/api/ideas/ui-prefs/switches/{name}", json={"value": True}, headers={LOOPBACK_WRITE_HEADER: "1"})
        assert refused.status_code == 409 and "only outside market hours" in refused.json()["detail"]
        assert client.post(f"/api/ideas/ui-prefs/switches/{name}", json={"value": False},
                           headers={LOOPBACK_WRITE_HEADER: "1"}).status_code == 200
    with pytest.raises(KeyError):
        runtime_switches.set_switch(repo, runtime_switches.STRATEGY_PREFIX + "MY_NOPE", "off", "owner on this PC")


def test_the_backtest_rows_carry_the_switch_and_priority_now(repo):
    family = _family()
    rows = [{"family": family, "name": "A", "enabled": True, "grade": "NO EDGE", "nightly": my.nightly_of(family, _library({family: "SMALL EDGE"})),
             "forward": None}]
    got = backtest_view.switched(rows, True)[0]
    assert got["priority"]["label"] == "Priority · backtest edge" and got["switch"]["name"] == runtime_switches.STRATEGY_PREFIX + family
    with clk.use(clk.ManualClock(_in_session())):
        runtime_switches.set_switch(repo, runtime_switches.STRATEGY_PREFIX + family, "off", "owner on this PC")
    got = backtest_view.switched(rows, True)[0]
    assert (got["enabled"], got["priority"], got["switch"]["value"], got["switch"]["previous"]) == (False, None, False, True)


def test_the_list_order_is_priority_then_grade_then_name_and_stable():
    edge = priority_list.backtest_edge(True, SMALL)
    strategies = [{"family": "MY_Z", "name": "Zeta", "grade": "NO EDGE", "enabled": True, "priority": None, "switch": {}},
                  {"family": "MY_B", "name": "beta", "grade": "SMALL EDGE", "enabled": True, "priority": edge, "switch": {}},
                  {"family": "MY_A", "name": "Alpha", "grade": "SMALL EDGE", "enabled": False, "priority": None, "switch": {}}]
    research = {"state": "OK", "rules": [
        {"name": "MY_Z", "title": "dup of a setup", "state": "OK", "tiers": {}},
        {"name": "CTRL", "title": "control", "state": "CONTROL", "tiers": {}},
        {"name": "FLAG", "title": "Flag pole", "state": "OK", "tiers": {"day": {"tier": "PROVEN", "primary": {}, "forward": {}}}},
        {"name": "CUP", "title": "Cup and handle", "state": "OK", "tiers": {"day": {"tier": "NO EDGE", "primary": {}, "forward": {}}}},
        {"name": "NEW", "title": "Brand new", "state": "WAITING_BUDGET", "tiers": {}}]}
    got = parts.switch_list(strategies, research)
    assert [r["key"] for r in got] == ["MY_B", "FLAG", "MY_A", "CUP", "MY_Z", "NEW"]
    assert parts.switch_list(list(reversed(strategies)), {**research, "rules": list(reversed(research["rules"]))}) == got
    rule = next(r for r in got if r["key"] == "FLAG")
    assert (rule["kind"], rule["switch"], rule["on"]) == ("rule", None, False) and "never raises an alert" in rule["reason"]


# ── committee review 13 Nov 2026, action 1: the library's grade, one priority per bet ─────────────────────────────────────

def _library(tiers: dict[str, str], t: float = 2.5) -> dict:
    """A research library view (backtest.research_rules.view shape) grading each family with its tier."""
    return {"state": "OK", "session": "2026-11-12", "rules": [
        {"name": fam, "state": "OK", "tiers": {"day": {"tier": tier, "primary": {"n": 200, "mean": 0.1, "t": t}, "forward": {}}}, "lines": {}}
        for fam, tier in tiers.items()]}


def _live(*ids: str) -> SimpleNamespace:
    settings = my.parse_file()
    return SimpleNamespace(enabled=True, strategies=tuple(s for s in settings.strategies if s.id in ids))


def test_a_yaml_grade_the_library_does_not_confirm_gives_no_priority():
    settings = _live("banknifty-breakdown-dema-15")
    (s,) = settings.strategies
    assert not hasattr(s, "grade")                                          # T-3588: the setups file types no grade
    grades = priority_list.library_grades(settings, [], _library({s.family: "NO EDGE"}))
    assert grades[s.family]["grade"] == "NO EDGE"
    assert priority_list.backtest_listed(settings, grades) == {}
    unscored = priority_list.library_grades(settings, [], {"state": "OK", "rules": []})   # not in the library: not graded
    assert unscored[s.family]["grade"] == "" and priority_list.backtest_listed(settings, unscored) == {}
    graded = priority_list.library_grades(settings, [], _library({s.family: "SMALL EDGE"}))
    entry = priority_list.backtest_listed(settings, graded)[s.family]
    assert entry["grade"] == "SMALL EDGE" and "research library" in entry["evidence"]


def test_one_priority_entry_per_underlying_side_and_hold():
    settings = _live("late-day-index-calls", "strong-running-trend")
    late, strong = settings.strategies
    assert priority_list.bet_keys(late) & priority_list.bet_keys(strong)   # NIFTY / BANKNIFTY calls held to the next open
    view = _library({late.family: "SMALL EDGE", strong.family: "SMALL EDGE"})
    view["rules"][1]["tiers"]["day"]["primary"]["t"] = 4.4                  # the stronger library t keeps the bet
    listed = priority_list.backtest_listed(settings, priority_list.library_grades(settings, [], view))
    assert list(listed) == [strong.family]
    proven = _library({late.family: "PROVEN", strong.family: "SMALL EDGE"})
    assert list(priority_list.backtest_listed(settings, priority_list.library_grades(settings, [], proven))) == [late.family]
