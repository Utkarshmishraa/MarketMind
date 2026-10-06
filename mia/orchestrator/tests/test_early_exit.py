"""T-331 (R-096): early-exit warnings before the stop (pure evaluation, once-per-cause ledger, alert tier, monitor payload).

Every position and bar here is SIMULATED. Thresholds are the uncalibrated defaults of config/early_exit.yaml; these tests
prove the mechanism, not that the thresholds are right (that is the replay study's job)."""
from __future__ import annotations

import json
from datetime import datetime, time, timedelta

import pytest
import yaml

from orchestrator import alert_budget
from orchestrator.ideas import early_exit as ee
from orchestrator.ideas import monitor
from orchestrator.ideas.series import Bar
from orchestrator.tests.test_monitor_links import DAY, at, build, env, position  # noqa: F401

CFG = ee.load_config()


def bar(hm: str, o: float, h: float, l: float, c: float, v: float = 100.0) -> Bar:
    return Bar(at(hm), o, h, l, c, v)


def row(ltp: float, opened: str = "10:00", **extra) -> dict:
    base = {"key": "p1", "position_id": "p1", "name": "X 100 CE (SIMULATED)", "tradingsymbol": "X100CE",
            "status": "OPEN", "avg_price": 10.0, "anchor_entry": 10.0, "stop": 8.0, "current_stop": 8.0,
            "trailing_stop": None, "ltp": ltp, "quantity": 100, "kind": "OPTION", "underlying": "X",
            "instrument_token": 1, "opened_at": at(opened).isoformat(), "alerts": [], "idea": {
                "underlying_invalidation": 24400.0, "contract": {"option_type": "CE"}}}
    base.update(extra)
    return base


def ctx(now: str, **extra) -> dict:
    return {"now": at(now), "cfg": CFG, "raw": {"option_type": "CE"}, "quiet": False, **extra}


def ids(warnings) -> set[str]:
    return {w["id"] for w in warnings}


# ── config ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_config_loads_and_every_cause_has_a_severity():
    assert set(CFG["severity"]) == set(ee.CAUSES) and CFG["enabled"]


@pytest.mark.parametrize("edit,message", [
    (lambda c: c["near_stop"].update(within_pct_of_risk=-1), "out of range"),
    (lambda c: c["momentum_reversal"].update(consecutive_bars=1.5), "out of range"),
    (lambda c: c["severity"].update(MOMENTUM_REVERSAL="urgent"), "severity"),
    (lambda c: c["time_stop"].update(last_exit_ist="late"), "invalid"),
    (lambda c: c.pop("index_alignment"), "incomplete"),
])
def test_invalid_config_is_refused(tmp_path, edit, message):
    raw = yaml.safe_load(ee.CONFIG_PATH.read_text(encoding="utf-8"))
    edit(raw)
    path = tmp_path / "early_exit.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ee.EarlyExitConfigError, match=message):
        ee.load_config(path)


# ── (1) underlying invalidation ────────────────────────────────────────────────────────────────────────────────────

def test_underlying_invalidation_breached_on_a_closed_bar():
    under = [bar("10:05", 24420, 24430, 24380, 24390)]
    found = ee.evaluate(row(9.4), [], ctx("10:15", underlying_bars=under))
    warning = next(w for w in found if w["id"] == ee.UNDERLYING_INVALIDATION)
    assert warning["severity"] == "high" and warning["evidence"]["invalidation"] == 24400.0
    assert warning["r_now"] == -0.3 and warning["r_lost"] == 0.3 and "24,400.00" in warning["reason"]


def test_underlying_above_the_level_or_still_open_does_not_fire():
    assert ee.UNDERLYING_INVALIDATION not in ids(ee.evaluate(
        row(9.4), [], ctx("10:15", underlying_bars=[bar("10:05", 24420, 24450, 24410, 24430)])))
    # the 10:10 bar is still forming at 10:12: ignored (closed bars only)
    assert ee.UNDERLYING_INVALIDATION not in ids(ee.evaluate(
        row(9.4), [], ctx("10:12", underlying_bars=[bar("10:10", 24420, 24430, 24380, 24390)])))


