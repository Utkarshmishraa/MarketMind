from __future__ import annotations

from dataclasses import replace
from datetime import timedelta, timezone

import pytest

from signal_engine.rules import evaluate, invalidation_quality, window_open
from signal_engine.types import SymbolState

from .b_fixtures import at, bar_spec, build_ctx, cond, make_cfg, quiet_bar, setup_specs, trigger_bar, trigger_ctx

CFG = make_cfg()
R = CFG.rules
TS = at(10, 20)

BOTH = pytest.mark.parametrize("mirror", [False, True], ids=["CE", "PE"])


def ev_for(mirror, specs=None, ts=TS, st=None, **kw):
    ctx = build_ctx(specs if specs is not None else setup_specs(), ts, mirror=mirror, **kw)
    return evaluate("PE" if mirror else "CE", ctx, st or SymbolState("NIFTY"), R)


def only_last(**kw):
    """Quiet history (no touch, RSI 60 -> no zone) plus a custom last bar."""
    return [quiet_bar() for _ in range(6)] + [bar_spec(**kw)]


def test_textbook_setup_all_eight_true_both_sides():
    for mirror in (False, True):
        ev = ev_for(mirror)
        assert ev.trigger_ok and ev.arm_ok and ev.touch and ev.zone_visited
        assert all(c.ok is True for c in ev.conditions), [c.id for c in ev.conditions if c.ok is not True]
        assert all(c.label for c in ev.conditions)


def test_wrong_side_does_not_trigger():
    ctx = build_ctx(setup_specs(), TS)
    assert evaluate("PE", ctx, SymbolState("NIFTY"), R).trigger_ok is False


# -------- macro: 15m EMA200 and 1H RSI ---------------------------------------------------------------------------
# trigger bar close is 111 (CE) -> EMA200 table values: just below / equal / just above
@BOTH
@pytest.mark.parametrize("ema200,ok", [(110.99, True), (111.0, False), (111.01, False)])
def test_macro_ema200_boundary(mirror, ema200, ok):
    assert cond(ev_for(mirror, snap15_ema200=ema200), "macro_ema200_15m").ok is ok


@BOTH
@pytest.mark.parametrize("rsi60,ok", [(50.01, True), (50.0, False), (49.99, False)])
def test_macro_rsi_1h_boundary(mirror, rsi60, ok):
    assert cond(ev_for(mirror, snap60_rsi=rsi60), "macro_rsi_60m").ok is ok


# -------- pdc strict ---------------------------------------------------------------------------------------------
@BOTH
@pytest.mark.parametrize("pdc,ok", [(110.99, True), (111.0, False), (111.01, False)])
def test_pdc_strict(mirror, pdc, ok):
    assert cond(ev_for(mirror, pdc=pdc), "pdc").ok is ok


# -------- touch / pierce (ATR 10, EMA44 100: tolerance 2.5, pierce 10) ----------------------------------------------
def touch_specs(low):
    return only_last(o=105.0, h=112.0, l=low, c=111.0)


@BOTH
@pytest.mark.parametrize("low,ok", [
    (102.5, True),      # exactly at the tolerance
    (102.51, False),    # just above: did not reach the EMA
    (100.0, True),
    (90.0, True),       # exactly at max pierce
    (89.99, False),     # collapsed through the EMA
])
def test_touch_boundaries(mirror, low, ok):
    assert cond(ev_for(mirror, touch_specs(low)), "touch_ema44").ok is ok


@BOTH
def test_touch_found_on_earlier_lookback_bar_counts(mirror):
    specs = [quiet_bar() for _ in range(4)] + [quiet_bar(l=101.0), quiet_bar(), quiet_bar()]
    assert cond(ev_for(mirror, specs), "touch_ema44").ok is True


@BOTH
@pytest.mark.parametrize("touch_index,ok", [(0, False), (1, True)])
def test_touch_outside_lookback_is_ignored(mirror, touch_index, ok):
    # 8 bars held; the lookback is arm_lookback_bars + 1 = 7 bars, so index 0 is outside and index 1 inside
    specs = [quiet_bar() for _ in range(8)]
    specs[touch_index] = quiet_bar(l=101.0)
    ctx = build_ctx(specs, TS, mirror=mirror, lookback=8)
    assert len(ctx.bars5) == 8
    got = evaluate("PE" if mirror else "CE", ctx, SymbolState("NIFTY"), R)
    assert cond(got, "touch_ema44").ok is ok


