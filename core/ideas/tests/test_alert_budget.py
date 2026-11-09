"""R-090 alert load control (ideas/alert_budget.py, config/alerts.yaml): tiering, grouping, the opening quiet
window, flood detection and the /monitor fields. Presentation only. Everything is SIMULATED: no Kite, no orders."""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
import yaml

from ideas import alert_budget as ab
from ideas.tests.test_monitor_links import DAY, at, build, env  # noqa: F401
from ideas.tests.test_t254_desk import inbox_row

CONFIG = Path(ab.__file__).resolve().parent.parent / "config"
CFG = ab.load_config()


def _quiet_cfg(minutes: float = 15, tmp: Path | None = None) -> dict:
    """T-874: the live config has NO opening quiet window (the owner's 'first 15 minutes' rule is removed); the window
    mechanics are tested on an explicit fixture window (alerts.yaml opening_quiet.minutes, the one source: T-2122)."""
    import tempfile
    raw = yaml.safe_load((CONFIG / "alerts.yaml").read_text(encoding="utf-8"))
    raw["opening_quiet"]["minutes"] = minutes
    folder = Path(tmp or tempfile.mkdtemp())
    path = folder / "alerts.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return ab.load_config(path, risk={"idea_gate": {"market_open_ist": "CM_CAS.open"}})


# the anchor CM_CAS.open resolves on the fixture DAY (a regular session), never on the real day: on a special session
# (Muhurat Sun 8 Nov 2026 opens 14:20) the real day gave another open
from ideas import clock as clk  # noqa: E402
with clk.use(clk.ManualClock(at("08:00"))):
    QUIET = _quiet_cfg()


def alert(event_type, hm="10:00", *, position_id="p1", category="PERSONAL_TRADE", symbol="NIFTY", sec=0, eid=None):
    when = at(hm) + timedelta(seconds=sec)
    return {"event_id": eid or f"{event_type}-{hm}-{sec}-{position_id}", "category": category, "status": "ALERT_ONLY",
            "event_at": when.isoformat(), "event_type": event_type, "position_id": position_id, "symbol": symbol,
            "tradingsymbol": f"{symbol}26OCT100CE"}


# ── config ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_t874_live_config_has_no_opening_quiet_window_and_a_risk_value_still_drives_it():
    raw = yaml.safe_load((CONFIG / "alerts.yaml").read_text(encoding="utf-8"))
    assert raw["opening_quiet"]["minutes"] == 0 and CFG["opening_quiet_minutes"] == 0   # T-874: owner rule removed
    assert ab.quiet_window(DAY, CFG) is None
    assert QUIET["opening_quiet_minutes"] == 15                                           # the alerts.yaml value
    assert ab.quiet_window(DAY, QUIET)[0].strftime("%H:%M") == "09:15"                   # CM_CAS.open anchor


def test_defaults_match_the_documented_policy():
    assert (CFG["sound_min_gap_seconds"], CFG["queue_visible_max"], CFG["green_max"], CFG["amber_max"],
            CFG["flood_threshold"], CFG["window_minutes"]) == (60, 15, 3, 10, 10, 10)   # visible 15: user 9 Oct 2026
    assert CFG["tab_title_counts"] == "critical" and CFG["count_tiers"] == {"critical", "action"}


@pytest.mark.parametrize("edit,message", [
    (lambda c: c["tiers"]["action"].update(events=["STOP_HIT"]), "both critical and action"),
    (lambda c: c["tiers"]["critical"].update(events=[]), "must not be empty"),
    (lambda c: c["load"].update(green_max=11), "green_max < amber_max"),
    (lambda c: c["load"].update(flood_threshold=5), "green_max < amber_max"),
    (lambda c: c["sound"].update(min_gap_seconds=-1), "out of range"),
    (lambda c: c["queue"].update(visible_max=0), "out of range"),
    (lambda c: c["queue"].update(visible_max=2.5), "out of range"),
    (lambda c: c["sound"].update(tab_title_counts="all"), "critical"),
    (lambda c: c["load"].update(count_tiers=["bogus"]), "subset"),
    (lambda c: c["opening_quiet"].update(minutes="soon"), "quiet minutes"),
    (lambda c: c.pop("load"), "incomplete"),
    # T-905 / SSOT-04: a retired type may not also be a live tier (LIMIT_STOP_ADVISED was both); the list is required
    (lambda c: c["retired"]["events"].append("STOP_TO_COST"), "retired event types in a live tier"),
    (lambda c: c.pop("retired"), "retired.events must be a list"),
])
def test_config_validation_rejects(tmp_path, edit, message):
    raw = yaml.safe_load((CONFIG / "alerts.yaml").read_text(encoding="utf-8"))
    edit(raw)
    path = tmp_path / "alerts.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ab.AlertConfigError, match=message):
        ab.load_config(path)


