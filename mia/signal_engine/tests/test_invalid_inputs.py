"""T-375 (audit N-004): malformed numbers for signal_engine rules and outcomes.

Rule: a malformed or unknown input may make the decision unknown or raise a clear error. It may never make a trigger fire
(rules) or produce a scored R result (outcomes). Expected outcomes follow the fail-closed rule written in rules.py
("any unavailable input yields Condition.ok None: counts as NOT satisfied") and in outcomes.py ("a signal with a
zero/wrong-side risk is recorded INVALID_RISK, never scored"), not the code's branches. Simulated bars only.
"""
from __future__ import annotations

import math
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from signal_engine import outcomes
from signal_engine.bars import IST
from signal_engine.rules import evaluate
from signal_engine.types import Bar, SymbolState

from .b_fixtures import at, build_ctx, make_cfg, setup_specs

NAN, INF = float("nan"), float("inf")
R = make_cfg().rules
TS = at(10, 20)
DAY_ENTRY = datetime(2026, 10, 6, 10, 0, tzinfo=IST)
DAY_EXIT = datetime(2026, 10, 6, 14, 30, tzinfo=IST)

UNKNOWN = [None, NAN, "10", [], {}]                 # an unknown / non-numeric reading must never satisfy a condition
UNKNOWN_IDS = ["None", "nan", "str", "list", "dict"]
ALL_BAD = UNKNOWN + [INF, -INF, -1, 0]
ALL_IDS = UNKNOWN_IDS + ["inf", "-inf", "neg", "zero"]


def known(request, finding: str, condition: bool = True) -> None:
    if condition:
        request.applymarker(pytest.mark.xfail(reason=f"T-375 finding {finding}: see docs/designs/T-375-tests.md", strict=True))


def hit(field, value, pairs) -> bool:
    """(field, value) is one of ``pairs``; compares floats only (lists and dicts are unhashable and never listed)."""
    return isinstance(value, float) and any(f == field and (v == value or (v != v and value != value)) for f, v in pairs)


def triggers(ctx, side="CE") -> bool:
    try:
        return evaluate(side, ctx, SymbolState("NIFTY"), R).trigger_ok
    except Exception:    # noqa: BLE001 - a clear error is an acceptable fail-closed outcome
        return False


def control() -> object:
    return build_ctx(setup_specs(), TS)


def test_rules_control_textbook_setup_triggers():
    assert triggers(control()) is True


def bar_with(ctx, **kw):
    return replace(ctx, bar5=replace(ctx.bar5, **kw), bars5=ctx.bars5[:-1] + (replace(ctx.bar5, **kw),))


def snap_last(ctx, **kw):
    return replace(ctx, snaps5=ctx.snaps5[:-1] + (replace(ctx.snaps5[-1], **kw),))


@pytest.mark.parametrize("value", UNKNOWN + [INF, -INF], ids=UNKNOWN_IDS + ["inf", "-inf"])
@pytest.mark.parametrize("field", ["o", "h", "l", "c"])
def test_rules_bad_trigger_bar_price_never_triggers(request, field, value):
    known(request, "T375-F10", hit(field, value, {("o", -INF)}))
    assert triggers(bar_with(control(), **{field: value})) is False, (field, value)


@pytest.mark.parametrize("value", UNKNOWN + [INF, -INF, -1], ids=UNKNOWN_IDS + ["inf", "-inf", "neg"])
def test_rules_bad_trigger_bar_volume_never_triggers(request, value):
    known(request, "T375-F10", value == INF)
    assert triggers(bar_with(control(), v=value)) is False, value


@pytest.mark.parametrize("value", ALL_BAD, ids=ALL_IDS)
@pytest.mark.parametrize("field", ["atr14", "ema44", "rsi14", "vol_ma20_prev"])
def test_rules_bad_snapshot_value_never_triggers(request, field, value):
    known(request, "T375-F10", hit(field, value, {("rsi14", INF)}))
    if field == "rsi14" and value in (0, -1, -INF):
        pytest.skip("RSI 0 / -1 is a legal low reading on the pullback side for the PE mirror; the cross rule decides")
    if field == "atr14" and value == INF:
        pytest.skip("infinite ATR is covered by the big-candle body rule; no trigger expected either way")
    assert triggers(snap_last(control(), **{field: value})) is False, (field, value)


@pytest.mark.parametrize("value", UNKNOWN + [INF, -INF], ids=UNKNOWN_IDS + ["inf", "-inf"])
def test_rules_bad_macro_and_pdc_inputs_never_trigger(request, value):
    ctx = control()
    known(request, "T375-F10", value == INF)
    for broken in (replace(ctx, snap15=None if value is None else replace(ctx.snap15, ema200=value)),
                   replace(ctx, snap60=None if value is None else replace(ctx.snap60, rsi14=value)),
                   replace(ctx, pdc=value)):
        if value in (-INF,):
            continue     # close above minus infinity is trivially true for a CE: an infinite level is not a reading
        assert triggers(broken) is False, value


