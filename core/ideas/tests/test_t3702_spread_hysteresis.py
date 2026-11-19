"""T-3702 (live 16 Nov 2026, PAGEIND NOV 31000 PE): after its alert was sent at 14:11 the spread sat at the 2 % limit and
the lifecycle flapped: No longer takeable (spread 2.2 %), then Ready again at 14:14, 14:16, 14:21 and 14:28, five sounds,
and the card read "Was ready at 14:28" (17 minutes late). Hysteresis on the spread of a SENT alert (alerts.yaml lifecycle,
the one place): No longer takeable for the spread alone only after spread_exit_passes passes in a row over the limit, and
Ready again only once the spread is spread_ready_margin of the limit under it (2 % -> 1.8 %); the row's line names the
first alert time and the latest change. T-3687: a sent alert confirming again stays in Act. Fixed instants (ideas.clock
pinned), SIMULATED quotes, a real ideas store. Each test fails on the code before T-3702."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from ideas import desk_view
from ideas import desk_view_words
from ideas.alerts import lifecycle, service
from ideas.clock import IST
from ideas.ideas import desk_action, monitor_cards
from ideas.ideas.option_lane import check, fire, record
from ideas.ideas.store import IdeaStore
from shared.contracts.option_contract import Contract

DAY = date(2026, 11, 16)
SESSION = DAY.isoformat()
CLOSE = datetime(2026, 11, 16, 10, 1, tzinfo=IST)
CFG = {"confirm_passes": 2, "confirm_seconds": 10.0, "confirm_lane": True, "spread_exit_passes": 2,
       "spread_ready_margin": 0.1, "error": None}
SBIN = Contract("SBIN26NOV800CE", 7777, "SBIN", date(2026, 11, 24), 800.0, "CE", 750, 0.05, "NFO")
IDEA = record.stable_id("option_lane", "idea", "t-sbin-ce-1001")
LIMITS = {"max_spread_pct": 2.0, "min_volume_lots": 100.0, "min_oi_lots": 250.0}


def at(hhmmss: str) -> datetime:
    h, m, s = (int(x) for x in hhmmss.split(":"))
    return datetime(2026, 11, 16, h, m, s, tzinfo=IST)


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


@pytest.fixture(autouse=True)
def lifecycle_cfg(monkeypatch):
    monkeypatch.setattr(service, "lifecycle_config", lambda: CFG)
    monkeypatch.setattr(lifecycle, "load", lambda path=None: CFG)


def _lane_alert(store) -> str:
    trigger = fire.Trigger("t-sbin-ce-1001", "SBIN", "CE", "MY_EMA_9_20_30_BREAKOUT", fire.MY_STRATEGY, None, CLOSE,
                           805.0, 790.0, "No edge")
    verdict = check.Verdict(True, None, True, "Alert sent", {"ask": 10.0, "oi_lots": 2300, "half_spread_pct": 0.3})
    d = record.Decision(trigger, record.ALERTED, "Alert sent", CLOSE + timedelta(seconds=8), 0.1, contract=SBIN,
                        verdict=verdict, entry=10.0, stop=8.0, targets=(13.0,), window_end=at("11:00:00"))
    return record.record(store, d)["event_id"]


def _row(store, event_id: str, spread: float, now: datetime, ltp: float = 10.2) -> dict:
    """The Desk's queue row with this pass's judged quote (liquidity.build_quote's fields): THIN over the 2 % limit."""
    item = store.inbox.get(event_id)
    thin = spread > LIMITS["max_spread_pct"]
    item.update(liquidity={"verdict": "THIN" if thin else "OK", "bid": ltp - 0.1, "ask": ltp + 0.1, "ltp": ltp,
                           "spread_pct": spread, "limits": dict(LIMITS), "volume_lots": 900.0, "oi_lots": 2300.0,
                           "reasons": [f"spread {spread:g}% above maximum 2%"] if thin else [],
                           "as_of": (now - timedelta(seconds=1)).isoformat(), "source": "KITE"},
                risk_gate={"checks": [{"name": "premium_chase", "status": "PASS", "reason": "within 20 %"}]})
    return item


def _pass(store, event_id: str, spread: float, now: datetime, ltp: float = 10.2) -> dict:
    seen: list = []
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("ideas.clock.now", lambda tz=None: now)
        desk_action.stamp({"items": [_row(store, event_id, spread, now, ltp)]}, {}, seen=seen)
        with store.connect() as conn:
            return service.lifecycle_in(conn, seen, now)


def _alerts(store) -> list[dict]:
    with store.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT alert_id FROM alerts ORDER BY first_fired_at")]


def _track(store) -> dict:
    with store.connect() as conn:
        return service.tracks(conn, SESSION)[IDEA]


def _sent(store) -> str:
    ev = _lane_alert(store)
    _pass(store, ev, 1.5, at("10:02:00"))
    assert _pass(store, ev, 1.5, at("10:02:12")) == {"READY": 1}
    return ev


def test_one_pass_over_the_spread_limit_does_not_end_a_sent_alert_two_in_a_row_do(store):
    ev = _sent(store)
    assert _pass(store, ev, 2.2, at("10:02:40")) == {}, "old code: No longer takeable on one pass at 2.2 %"
    assert _track(store)["state"] == lifecycle.READY
    assert _pass(store, ev, 1.9, at("10:03:10")) == {}, "back under the limit: the count restarts"
    assert _pass(store, ev, 2.2, at("10:03:40")) == {}
    assert _pass(store, ev, 2.3, at("10:04:10")) == {"NO_LONGER_TAKEABLE": 1}
    track = _track(store)
    assert track["state"] == lifecycle.NO_LONGER_TAKEABLE and track["group"] == lifecycle.SPREAD
    assert track["words"] == "Alert sent 10:02; spread 2.3% at 10:04"


def test_ready_again_only_once_the_spread_is_clearly_under_the_limit_so_the_limit_never_flaps(store):
    ev = _sent(store)
    _pass(store, ev, 2.2, at("10:02:40"))
    assert _pass(store, ev, 2.2, at("10:03:10")) == {"NO_LONGER_TAKEABLE": 1}
    # 1.9 % passes the Desk's own check (under 2 %) but is within 10 % of the limit: no new episode, no sound
    assert _pass(store, ev, 1.9, at("10:03:40")) == {}
    assert _pass(store, ev, 1.9, at("10:04:10")) == {}, "old code: Ready again (a second sound) at the limit"
    assert len(_alerts(store)) == 1
    assert _pass(store, ev, 1.8, at("10:04:40")) == {}                  # 1.8 % = 2 % less 10 %: confirming starts
    # held on two passes: ready again, linked; T-4054: an update on the contract's one alert, no second sound
    assert _pass(store, ev, 1.7, at("10:05:10")) == {"READY": 1, "JOINED_CONTRACT": 1}
    assert len(_alerts(store)) == 1


def test_the_flapping_session_sounds_once_and_the_line_names_the_first_alert(store):
    """The 16 Nov PAGEIND pattern on 30-second passes: spread 2.2 / 1.95 / 2.1 / 1.9 around the 2 % limit."""
    ev = _sent(store)
    for k, spread in enumerate([2.2, 1.95, 2.1, 1.9, 2.2, 2.05, 1.95, 2.2, 2.1, 1.9, 1.95, 2.0]):
        _pass(store, ev, spread, at("10:02:40") + timedelta(seconds=30 * k))
    assert len(_alerts(store)) == 1, "old code: one alert per Ready again"
    # a sent alert ending for another reason names its FIRST send, never a later episode's time
    _pass(store, ev, 1.7, at("10:09:00"))
    _pass(store, ev, 1.7, at("10:09:30"))
    assert len(_alerts(store)) == 1, "T-4054: ready again is an update on the contract's one alert"
    assert _pass(store, ev, 1.7, at("10:10:00"), ltp=7.5) == {"NO_LONGER_TAKEABLE": 1}   # through the stop 8.0
    assert _track(store)["words"].startswith("Was ready at 10:02. No longer takeable since 10:10: Premium"), \
        "old code: 'Was ready at 10:09' (the second episode's send)"


def test_any_other_failing_check_still_ends_a_sent_alert_at_once(store):
    ev = _sent(store)
    assert _pass(store, ev, 1.5, at("10:02:40"), ltp=7.5) == {"NO_LONGER_TAKEABLE": 1}


def test_a_sent_alert_confirming_again_stays_in_act_with_its_first_alert_time(store, monkeypatch):
    # T-3687: desk_action.stamp judges the entry window on ideas.clock; pinned to the pass time, never the wall clock
    monkeypatch.setattr(desk_action.clk, "now", lambda tz=None: at("10:05:05"))
    ev = _sent(store)
    _pass(store, ev, 2.2, at("10:02:40"))
    _pass(store, ev, 2.2, at("10:03:10"))
    item = _row(store, ev, 2.2, at("10:03:40"))
    desk_action.stamp({"items": [item]}, {})
    monitor_cards._stamp_lifecycle(store, {"items": [item]}, SESSION)
    row = desk_view.idea_row(item, "items")
    assert (row["status"], row["band"]) == ("No longer takeable", desk_view_words.ACT)
    assert row["why"] == "Alert sent 10:02; spread 2.2% at 10:03"
    assert _pass(store, ev, 1.7, at("10:05:00")) == {}                  # takeable again, not yet confirmed
    item = _row(store, ev, 1.7, at("10:05:05"))
    desk_action.stamp({"items": [item]}, {})
    monitor_cards._stamp_lifecycle(store, {"items": [item]}, SESSION)
    row = desk_view.idea_row(item, "items")
    assert (row["status"], row["band"]) == ("Confirming again", desk_view_words.ACT), "old code: Confirming, in Watch"
    assert row["why"].startswith("Confirming again. Alert sent 10:02")


def test_the_hysteresis_lives_in_the_one_lifecycle_block(monkeypatch):
    monkeypatch.undo()   # the real config file
    cfg = lifecycle.load()
    assert cfg["error"] is None
    assert (cfg["spread_exit_passes"], cfg["spread_ready_margin"]) == (2, 0.1)
    bad = {"lifecycle": {"confirm_passes": 2, "confirm_seconds": 10, "confirm_lane": True, "spread_exit_passes": 0,
                         "spread_ready_margin": 0.1}}
    with pytest.raises(lifecycle.LifecycleConfigError):
        lifecycle.parse(bad)