def test_missing_minutes_is_an_error_and_zero_disables_the_window(tmp_path):
    """T-2122: a null alerts.yaml value no longer falls back to risk.yaml (its null window is deleted): it is an error."""
    with pytest.raises(ab.AlertConfigError, match="quiet minutes"):
        _quiet_cfg(None, tmp_path)
    cfg = ab.load_config(risk={"session_rules": {"opening_session_no_trade_minutes": 15}})   # ignored now
    assert ab.quiet_window(DAY, cfg) is None and not ab.in_quiet_window(at("09:20"), cfg)


# ── tiering ──────────────────────────────────────────────────────────────────────────────────────────────────────

CRITICAL_TYPES = ["STOP_HIT", "TRAILING_STOP_HIT"]   # T-890: LIMIT_LOSS_EXIT / DAILY_LIMIT_REACHED retired (see INFO_TYPES)
ACTION_TYPES = ["TARGET_1_HIT", "TARGET_2_HIT", "TARGET_3_HIT", "TARGET_HIT", "TARGET_REACHED", "TRAIL_MOVED",
                "STOP_TRAILED", "STOP_TO_COST", "STOP_NEAR"]   # T-905: LIMIT_STOP_ADVISED is retired (see INFO_TYPES)
INFO_TYPES = ["PERSONAL_OPENED", "PERSONAL_CLOSED", "IDEA", "NEW_IDEA", "ACTIVATED", "WATCHLIST", "APPROACHING",
              "IDEA_EXPIRED", "INVALIDATED", "SOMETHING_NEW", "", None,
              # T-890 (owner 16 Oct: no personal rules): stored personal-limit events are history -> INFO
              "LIMIT_LOSS_EXIT", "DAILY_LIMIT_REACHED", "DAILY_BUDGET_USED", "DAILY_BUDGET_LOW",
              "LIMIT_STOP_ADVISED"]   # T-905: retired (R-083), in alerts.yaml retired.events, no longer an action tier


@pytest.mark.parametrize("event_type", CRITICAL_TYPES)
def test_critical_events_on_a_held_position(event_type):
    assert ab.tier_of(alert(event_type), CFG) == ab.CRITICAL
    assert ab.tier_of(alert(event_type, position_id=None, category="TRADE"), CFG) == ab.CRITICAL


@pytest.mark.parametrize("event_type", ACTION_TYPES)
def test_action_events_on_a_held_position(event_type):
    assert ab.tier_of(alert(event_type), CFG) == ab.ACTION


def _idea_exit(kind: str, idea_id: str = "7269744a", symbol: str = "IDFCFIRSTB26NOV77CE") -> dict:
    return {"event_id": f"{kind}-{idea_id}", "category": "OPTION_IDEA", "status": "INFO_ONLY",
            "event_at": at("15:15").isoformat(), "event_type": kind, "position_id": None, "idea_id": idea_id,
            "symbol": "IDFCFIRSTB", "tradingsymbol": symbol}


def _open_row(pid: str, symbol: str = "IDFCFIRSTB26NOV77CE", hint=None, status="OPEN") -> dict:
    return {"key": pid, "position_id": pid, "tradingsymbol": symbol, "exchange": "NFO", "status": status,
            "closing": status != "OPEN", "link": None, "hint": hint}


@pytest.mark.parametrize("kind", ["TIME_EXIT", "EXPIRY_EXIT", "STOP_HIT", "TRAILING_STOP_HIT"])
def test_t2927_an_idea_exit_on_a_contract_you_hold_unlinked_is_critical(kind):
    """T-2927 / T-2944 (live 5 Nov 15:15, IDFCFIRSTB NOV 77 CE, 9275 qty): two alerted ideas on the exact contract left
    the position unlinked, so the idea's TIME_EXIT was INFO (no sound, no banner)."""
    exit_alert = _idea_exit(kind)
    assert ab.tier_of(exit_alert, CFG) == ab.INFO   # the old answer: not held
    hint = {"idea_ids": ["7269744a", "7ec220b9"], "note": "not linked: 2 alerted ideas on this exact contract"}
    assert ab.mark_held_contracts([exit_alert], [_open_row("pos-idfc", hint=hint)], CFG) == 1
    assert exit_alert["position_id"] == "pos-idfc" and exit_alert["held_contract"] is True
    assert ab.tier_of(exit_alert, CFG) == ab.CRITICAL