def test_touch_bars_before_cooldown_expiry_do_not_count():
    cd = at(10, 15)
    st = SymbolState("NIFTY", cooldown_until=cd)
    specs = [quiet_bar() for _ in range(6)] + [trigger_bar()]
    ctx = build_ctx(specs, at(10, 20))          # trigger bar opens 10:15 == cooldown_until: counts
    assert cond(evaluate("CE", ctx, st, R), "touch_ema44").ok is True
    ctx2 = build_ctx(specs, at(10, 15))         # trigger bar opens 10:10 < cooldown_until: ignored
    assert cond(evaluate("CE", ctx2, st, R), "touch_ema44").ok is False


# -------- RSI zone (CE 40-50, PE 50-60, mirrored fixtures) -------------------------------------------------------------
def zone_specs(rsi):
    s = [quiet_bar(rsi=rsi) for _ in range(5)] + [quiet_bar(rsi=60.0), quiet_bar(rsi=60.0)]
    return s


@BOTH
@pytest.mark.parametrize("rsi,ok", [(40.0, True), (39.99, False), (50.0, True), (50.01, False), (45.0, True)])
def test_rsi_zone_edges(mirror, rsi, ok):
    assert cond(ev_for(mirror, zone_specs(rsi)), "rsi_zone").ok is ok


# -------- RSI reclaim 50 ----------------------------------------------------------------------------------------------
def cross_specs(prev, cur):
    return [quiet_bar() for _ in range(5)] + [quiet_bar(rsi=prev), quiet_bar(rsi=cur)]


@BOTH
@pytest.mark.parametrize("prev,cur,ok", [
    (49.0, 50.01, True), (50.0, 50.01, True), (50.01, 51.0, False), (49.0, 50.0, False), (45.0, 49.99, False),
    (55.0, 56.0, False),
])
def test_rsi_cross_boundaries(mirror, prev, cur, ok):
    assert cond(ev_for(mirror, cross_specs(prev, cur)), "rsi_cross").ok is ok


# -------- big candle (ATR 10, EMA44 100) ----------------------------------------------------------------------------
@BOTH
@pytest.mark.parametrize("name,kw,ok", [
    ("body 8.0 = 0.80 ATR", dict(o=103.0, h=112.0, l=101.0, c=111.0), True),
    ("body 7.9 = 0.79 ATR", dict(o=103.1, h=112.0, l=101.0, c=111.0), False),
    ("body/range 0.55", dict(o=100.0, h=111.0, l=91.0, c=111.0), True),
    ("body/range <0.55", dict(o=100.0, h=111.0, l=90.5, c=111.0), False),
    ("close at 70% of range", dict(o=102.0, h=120.0, l=100.0, c=114.0), True),
    ("close at 69.5% of range", dict(o=102.0, h=120.0, l=100.0, c=113.9), False),
    ("close at 71% of range", dict(o=102.0, h=120.0, l=100.0, c=114.2), True),
    ("close 0.25 ATR beyond EMA44", dict(o=94.0, h=102.5, l=93.0, c=102.5), True),
    ("close 0.249 ATR beyond EMA44", dict(o=94.0, h=102.49, l=93.0, c=102.49), False),
    ("red candle is not a big green candle", dict(o=111.0, h=112.0, l=101.0, c=102.0), False),
    ("flat candle", dict(o=105.0, h=105.0, l=105.0, c=105.0), False),
])
def test_big_candle_boundaries(mirror, name, kw, ok):
    assert cond(ev_for(mirror, only_last(**kw)), "big_candle").ok is ok, name


# -------- volume strictly greater than 1.5x the 20-bar average (average excludes the trigger bar) -------------------------
@BOTH
@pytest.mark.parametrize("vol,ok", [(1499, False), (1500, False), (1501, True), (1510, True)])
def test_volume_strictly_greater(mirror, vol, ok):
    c = cond(ev_for(mirror, only_last(v=vol, vol_ma=1000.0)), "volume")
    assert c.ok is ok