def test_a_put_trade_is_invalidated_above_the_level():
    subject = row(9.4, idea={"underlying_invalidation": 24600.0, "contract": {"option_type": "PE"}})
    up = [bar("10:05", 24580, 24620, 24570, 24610)]
    found = ee.evaluate(subject, [], {**ctx("10:15", underlying_bars=up), "raw": {"option_type": "PE"}})
    assert ee.UNDERLYING_INVALIDATION in ids(found)


def test_missing_level_or_bars_is_reported_not_silently_ignored():
    _, skipped = ee.evaluate_detailed(row(9.4, idea=None), [], ctx("10:15"))
    assert "level" in skipped[ee.UNDERLYING_INVALIDATION] or "direction" in skipped[ee.UNDERLYING_INVALIDATION]
    assert ee.VWAP_EMA in skipped and ee.MOMENTUM in skipped and ee.INDEX_AGAINST in skipped


# ── (2) VWAP / EMA reclaimed against ───────────────────────────────────────────────────────────────────────────────

RISING = [bar("09:55", 9.9, 10.1, 9.9, 10.0), bar("10:00", 10.0, 10.5, 10.0, 10.4), bar("10:05", 10.4, 10.7, 10.4, 10.6),
          bar("10:10", 10.6, 10.6, 10.4, 10.5)]


def test_close_back_through_vwap_and_ema_against_the_trade_after_entry():
    bars = RISING + [bar("10:15", 10.5, 10.5, 9.5, 9.6)]
    found = ee.evaluate(row(9.6), bars, ctx("10:20"))
    warning = next(w for w in found if w["id"] == ee.VWAP_EMA)
    assert {level["level"] for level in warning["evidence"]["levels"]} == {"VWAP", "EMA20"}
    assert warning["evidence"]["close"] == 9.6 and "back below" in warning["reason"]


def test_no_warning_while_the_close_stays_on_the_right_side():
    assert ee.VWAP_EMA not in ids(ee.evaluate(row(10.5), RISING, ctx("10:15")))


def test_a_bar_that_was_already_below_before_entry_is_not_back_through():
    bars = [bar("09:50", 10.0, 10.0, 9.4, 9.5), bar("09:55", 9.5, 9.6, 9.3, 9.4), bar("10:00", 9.4, 9.5, 9.3, 9.4),
            bar("10:05", 9.4, 9.5, 9.2, 9.3)]
    assert ee.VWAP_EMA not in ids(ee.evaluate(row(9.3), bars, ctx("10:10")))


# ── (3) momentum reversal ──────────────────────────────────────────────────────────────────────────────────────────

def flat(hm: str, volume: float = 100.0) -> Bar:
    return bar(hm, 10.4, 10.5, 10.3, 10.4, volume)


def momentum_bars(second_volume: float = 200.0, second_range: float = 0.6) -> list[Bar]:
    pre = [flat(t) for t in ("09:40", "09:45", "09:50", "09:55", "10:00")]
    return pre + [bar("10:05", 10.5, 10.55, 10.15, 10.2, 150.0),
                  bar("10:10", 10.2, 10.2, 10.2 - second_range + 0.0, 9.7, second_volume)]


def test_two_adverse_expanding_bars_on_above_average_volume():
    found = ee.evaluate(row(9.7), momentum_bars(), ctx("10:15"))
    warning = next(w for w in found if w["id"] == ee.MOMENTUM)
    assert len(warning["evidence"]["bars"]) == 2 and warning["evidence"]["average_volume"] == 100.0


@pytest.mark.parametrize("bars", [momentum_bars(second_volume=90.0), momentum_bars(second_range=0.2)])
def test_momentum_needs_both_volume_and_expanding_range(bars):
    assert ee.MOMENTUM not in ids(ee.evaluate(row(9.7), bars, ctx("10:15")))


def test_momentum_without_volume_history_is_not_evaluated():
    bars = [bar("10:00", 10.4, 10.5, 10.3, 10.4), bar("10:05", 10.5, 10.55, 10.15, 10.2), bar("10:10", 10.2, 10.2, 9.6, 9.7)]
    found, skipped = ee.evaluate_detailed(row(9.7), bars, ctx("10:15"))
    assert ee.MOMENTUM not in ids(found) and "volume" in skipped[ee.MOMENTUM]