def test_t2927_the_contract_match_picks_the_row_naming_the_idea_and_never_drops_the_alert():
    exit_alert = _idea_exit("TIME_EXIT")
    rows = [_open_row("other"), _open_row("named", hint={"idea_ids": ["7269744a"]})]
    ab.mark_held_contracts([exit_alert], rows, CFG)
    assert exit_alert["position_id"] == "named"
    lone = _idea_exit("TIME_EXIT")
    ab.mark_held_contracts([lone], [_open_row("only")], CFG)   # no hint names it: picked by contract alone
    assert lone["position_id"] == "only"


def test_t2927_no_raise_for_another_contract_a_closed_row_or_a_non_exit_kind():
    alerts = [_idea_exit("TIME_EXIT", symbol="IDFCFIRSTB26NOV78CE"), _idea_exit("TARGET_1_HIT"), _idea_exit("IDEA_EXPIRED")]
    assert ab.mark_held_contracts(alerts, [_open_row("p")], CFG) == 0
    closed = _idea_exit("TIME_EXIT")
    assert ab.mark_held_contracts([closed], [_open_row("p", status="CLOSED")], CFG) == 0
    assert ab.tier_of(closed, CFG) == ab.INFO and closed["position_id"] is None
    assert ab.mark_held_contracts([_idea_exit("TIME_EXIT")], None, CFG) == 0
    other = {**_open_row("linked"), "link": {"idea_id": "another-idea"}}   # follows its own idea's plan and alerts
    assert ab.mark_held_contracts([_idea_exit("TIME_EXIT")], [other], CFG) == 0


@pytest.mark.parametrize("event_type", ["TARGET_4_HIT", "TARGET_5_HIT", "TARGET_12_HIT"])
def test_t2921_extended_target_hits_are_action_like_t1_to_t3(event_type):
    """T-2921: the target extension (trades/target_extension.py) emits TARGET_4_HIT and up; alerts.yaml lists T1-T3,
    so a held trade's extended target hit was filed INFO (collapsed, no badge)."""
    assert ab.tier_of(alert(event_type), CFG) == ab.ACTION
    assert ab.tier_of(alert("TARGET_0_HIT"), CFG) == ab.INFO
    from ideas.alerts.kinds import spec_kind_of
    assert spec_kind_of(event_type) == "target_reached"


@pytest.mark.parametrize("event_type", INFO_TYPES)
def test_everything_else_and_unknown_types_are_info(event_type):
    assert ab.tier_of(alert(event_type), CFG) == ab.INFO


@pytest.mark.parametrize("event_type", CRITICAL_TYPES + ACTION_TYPES)
def test_lifecycle_of_an_idea_you_did_not_approve_is_info(event_type):
    """Critical / action apply to positions you hold only (your own money)."""
    assert ab.tier_of(alert(event_type, position_id=None, category="OPTION_IDEA"), CFG) == ab.INFO


def test_every_event_type_the_trade_tracker_emits_is_classified():
    """The Tracker personal event types (trades/personal_*.py, split into small modules by T-3271) each land in a
    deliberate tier."""
    source = "\n".join(p.read_text(encoding="utf-8") for p in sorted((CONFIG.parent / "trades").glob("personal_*.py")))
    emitted = ["STOP_HIT", "STOP_NEAR", "TARGET_1_HIT", "TRAIL_MOVED", "PERSONAL_OPENED", "PERSONAL_CLOSED"]
    assert all(t in source for t in emitted)
    # T-905: the retired types (stored rows only) come from the one list, config/alerts.yaml retired.events
    from shared.contracts.alert_types import retired_alert_types
    retired = retired_alert_types()
    assert {"DAILY_LIMIT_REACHED", "LIMIT_STOP_ADVISED", "LIMIT_LOSS_EXIT"} <= retired
    types = emitted + sorted(retired)
    tiers = {t: ab.tier_of(alert(t), CFG) for t in types}
    assert all(tiers[t] == ab.INFO for t in retired), tiers
    assert tiers["STOP_HIT"] == ab.CRITICAL
    assert tiers["DAILY_LIMIT_REACHED"] == tiers["LIMIT_LOSS_EXIT"] == ab.INFO   # T-890: retired personal limits
    assert tiers["PERSONAL_OPENED"] == tiers["PERSONAL_CLOSED"] == ab.INFO
    assert tiers["TARGET_1_HIT"] == tiers["TRAIL_MOVED"] == tiers["STOP_NEAR"] == ab.ACTION