@BOTH
def test_volume_unknown_when_not_known_or_no_average(mirror):
    assert cond(ev_for(mirror, volume_known=False), "volume").ok is None
    assert cond(ev_for(mirror, only_last(vol_ma=None)), "volume").ok is None
    assert cond(ev_for(mirror, only_last(vol_ma=0.0)), "volume").ok is None


# -------- ATR minimum ---------------------------------------------------------------------------------------------------
@BOTH
@pytest.mark.parametrize("atr,ok", [(10.0, True), (9.99, False), (10.01, True)])
def test_atr_floor_per_symbol_absolute(mirror, atr, ok):
    cfg = make_cfg(**{"rules.atr.min_abs_by_symbol": {"NIFTY": 10.0}})
    ctx = build_ctx(only_last(atr=atr), TS, mirror=mirror)
    got = evaluate("PE" if mirror else "CE", ctx, SymbolState("NIFTY"), cfg.rules)
    assert cond(got, "atr").ok is ok


@BOTH
@pytest.mark.parametrize("pct,ok", [(9.4, True), (9.5, False)])
def test_atr_floor_pct_of_price(mirror, pct, ok):
    # CE close 105.5 -> 9.4% = 9.917 <= ATR 10; 9.5% = 10.02 > 10. PE close 94.5 -> 8.98 at most: always satisfied
    cfg = make_cfg(**{"rules.atr.min_pct_of_price": pct})
    ctx = build_ctx(only_last(), TS, mirror=mirror)
    got = evaluate("PE" if mirror else "CE", ctx, SymbolState("NIFTY"), cfg.rules)
    if mirror:
        ok = True
    assert cond(got, "atr").ok is ok


# -------- window (bar-close time, inclusive) -----------------------------------------------------------------------------
@BOTH
@pytest.mark.parametrize("hh,mm,ss,ok", [(9, 29, 59, False), (9, 30, 0, True), (14, 30, 0, True), (14, 30, 1, False),
                                          (14, 31, 0, False), (9, 29, 0, False), (12, 0, 0, True)])
def test_window_edges(mirror, hh, mm, ss, ok):
    got = ev_for(mirror, ts=at(hh, mm, ss))
    assert cond(got, "window").ok is ok
    assert got.trigger_ok is (ok and hh > 9)   # a 09:30 bar cannot arm: its zone visit closed before the window


def test_window_uses_ist_even_for_utc_timestamps():
    utc = timezone.utc
    assert window_open(at(9, 30).astimezone(utc), R) is True
    assert window_open(at(14, 31).astimezone(utc), R) is False
    with pytest.raises(ValueError):
        window_open(at(10, 0).replace(tzinfo=None), R)


# -------- cooldown (30 minutes) -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("minutes_after,in_cd", [(29, True), (29.99, True), (30, False), (31, False)])
def test_cooldown_condition(minutes_after, in_cd):
    trig = at(10, 20)
    st = SymbolState("NIFTY", state="COOLDOWN", cooldown_until=trig + timedelta(minutes=30))
    # a context whose bars all open after the cooldown ends so only the cooldown condition varies
    ctx = build_ctx(setup_specs(), trig + timedelta(minutes=minutes_after) + timedelta(minutes=30))
    ctx = replace(ctx, ts_close=trig + timedelta(minutes=minutes_after))
    got = evaluate("CE", ctx, st, R)
    assert cond(got, "cooldown").ok is (not in_cd)
    assert got.in_cooldown is in_cd
    assert not (in_cd and got.trigger_ok)


# -------- unavailable input -> UNKNOWN -> not satisfied (fail closed) --------------------------------------------------------
@BOTH
@pytest.mark.parametrize("kw,cid", [
    (dict(snap15_ema200=None), "macro_ema200_15m"),
    (dict(snap60_rsi=None), "macro_rsi_60m"),
    (dict(pdc=None), "pdc"),
    (dict(volume_known=False), "volume"),
])
def test_unknown_input_blocks_signal(mirror, kw, cid):
    got = ev_for(mirror, **kw)
    assert cond(got, cid).ok is None
    assert cid in got.unknown
    assert got.trigger_ok is False