# ── (4) the index turns against ────────────────────────────────────────────────────────────────────────────────────

def index_bars(turn: bool = True) -> list[Bar]:
    out = [bar(t, 24500, 24520, 24490, 24510, 1000) for t in ("09:45", "09:50", "09:55")]
    out += [bar("10:00", 24510, 24512, 24490, 24500, 1000)]
    if turn:
        out += [bar("10:05", 24480, 24485, 24440, 24450, 1000), bar("10:10", 24450, 24455, 24420, 24430, 1000)]
    return out


def test_index_with_the_trade_at_entry_then_two_closes_against():
    found = ee.evaluate(row(9.7), [], ctx("10:15", index_bars=index_bars()))
    warning = next(w for w in found if w["id"] == ee.INDEX_AGAINST)
    assert warning["evidence"]["bars_against"] == 2 and warning["evidence"]["index_close"] == 24430


def test_index_that_never_turned_does_not_fire():
    assert ee.INDEX_AGAINST not in ids(ee.evaluate(row(10.2), [], ctx("10:15", index_bars=index_bars(turn=False))))


def test_index_already_against_at_entry_is_not_a_flip():
    against = [bar(t, 24500, 24510, 24480, 24490 - i * 5, 1000) for i, t in enumerate(("09:45", "09:50", "09:55"))]
    against += [bar("10:00", 24470, 24475, 24440, 24445, 1000), bar("10:05", 24440, 24440, 24400, 24410, 1000),
                bar("10:10", 24410, 24415, 24380, 24390, 1000)]
    assert ee.INDEX_AGAINST not in ids(ee.evaluate(row(9.7), [], ctx("10:15", index_bars=against)))


# ── (5) time stop approaching ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("now,fires", [("14:54", False), ("14:55", True), ("15:14", True), ("15:15", False)])
def test_time_stop_window(now, fires):
    assert (ee.TIME_STOP in ids(ee.evaluate(row(10.5), [], ctx(now)))) is fires


# ── (6) near the stop AND adverse momentum, merged with STOP_NEAR ──────────────────────────────────────────────────

FALLING = [bar("10:00", 10.0, 10.0, 9.4, 9.5), bar("10:05", 9.5, 9.5, 8.9, 9.0), bar("10:10", 9.0, 9.0, 8.4, 8.5)]


def test_near_stop_with_adverse_closes_fires_and_far_from_stop_does_not():
    found = ee.evaluate(row(8.6), FALLING, ctx("10:15"))
    warning = next(w for w in found if w["id"] == ee.NEAR_STOP)
    assert warning["severity"] == "high" and warning["evidence"]["distance_pct_of_risk"] == 30.0
    assert warning["merges_stop_near"] is False
    assert "above the stop" in warning["reason"]   # a long sits above its stop
    assert ee.NEAR_STOP not in ids(ee.evaluate(row(9.4), FALLING, ctx("10:15")))   # 70 % of risk away


def test_near_stop_without_adverse_momentum_stays_quiet():
    bars = [bar("10:00", 9.0, 9.2, 8.8, 9.1), bar("10:05", 9.1, 9.3, 8.9, 9.2), bar("10:10", 9.2, 9.3, 8.5, 8.6)]
    assert ee.NEAR_STOP not in ids(ee.evaluate(row(8.6), bars, ctx("10:15")))


def test_stop_near_already_raised_marks_the_warning_as_merged():
    found = ee.evaluate(row(8.6), FALLING, ctx("10:15", stop_near_seen=True))
    assert next(w for w in found if w["id"] == ee.NEAR_STOP)["merges_stop_near"] is True


def test_price_at_or_through_the_stop_is_the_exit_verdicts_job():
    found, skipped = ee.evaluate_detailed(row(8.0), FALLING, ctx("10:15"))
    assert found == [] and "EXIT" in skipped["*"]