def test_is_alert_row():
    entry = {"category": "OPTION_IDEA", "status": "PENDING_APPROVAL", "event_type": "IDEA"}
    assert not ab.is_alert_row(entry, CFG)                                           # approval queue, not an alert
    assert not ab.is_alert_row({**entry, "event_type": "WATCHLIST", "category": "WATCHLIST"}, CFG)
    assert not ab.is_alert_row({**entry, "category": "INDEX_PLAN", "event_type": "INDEX_PLAN"}, CFG)
    assert ab.is_alert_row({**entry, "event_type": "TARGET_1_HIT"}, CFG)             # lifecycle notice of an idea
    assert ab.is_alert_row({"category": "PERSONAL_TRADE", "status": "ALERT_ONLY", "event_type": "PERSONAL_OPENED"}, CFG)


# ── grouping ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_action_repeats_group_by_symbol_and_type_inside_the_window_only():
    window = int(CFG["group_window_seconds"])
    rows = [alert("TRAIL_MOVED", "10:00", sec=0, eid="a"), alert("TRAIL_MOVED", "10:00", sec=window - 1, eid="b"),
            alert("TRAIL_MOVED", "10:00", sec=2 * window, eid="late"),               # > window after the previous one
            alert("TRAIL_MOVED", "10:00", sec=1, position_id="p2", eid="other-position"),
            alert("STOP_NEAR", "10:00", sec=2, eid="other-type")]
    groups = ab.group_alerts(rows, CFG)
    assert sorted(g["count"] for g in groups) == [1, 1, 1, 2]
    assert sorted(i for g in groups for i in g["ids"]) == sorted(r["event_id"] for r in rows)   # nothing dropped


def test_critical_is_never_grouped():
    rows = [alert("STOP_HIT", "10:00", sec=s, eid=f"s{s}") for s in (0, 5, 10)]
    groups = ab.group_alerts(rows, CFG)
    assert [g["count"] for g in groups] == [1, 1, 1] and {g["tier"] for g in groups} == {ab.CRITICAL}


def test_groups_are_newest_first():
    groups = ab.group_alerts([alert("STOP_NEAR", "10:00", eid="a"), alert("TRAIL_MOVED", "10:30", eid="b")], CFG)
    assert [g["ids"][0] for g in groups] == ["b", "a"]


# ── opening quiet window edges (risk.yaml value) ─────────────────────────────────────────────────────────────────

def test_quiet_window_edges_use_the_risk_value(tmp_path):
    minutes = QUIET["opening_quiet_minutes"]
    opens = ab.quiet_window(DAY, QUIET)[0]
    assert not ab.in_quiet_window(opens - timedelta(seconds=1), QUIET)                 # before the open
    assert ab.in_quiet_window(opens, QUIET)                                            # the open itself is quiet
    assert ab.in_quiet_window(opens + timedelta(minutes=minutes) - timedelta(seconds=1), QUIET)
    assert not ab.in_quiet_window(opens + timedelta(minutes=minutes), QUIET)           # ends exclusive
    assert not ab.in_quiet_window(None, QUIET) and not ab.in_quiet_window("not a time", QUIET)
    with clk.use(clk.ManualClock(at("08:00"))):   # the fixture DAY, not the real day
        longer = _quiet_cfg(30, tmp_path)
    assert ab.in_quiet_window(at("09:44"), longer) and not ab.in_quiet_window(at("09:45"), longer)


def test_public_policy_carries_absolute_quiet_bounds():
    policy = ab.public_policy(QUIET, at("09:20"))
    assert policy["quiet_from"].startswith("2026-10-05T09:15:00+05:30")
    assert policy["quiet_until"].startswith("2026-10-05T09:30:00+05:30")
    assert policy["sound_min_gap_seconds"] == 60 and policy["queue_visible_max"] == 15


# ── load statistics and flood detection ──────────────────────────────────────────────────────────────────────────

def burst(n, hm="11:00", event_type="TRAIL_MOVED", step=1):
    return [alert(event_type, hm, sec=i * step, position_id=f"p{i}", eid=f"b{i}") for i in range(n)]


@pytest.mark.parametrize("n,level,flood", [(0, "green", False), (3, "green", False), (4, "amber", False),
                                           (10, "amber", False), (11, "red", True), (60, "red", True)])
def test_level_and_flood_edges(n, level, flood):
    stats = ab.compute_stats(burst(n), at("11:01"), CFG)
    assert (stats["current_window"], stats["level"], stats["flood"]) == (n, level, flood)