@BOTH
@pytest.mark.parametrize("field", ["atr", "ema44", "rsi"])
def test_unknown_5m_snapshot_value_blocks_signal(mirror, field):
    specs = setup_specs()
    specs[-1] = dict(specs[-1], **{field: None})
    got = ev_for(mirror, specs)
    assert got.trigger_ok is False and got.unknown


def test_no_snapshots_at_all_does_not_crash():
    ctx = build_ctx(setup_specs(), TS)
    ctx = replace(ctx, snaps5=(), bars5=(), prev5=None)
    got = evaluate("CE", ctx, SymbolState("NIFTY"), R)
    assert got.trigger_ok is False and got.arm_ok is False


# -------- PE is the same code through the mirror: results and numbers agree --------------------------------------------------
def test_pe_mirror_values_match_ce():
    ce, pe = ev_for(False), ev_for(True)
    for a, b in zip(ce.conditions, pe.conditions):
        assert a.id == b.id and a.ok == b.ok
    assert cond(ce, "big_candle").value == pytest.approx(cond(pe, "big_candle").value)
    assert ce.invalidation == 101.0 and pe.invalidation == 99.0


# -------- evidence values ---------------------------------------------------------------------------------------------------
def test_conditions_carry_numbers():
    ev = ev_for(False)
    assert cond(ev, "macro_ema200_15m").value == 111.0 and cond(ev, "macro_ema200_15m").threshold == 90.0
    assert "90.00" in cond(ev, "macro_ema200_15m").label
    assert cond(ev, "macro_rsi_60m").value == 55.0 and cond(ev, "macro_rsi_60m").threshold == 50.0
    assert cond(ev, "volume").threshold == pytest.approx(1500.0)
    assert cond(ev, "atr").value == 10.0
    assert [c.id for c in ev.conditions][:2] == ["macro_ema200_15m", "macro_rsi_60m"]


def test_invalidation_is_pullback_extreme_and_quality_label():
    ev = ev_for(False)
    assert ev.invalidation == 101.0          # lowest low from the first touch bar through the trigger bar
    st = SymbolState("NIFTY", state="ARMED", side="CE", touch_extreme=99.0, zone_visited=True)
    assert ev_for(False, st=st).invalidation == 99.0
    assert invalidation_quality(111.0, 101.0, 10.0) == "OK"
    assert invalidation_quality(111.0, 110.0, 10.0) == "NARROW"
    assert invalidation_quality(111.0, 70.0, 10.0) == "WIDE"
    assert invalidation_quality(111.0, 101.0, None) == "UNKNOWN"


def test_no_hardcoded_threshold_changes_when_config_changes():
    cfg = make_cfg(**{"rules.volume.ratio_min": 1.8})   # 1.7x no longer enough
    ctx = trigger_ctx(TS)
    assert cond(evaluate("CE", ctx, SymbolState("NIFTY"), cfg.rules), "volume").ok is False
    cfg2 = make_cfg(**{"rules.window.end": "14:00"})
    assert cond(evaluate("CE", trigger_ctx(at(14, 15)), SymbolState("NIFTY"), cfg2.rules), "window").ok is False


# -------- zone visit must close at/after the window start (09:30) ----------------------------------------------------
@BOTH
@pytest.mark.parametrize("zone_close_min,ok", [(25, False), (30, True), (35, True)])
def test_zone_visit_before_window_start_does_not_count(mirror, zone_close_min, ok):
    # lookback bars close 5 min apart; the zone bar is the one closing at 09:<zone_close_min>, evaluated bar closes 09:40
    ts = at(9, 40)
    specs = [quiet_bar() for _ in range(7)]
    idx = 6 - (40 - zone_close_min) // 5          # bar i closes at ts - 5*(6-i) minutes
    specs[idx] = quiet_bar(rsi=45.0)
    got = ev_for(mirror, specs, ts=ts)
    assert cond(got, "rsi_zone").ok is ok