def test_a_short_trade_mirrors_every_rule():
    short = row(11.6, anchor_entry=10.0, avg_price=10.0, quantity=-100, stop=12.0, current_stop=12.0, idea=None)
    bars = [bar("10:00", 10.0, 10.9, 10.0, 10.8), bar("10:05", 10.8, 11.5, 10.8, 11.4), bar("10:10", 11.4, 11.6, 11.4, 11.6)]
    found = ee.evaluate(short, bars, {**ctx("10:15"), "raw": {}})
    warning = next(w for w in found if w["id"] == ee.NEAR_STOP)
    assert warning["r_now"] == -0.8 and warning["r_lost"] == 0.8   # short: price above entry is a loss
    assert "below the stop" in warning["reason"] and "above the stop" not in warning["reason"]   # O-05: a short sits below its stop


# ── quiet opening window ───────────────────────────────────────────────────────────────────────────────────────────

def test_quiet_window_holds_warnings_unless_the_stop_is_close():
    bars = [bar("09:15", 10.0, 10.0, 9.6, 9.7), bar("09:20", 9.7, 9.7, 9.3, 9.4), bar("09:25", 9.4, 9.4, 9.0, 9.1),
            bar("09:30", 9.1, 9.1, 8.7, 8.8)]
    far = row(9.4, opened="09:16")
    quiet_far = ee.evaluate(far, bars, {**ctx("09:35"), "quiet": True})
    assert quiet_far == []
    near = row(8.4, opened="09:16")   # 20 % of the risk above the stop: inside the 25 % exception
    assert ee.NEAR_STOP in ids(ee.evaluate(near, bars, {**ctx("09:35"), "quiet": True}))


def test_quiet_flag_is_read_from_the_alert_config_when_not_given():
    assert ee.in_quiet_window(at("09:20")) is True and ee.in_quiet_window(at("11:00")) is False


# ── ideas and the pure function ────────────────────────────────────────────────────────────────────────────────────

def test_an_activated_idea_is_evaluated_like_a_position():
    idea = {"idea_id": "I1", "side": "BUY", "entry": 10.0, "stop": 8.0, "entry_at": at("10:00"), "symbol": "X", "ltp": 9.4,
            "underlying_invalidation": 24400.0, "contract": {"option_type": "CE", "display_name": "X CE"}}
    found = ee.evaluate(idea, [], {"now": at("10:15"), "cfg": CFG, "quiet": False,
                                   "underlying_bars": [bar("10:05", 24420, 24430, 24380, 24390)]})
    assert ee.UNDERLYING_INVALIDATION in ids(found)


def test_unknown_entry_or_stop_infers_nothing():
    found, skipped = ee.evaluate_detailed(row(9.4, stop=None, current_stop=None), [], ctx("10:15"))
    assert found == [] and "*" in skipped


def test_evaluate_is_pure_and_deterministic():
    args = (row(8.6), FALLING, ctx("10:15"))
    assert ee.evaluate(*args) == ee.evaluate(*args)


# ── ledger, alert tier, once per cause ─────────────────────────────────────────────────────────────────────────────

def test_each_cause_fires_once_per_position_and_files_one_action_alert(env):
    store, _ = env
    subject = row(8.6)
    source = lambda trade: {"bars": FALLING}   # noqa: E731
    for minute in ("10:15", "10:16", "10:17"):
        ee.annotate_positions(store, [subject], {"p1": {"option_type": "CE"}}, at(minute), bars_source=source)
    early = subject["early_exit"]
    assert [w["id"] for w in early["active"]] == [ee.NEAR_STOP]
    assert [h["id"] for h in early["history"]] == [ee.NEAR_STOP] and early["history"][0]["fired_at"] == at("10:15").isoformat()
    rows = store.inbox.select(statuses=["ALERT_ONLY"], limit=50)
    assert len(rows) == 1 and rows[0]["payload"]["event_type"] == ee.EVENT_TYPE
    acfg = alert_budget.load_config()
    assert alert_budget.tier_of(monitor._alert(rows[0]), acfg) == alert_budget.ACTION
    assert "decision support only" in rows[0]["message"] and "no orders placed" in rows[0]["message"]