def test_window_is_trailing_open_at_the_old_end_and_flood_ends_when_the_rate_falls():
    rows = burst(11, "11:00", step=1)
    assert ab.compute_stats(rows, at("11:09"), CFG)["flood"] is True
    # the first event (11:00:00) is exactly 10 minutes old at 11:10:00 -> out of the window: 10 left -> not a flood
    assert ab.compute_stats(rows, at("11:10"), CFG)["current_window"] == 10
    assert ab.compute_stats(rows, at("11:10"), CFG)["flood"] is False
    assert ab.compute_stats(rows, at("11:30"), CFG)["current_window"] == 0
    assert ab.compute_stats(rows, at("11:30"), CFG)["peak_window"] == 11             # the peak stays for the day


def test_info_is_not_counted_and_other_days_are_ignored():
    rows = burst(40, event_type="PERSONAL_OPENED") + [alert("STOP_HIT", "11:00", eid="s")]
    yesterday = alert("STOP_HIT", "11:00", eid="old")
    yesterday["event_at"] = (at("11:00") - timedelta(days=1)).isoformat()
    stats = ab.compute_stats(rows + [yesterday], at("11:05"), CFG)
    assert stats["by_tier"] == {"critical": 1, "action": 0, "info": 40} and stats["total"] == 41
    assert stats["current_window"] == 1 and stats["flood"] is False


def test_peak_window_slides_and_flood_minutes_are_counted():
    rows = burst(12, "10:00", step=10) + burst(2, "13:00")
    stats = ab.compute_stats(rows, at("14:00"), CFG)
    assert stats["peak_window"] == 12 and stats["current_window"] == 0
    times = sorted(ab.parse_time(r["event_at"]) for r in rows)
    assert 8 <= ab.flood_minutes(times, CFG) <= 11                                   # 12 events in 2 minutes, held 10
    assert ab.flood_minutes([], CFG) == 0 and ab.flood_minutes(times[-2:], CFG) == 0


def test_by_hour_buckets_in_ist():
    rows = [alert("STOP_HIT", "09:45", eid="a"), alert("TRAIL_MOVED", "09:50", eid="b"),
            alert("PERSONAL_OPENED", "10:05", eid="c")]
    assert ab.by_hour(rows, DAY, CFG) == {"09:00": {"critical": 1, "action": 1, "info": 0},
                                          "10:00": {"critical": 0, "action": 0, "info": 1}}


# ── /monitor ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_monitor_returns_policy_stats_and_tiers(env):
    store, tracker = env
    inbox_row(store, "stop", "11:30", "STOP_HIT", payload={"position_id": "px"})
    inbox_row(store, "target", "11:31", "TARGET_1_HIT")
    inbox_row(store, "idea", "11:32", "IDEA")
    store.inbox.accept(event_id="own-stop", source="TRACKER", category="PERSONAL_TRADE", title="Stop",
                       message="SIMULATED", symbol="X", event_at=at("11:33").isoformat(),
                       payload={"event_type": "STOP_HIT", "position_id": "p9"}, status="ALERT_ONLY")
    body = build(store, "11:40")
    assert body["alerts_policy"]["enabled"] is True and body["alerts_policy"]["queue_visible_max"] == 15
    tiers = {a["event_id"]: a["tier"] for a in body["alerts"]}
    assert tiers["own-stop"] == "critical"
    assert tiers["stop"] == "critical" and tiers["target"] == "info"                 # a position_id makes it held
    stats = body["alert_stats"]
    assert stats["by_tier"]["critical"] == 2 and stats["flood"] is False and stats["level"] == "green"
    assert tiers["idea"] == "action"                                                 # T-3092: every new idea notifies


def test_monitor_survives_an_invalid_alerts_config(env, monkeypatch):
    store, tracker = env
    inbox_row(store, "stop", "11:30", "STOP_HIT", payload={"position_id": "px"})

    def broken(*args, **kwargs):
        raise ab.AlertConfigError("boom")
    monkeypatch.setattr(ab, "load_config", broken)
    body = build(store, "11:40")
    assert body["alerts_policy"] == {"enabled": False, "error": "boom"} and body["alert_stats"] is None
    assert [a["event_id"] for a in body["alerts"]] == ["stop"] and "tier" not in body["alerts"][0]   # nothing hidden


def test_monitor_flood_flag_after_a_burst(env):
    store, tracker = env
    for i in range(14):
        store.inbox.accept(event_id=f"t{i}", source="TRACKER", category="PERSONAL_TRADE", title="Trail",
                           message="SIMULATED", symbol="X", event_at=(at("11:30") + timedelta(seconds=i)).isoformat(),
                           payload={"event_type": "TRAIL_MOVED", "position_id": f"p{i}"}, status="ALERT_ONLY")
    body = build(store, "11:35")
    assert body["alert_stats"]["flood"] is True and body["alert_stats"]["current_window"] == 14
    assert len(body["alerts"]) <= 30                                                 # feed size unchanged
