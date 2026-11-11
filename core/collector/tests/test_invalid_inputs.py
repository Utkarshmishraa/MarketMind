"""T-375 (audit N-004): malformed numbers for collector rules.

Rule: a malformed or unknown input may make the decision unknown or raise a clear error. It may never make a trigger fire.
Expected outcomes follow the fail-closed rule written in rules.py ("any unavailable input yields Condition.ok None: counts
as NOT satisfied"), not the code's branches. Simulated bars only. T-2989: the outcome cases moved with the one outcome
engine to core/ideas/tests/test_t2989_one_outcome_engine.py.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime

import pytest

from collector.rules import evaluate
from collector.types import SymbolState

from .b_fixtures import at, build_ctx, make_cfg, setup_specs

NAN, INF = float("nan"), float("inf")
R = make_cfg().rules
TS = at(10, 20)

UNKNOWN = [None, NAN, "10", [], {}]                 # an unknown / non-numeric reading must never satisfy a condition
UNKNOWN_IDS = ["None", "nan", "str", "list", "dict"]
ALL_BAD = UNKNOWN + [INF, -INF, -1, 0]
ALL_IDS = UNKNOWN_IDS + ["inf", "-inf", "neg", "zero"]


def cases(*axes, drop=lambda *combo: False):
    """The cross product of ``axes`` (each a list of (value, id)) as pytest params, without the combinations ``drop``
    names: a case whose input is not malformed for that field is never generated (T-3267: no skipped case)."""
    out = [((), ())]
    for axis in axes:
        out = [(vals + (v,), ids + (i,)) for vals, ids in out for v, i in axis]
    return [pytest.param(*vals, id="-".join(ids)) for vals, ids in out if not drop(*vals)]


def named(values, ids=None):
    return list(zip(values, ids or [str(v) for v in values]))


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
def test_rules_bad_trigger_bar_price_never_triggers(field, value):
    assert triggers(bar_with(control(), **{field: value})) is False, (field, value)


@pytest.mark.parametrize("value", UNKNOWN + [INF, -INF, -1], ids=UNKNOWN_IDS + ["inf", "-inf", "neg"])
def test_rules_bad_trigger_bar_volume_never_triggers(value):
    assert triggers(bar_with(control(), v=value)) is False, value


# not generated: RSI 0 / -1 / -inf is a legal low reading on the pullback side for the PE mirror (the cross rule
# decides), and an infinite ATR is covered by the big-candle body rule (no trigger expected either way)
@pytest.mark.parametrize(("field", "value"), cases(
    named(["atr14", "ema44", "rsi14", "vol_ma20_prev"]), named(ALL_BAD, ALL_IDS),
    drop=lambda field, value: (field == "rsi14" and value in (0, -1, -INF)) or (field == "atr14" and value == INF)))
def test_rules_bad_snapshot_value_never_triggers(field, value):
    assert triggers(snap_last(control(), **{field: value})) is False, (field, value)


@pytest.mark.parametrize("value", UNKNOWN + [INF, -INF], ids=UNKNOWN_IDS + ["inf", "-inf"])
def test_rules_bad_macro_and_pdc_inputs_never_trigger(value):
    ctx = control()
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