def test_a_cause_merged_with_stop_near_is_recorded_without_a_second_alert(env):
    store, _ = env
    subject = row(8.6, alerts=[{"type": "STOP_NEAR", "at": at("10:12").isoformat()}])
    ee.annotate_positions(store, [subject], {"p1": {"option_type": "CE"}}, at("10:15"), bars_source=lambda t: {"bars": FALLING})
    assert subject["early_exit"]["history"][0]["merged_with_stop_near"] is True
    assert store.inbox.select(statuses=["ALERT_ONLY"], limit=50) == []


def test_schema_migration_is_idempotent_and_keeps_history(env):
    store, _ = env
    ee.ensure_schema(store)
    trade = ee.trade_from(row(8.6), {"option_type": "CE"})
    warning = ee.evaluate(trade, FALLING, ctx("10:15"))[0]
    assert ee.record(store, trade, warning, at("10:15")) is True
    ee.ensure_schema(store)
    ee.ensure_schema(store)
    assert ee.record(store, trade, warning, at("10:20")) is False
    assert len(ee.history(store, "p1")) == 1


def test_closed_positions_show_history_but_no_active_warning(env):
    store, _ = env
    subject = row(8.6)
    ee.annotate_positions(store, [subject], {"p1": {"option_type": "CE"}}, at("10:15"), bars_source=lambda t: {"bars": FALLING})
    closed = row(8.6, status="CLOSED", closing=True)
    ee.annotate_positions(store, [closed], {}, at("10:20"))
    assert closed["early_exit"]["active"] == [] and len(closed["early_exit"]["history"]) == 1


def test_a_failing_bar_source_never_breaks_the_monitor_row(env):
    store, _ = env
    subject = row(10.5)

    def boom(trade):
        raise RuntimeError("cache exploded")
    ee.annotate_positions(store, [subject], {}, at("10:15"), bars_source=boom)
    assert subject["early_exit"]["active"] == [] and subject["early_exit"]["enabled"] is True


def test_invalid_config_switches_the_feature_off_visibly(env, monkeypatch):
    store, _ = env

    def bad(path=None):
        raise ee.EarlyExitConfigError("broken")
    monkeypatch.setattr(ee, "load_config", bad)
    subject = row(8.6)
    ee.annotate_positions(store, [subject], {}, at("10:15"))
    assert subject["early_exit"] == {"active": [], "history": [], "enabled": False, "error": "broken"}


def test_cache_bars_source_reads_only_the_cache():
    class Cache:
        def bars(self, token, interval, start):
            assert interval == "5m"
            return [bar("10:05", 1, 1, 1, 1)] if token in (1, 99) else []
    source = ee.cache_bars_source(Cache(), underlying_token=lambda s: {"X": 99, "NIFTY 50": 256265}.get(s))
    got = source(ee.trade_from(row(10.0), {"option_type": "CE"}))
    assert len(got["bars"]) == 1 and len(got["underlying_bars"]) == 1 and got["index_bars"] == []


# ── monitor payload ────────────────────────────────────────────────────────────────────────────────────────────────

def test_monitor_rows_carry_early_exit_additively_and_alert_is_action_tier(env):
    store, tracker = env
    tracker.items = [position("p1", "X100CE", "10:00", ltp=10.5)]
    body = build(store, "15:00")
    early = body["active"][0]["early_exit"]
    assert [w["id"] for w in early["active"]] == [ee.TIME_STOP] and early["history"][0]["id"] == ee.TIME_STOP
    assert early["uncalibrated"] is True and "bars" in early["not_evaluated"]
    feed = [a for a in body["alerts"] if a["event_type"] == ee.EVENT_TYPE]
    assert len(feed) == 1 and feed[0]["tier"] == "action"
    again = build(store, "15:01")
    assert [a["event_id"] for a in again["alerts"] if a["event_type"] == ee.EVENT_TYPE] == [feed[0]["event_id"]]
    assert json.dumps(body["active"][0]["early_exit"], default=str)   # serialisable


def test_monitor_without_a_warning_has_empty_active(env):
    store, tracker = env
    tracker.items = [position("p1", "X100CE", "10:00", ltp=10.5)]
    body = build(store, "11:00")
    assert body["active"][0]["early_exit"]["active"] == [] and body["active"][0]["early_exit"]["history"] == []