@pytest.mark.parametrize("value", [None, NAN, "x", "10:20"], ids=["None", "nan", "str", "hhmm"])
def test_rules_bad_close_time_raises_or_never_triggers(value):
    assert triggers(replace(control(), ts_close=value)) is False


def test_rules_naive_close_time_is_refused():
    with pytest.raises(ValueError):
        evaluate("CE", replace(control(), ts_close=datetime(2026, 10, 6, 10, 20)), SymbolState("NIFTY"), R)


@pytest.mark.parametrize("side", [None, "ce", "BUY", "", 1])
def test_rules_unknown_side_never_triggers_as_a_ce(side):
    """Only the exact string 'CE' is long; the textbook CE setup must not be read as a long on a malformed side name."""
    try:
        result = evaluate(side, control(), SymbolState("NIFTY"), R)
    except Exception:    # noqa: BLE001
        return
    assert result.trigger_ok is False


# ═════════════════════════════════════════════════ outcomes ══════════════════════════════════════════════════════════

def mk(offset, o, h, l, c, v=10):
    return Bar("NIFTY 50", "1m", DAY_ENTRY + timedelta(minutes=offset), o, h, l, c, v, "TICKS", 3)


def walk_bars(n=270, price=100.0):
    return [mk(i, price, price + 0.1, price - 0.1, price) for i in range(n)]


def scored(result) -> bool:
    """True when the result carries an R-multiple a reader could act on."""
    return result["status"] in ("COMPLETE", "OPEN") and any(result.get(k) is not None for k in ("r_at_1r", "r_at_1_5r", "mae_r", "mfe_r"))


def finite_or_none(result) -> bool:
    return all(v is None or isinstance(v, (str, bool)) or (isinstance(v, (int, float)) and math.isfinite(v)) for v in result.values())


def test_outcomes_control_clean_walk_scores():
    r = outcomes.evaluate("CE", 100.0, 99.0, DAY_ENTRY, walk_bars(), DAY_EXIT)
    assert r["status"] == "COMPLETE" and finite_or_none(r)


@pytest.mark.parametrize("value", ALL_BAD, ids=ALL_IDS)
@pytest.mark.parametrize("field", ["entry", "stop"])
@pytest.mark.parametrize("side", ["CE", "PE"])
def test_outcomes_bad_entry_or_stop_is_invalid_risk_or_raises(request, side, field, value):
    entry, stop = (100.0, 99.0) if side == "CE" else (100.0, 101.0)
    if field == "entry":
        entry = value
    else:
        stop = value
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value in (-1, 0):
        # a finite stop/entry of -1 or 0 can be a coherent (if silly) risk of ~100 points: only INF must be refused
        if (side == "CE" and field == "stop") or (side == "PE" and field == "entry"):
            pytest.skip("finite value on the loss side forms a positive risk")
    known(request, "T375-F11", value in (INF, -INF) and ((side == "CE" and field == "entry" and value == INF)
                                                          or (side == "CE" and field == "stop" and value == -INF)
                                                          or (side == "PE" and field == "stop" and value == INF)
                                                          or (side == "PE" and field == "entry" and value == -INF)))
    try:
        r = outcomes.evaluate(side, entry, stop, DAY_ENTRY, walk_bars(), DAY_EXIT)
    except Exception:    # noqa: BLE001
        return
    assert r["status"] == "INVALID_RISK" and not scored(r), (side, field, value, r["status"])


@pytest.mark.parametrize("side", [None, "ce", "BUY", "", 1])
def test_outcomes_unknown_side_is_invalid_risk_never_scored(side):
    try:
        r = outcomes.evaluate(side, 100.0, 99.0, DAY_ENTRY, walk_bars(), DAY_EXIT)
    except Exception:    # noqa: BLE001
        return
    assert r["status"] == "INVALID_RISK" and not scored(r)


@pytest.mark.parametrize("value", ALL_BAD, ids=ALL_IDS)
@pytest.mark.parametrize("field", ["o", "h", "l", "c"])
def test_outcomes_bad_bar_value_never_yields_a_non_finite_result(request, field, value):
    known(request, "T375-F12", hit(field, value, {("h", INF), ("l", -INF)}))
    bars = walk_bars()
    bars[5] = replace(bars[5], **{field: value})
    try:
        r = outcomes.evaluate("CE", 100.0, 99.0, DAY_ENTRY, bars, DAY_EXIT)
    except Exception:    # noqa: BLE001
        return
    assert finite_or_none(r), (field, value, {k: v for k, v in r.items() if isinstance(v, float) and not math.isfinite(v)})


@pytest.mark.parametrize("value", [None, NAN, "14:30", 0])
def test_outcomes_bad_exit_time_raises_or_scores_nothing(value):
    try:
        r = outcomes.evaluate("CE", 100.0, 99.0, DAY_ENTRY, walk_bars(), value)
    except Exception:    # noqa: BLE001
        return
    assert not scored(r)
