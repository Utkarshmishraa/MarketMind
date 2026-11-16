"""T-502 (desk 7 Oct #5, with D-24): server-side alert policy.

* An ACTIVATED idea's STOP_HIT (premium stop or underlying invalidation) is a visible ACTION alert even when the user
  does not hold the idea (it used to be INFO: collapsed, no badge).
* TIME_EXIT / EXPIRY_EXIT on a held position are CRITICAL (they used to be INFO); a core idea the user entered (an
  ENTERED idea <-> position link at the event time) is a held position, so the idea's own exits tier CRITICAL.

Severity / visibility only: nothing is sent anywhere. Every row is SIMULATED; no Kite, no orders."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from ideas import alert_budget as ab
from ideas import alert_history
from ideas.tests.test_monitor_links import approve, at, build, env, make_idea, position  # noqa: F401
from ideas.tests.test_t254_desk import contract, inbox_row

CONFIG = Path(ab.__file__).resolve().parent.parent / "config"
CFG = ab.load_config()


def idea_alert(event_type, *, category="OPTION_IDEA", idea_id="i1", hm="11:00", **extra):
    return {"event_id": f"{event_type}-{idea_id}-{hm}", "category": category, "status": "PENDING_APPROVAL",
            "event_at": at(hm).isoformat(), "event_type": event_type, "position_id": None, "idea_id": idea_id,
            "symbol": "X", **extra}


def held_alert(event_type, *, category="PERSONAL_TRADE", position_id="p1"):
    return {"event_id": f"{event_type}-{position_id}", "category": category, "status": "ALERT_ONLY",
            "event_at": at("11:00").isoformat(), "event_type": event_type, "position_id": position_id, "symbol": "X"}


def link(idea_id="i1", entered="10:30", closed=None, link_id="L1"):
    return {"link_id": link_id, "idea_id": idea_id, "entered_at": at(entered).isoformat() if entered else None,
            "closed_at": at(closed).isoformat() if closed else None}


# ── config ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_config_carries_the_t502_policy():
    assert {"TIME_EXIT", "EXPIRY_EXIT", "STOP_HIT"} <= CFG["critical_events"]
    assert CFG["idea_action_events"] == {"STOP_HIT"}
    assert CFG["idea_categories"] == {"OPTION_IDEA", "STOCK_IDEA"}


@pytest.mark.parametrize("edit,message", [
    (lambda c: c["tiers"]["idea_action"].update(events=[]), "must not be empty"),
    (lambda c: c["tiers"]["idea_action"].update(categories=[]), "must not be empty"),
    (lambda c: c["tiers"]["idea_action"].update(categories=["TRADE"]), "overlap held"),
    (lambda c: c["tiers"].pop("idea_action"), "incomplete"),
])
def test_invalid_idea_action_block_turns_the_load_control_off(tmp_path, edit, message):
    """An invalid block raises AlertConfigError: the monitor then shows every alert untiered (never hides one)."""
    raw = yaml.safe_load((CONFIG / "alerts.yaml").read_text(encoding="utf-8"))
    edit(raw)
    path = tmp_path / "alerts.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ab.AlertConfigError, match=message):
        ab.load_config(path)


# ── activated idea, not held ─────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("category", ["OPTION_IDEA", "STOCK_IDEA"])
def test_activated_idea_stop_hit_is_a_visible_action_while_you_track_it(category):
    """AT-8 (T-1042): ACTION while you track the idea (approved: waiting for your buy, or bought); INFO when you did
    not take it, the same tier as its target hit."""
    assert ab.tier_of(idea_alert("STOP_HIT", category=category, tracked_link_id="L1"), CFG) == ab.ACTION
    assert ab.tier_of(idea_alert("STOP_HIT", category=category), CFG) == ab.INFO
    assert ab.tier_of(idea_alert("TARGET_1_HIT", category=category), CFG) == ab.INFO


def test_underlying_invalidation_is_the_same_action():
    """The invalidation is a STOP_HIT with reason UNDERLYING_INVALIDATION (ideas/lifecycle.py manage_exits)."""
    assert ab.tier_of(idea_alert("STOP_HIT", detail={"reason": "UNDERLYING_INVALIDATION"}, tracked_link_id="L1"), CFG) == ab.ACTION


def test_t1042_a_waiting_or_entered_link_marks_the_idea_tracked():
    alerts = [idea_alert("STOP_HIT", idea_id="w"), idea_alert("STOP_HIT", idea_id="n"), idea_alert("STOP_HIT", idea_id="s")]
    ab.mark_held_ideas(alerts, [{"idea_id": "w", "link_id": "Lw", "state": "WAITING_ENTRY"},
                                {"idea_id": "s", "link_id": "Ls", "state": "SKIPPED"}])
    assert [a.get("tracked_link_id") for a in alerts] == ["Lw", None, None]
    assert [ab.tier_of(a, CFG) for a in alerts] == [ab.ACTION, ab.INFO, ab.INFO]


@pytest.mark.parametrize("event_type", ["TIME_EXIT", "EXPIRY_EXIT", "TARGET_1_HIT", "STOP_TRAILED", "TRAILING_STOP_HIT",
                                        "IDEA_EXPIRED", "IDEA_CANCELLED", ""])   # T-3092: IDEA and ACTIVATED alert
def test_other_lifecycle_of_an_idea_you_do_not_hold_stays_info(event_type):
    assert ab.tier_of(idea_alert(event_type), CFG) == ab.INFO


@pytest.mark.parametrize("alert", [
    idea_alert("STOP_HIT", idea_id=None),                 # not about an idea
    idea_alert("STOP_HIT", category="WATCHLIST"),          # a watch, not an activated idea
    idea_alert("STOP_HIT", category="INDEX_PLAN"),
])
def test_stop_hit_outside_an_idea_row_is_not_promoted(alert):
    assert ab.tier_of(alert, CFG) == ab.INFO


# ── held exits ───────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("event_type", ["TIME_EXIT", "EXPIRY_EXIT"])
def test_held_time_and_expiry_exits_are_critical(event_type):
    assert ab.tier_of(held_alert(event_type), CFG) == ab.CRITICAL
    assert ab.tier_of(held_alert(event_type, category="TRADE", position_id=None), CFG) == ab.CRITICAL
    assert ab.tier_of(held_alert(event_type, category="OPTION_IDEA"), CFG) == ab.CRITICAL   # position_id = held


@pytest.mark.parametrize("event_type", ["TIME_EXIT", "EXPIRY_EXIT", "STOP_HIT"])
def test_an_entered_idea_is_held_so_its_exits_are_critical(event_type):
    alert = idea_alert(event_type)
    ab.mark_held_ideas([alert], [link()])
    assert alert["held_link_id"] == "L1" and ab.tier_of(alert, CFG) == ab.CRITICAL


@pytest.mark.parametrize("links,held", [
    ([link(entered=None)], False),                       # approved, never entered (WAITING_ENTRY / SKIPPED / LAPSED)
    ([link(closed="10:59")], False),                     # the user had exited before the idea's time exit
    ([link(closed="11:00")], True),                      # closed at the same moment: still held at the event
    ([link(closed="12:00")], True),
    ([link()], True),                                    # ENTERED, still open
    ([link(idea_id="other")], False),                    # another idea's link
    ([link(entered=None, link_id="L0"), link(link_id="L2")], True),
])
def test_mark_held_ideas_uses_the_link_state_at_the_event_time(links, held):
    alert = idea_alert("TIME_EXIT")
    ab.mark_held_ideas([alert], links)
    assert bool(alert.get("held_link_id")) is held
    assert ab.tier_of(alert, CFG) == (ab.CRITICAL if held else ab.INFO)


def test_held_idea_exits_count_in_the_load_and_are_never_grouped():
    rows = [idea_alert("TIME_EXIT", hm="11:00"), idea_alert("TIME_EXIT", hm="11:01")]
    for row in rows:
        row["event_id"] += "-x"
    ab.mark_held_ideas(rows, [link()])
    assert [g["count"] for g in ab.group_alerts(rows, CFG)] == [1, 1]
    stats = ab.compute_stats(rows, at("11:05"), CFG)
    assert stats["by_tier"]["critical"] == 2 and stats["current_window"] == 2


# ── /monitor and the alert history ───────────────────────────────────────────────────────────────────────────────

def _entered(store, tracker, idea_id="a", symbol="X26OCT100CE"):
    approve(store, make_idea(idea_id, symbol, 1), "10:05")
    tracker.items = [position("p1", symbol, "10:20")]
    body = build(store, "10:21")
    assert body["active"][0]["link"]["idea_id"] == idea_id     # the fill is linked: the idea is held


def test_monitor_tiers_held_idea_exit_critical_and_unheld_stop_action(env):
    store, tracker = env
    _entered(store, tracker)
    inbox_row(store, "held-time", "11:00", "TIME_EXIT", payload={"idea_id": "a"})
    inbox_row(store, "free-stop", "11:01", "STOP_HIT")                       # an activated idea nobody holds or tracks
    inbox_row(store, "free-time", "11:02", "TIME_EXIT")
    body = build(store, "11:05")
    tiers = {a["event_id"]: a["tier"] for a in body["alerts"]}
    # AT-8 (T-1042): an idea nobody took: its stop hit is INFO like its other lifecycle notes
    assert tiers["held-time"] == "critical" and tiers["free-stop"] == "info" and tiers["free-time"] == "info"
    assert body["alert_stats"]["by_tier"]["critical"] >= 1


def test_t2927_an_idea_exit_on_a_contract_you_hold_unlinked_is_critical_on_that_position(env):
    """T-2927 / T-2944 (live 5 Nov 15:15, IDFCFIRSTB NOV 77 CE): the position was not linked (two alerted ideas on the
    contract), so the idea's TIME_EXIT reached the Desk INFO, with no position: no sound, no banner."""
    store, tracker = env
    tracker.items = [position("p9", "X26OCT100CE", "10:20")]     # bought, never linked to any idea
    inbox_row(store, "exit-1", "15:15", "TIME_EXIT")
    inbox_row(store, "exit-2", "15:15", "TIME_EXIT", payload={"contract": contract("Z26OCT100CE", 3)})   # not held
    body = build(store, "15:16")
    alerts = {a["event_id"]: a for a in body["alerts"]}
    assert (alerts["exit-1"]["tier"], alerts["exit-1"]["position_id"]) == ("critical", "p9")
    assert alerts["exit-1"]["held_contract"] is True
    assert alerts["exit-2"]["tier"] == "info" and not alerts["exit-2"].get("position_id")


def test_a_held_idea_exit_is_not_pushed_off_the_feed_by_unheld_notices(env):
    """The feed keeps alerts_feed_size rows of held positions and as many of the rest; an entered idea is held."""
    store, tracker = env
    _entered(store, tracker)
    inbox_row(store, "held-time", "11:00", "TIME_EXIT", payload={"idea_id": "a"})
    for i in range(40):                                                       # feed size is 30 (ideas.yaml)
        inbox_row(store, f"notice{i}", "11:10", "STOP_TRAILED")
    body = build(store, "11:30")
    held = [a for a in body["alerts"] if a["event_id"] == "held-time"]
    assert held and held[0]["tier"] == "critical"


def test_alert_history_records_the_held_idea_exit_as_critical(env):
    store, tracker = env
    _entered(store, tracker)
    inbox_row(store, "held-time", "11:00", "TIME_EXIT", payload={"idea_id": "a"})
    inbox_row(store, "free-stop", "11:01", "STOP_HIT")
    rows = {a["event_id"]: a["tier"] for a in alert_history.default_source(store)(at("11:00").date().isoformat())}
    assert rows["held-time"] == "critical" and rows["free-stop"] == "info"   # AT-8: not tracked

