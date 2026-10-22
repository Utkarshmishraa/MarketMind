"""T-1342: staged activation candidates (config/ideas.yaml staged.activation_filters), all OFF by default.

Parity: the shipped config (every filter off) produces exactly the events of a config without the block. Each candidate
is checked on synthetic bars shaped like the 22 Oct cases (HDFCBANK one-bar wick out of a tight range, TMPV premium-only
trigger without a new low, OBEROIRLTY 1-lot print). Synthetic, offline; expected values come from the scenario."""
from __future__ import annotations

from datetime import timedelta

import pytest

from orchestrator.ideas import staged
from orchestrator.ideas.series import Bar
from orchestrator.tests.test_t361_closed_bar_staged import (CONTRACTS, PREV, SESSIONS, STAGED, minute,
                                                            option_series)


def _events(ideas):
    return [(i.idea_id, e.event_id, e.type, e.at, e.price, sorted((k, str(v)) for k, v in e.detail.items()))
            for i in ideas for e in i.events]


def test_staged_breakdown_shipped_config_has_every_filter_off():
    assert set(STAGED["activation_filters"]) == set(staged.ACTIVATION_FILTER_KEYS)
    assert staged.activation_filters(STAGED) == {}


@pytest.mark.parametrize("index", range(len(SESSIONS)))
def test_staged_breakdown_default_parity_with_no_filter_block(index):
    bars = SESSIONS[index]
    legacy = {k: v for k, v in STAGED.items() if k != "activation_filters"}
    options = option_series(bars)
    assert _events(staged.simulate_staged("XYZ", PREV, bars, CONTRACTS, options, STAGED)) == \
        _events(staged.simulate_staged("XYZ", PREV, bars, CONTRACTS, options, legacy))


def five(points, start=0):
    """One synthetic 5-minute bucket per (high, low, close): five 1-minute bars from minute ``start`` (09:15 + m)."""
    out = []
    for n, (high, low, close) in enumerate(points):
        for i in range(5):
            m = start + 5 * n + i
            last = i == 4
            out.append(Bar(minute(m), close, high if i == 2 else close, low if i == 3 else close,
                           close if last else close, 1000))
    return out


TIGHT = [(694.9, 691.0, 692.5)] * 10                      # a 50-minute 691-694.9 range (HDFCBANK 12:30-13:20)
PREMIUM = Bar(minute(55), 16.0, 16.4, 15.9, 16.3, 1050)   # the premium trigger minute after the range


def allowed(filters, bars, trigger=PREMIUM, side="PE", level=698.25, atr=15.24, lot=550):
    return staged.activation_allowed(filters, bars, trigger.ts + timedelta(minutes=1), side, level, atr, trigger, lot)


def test_staged_breakdown_a_wick_below_the_range_is_not_a_close_beyond_it():
    wick = five(TIGHT + [(692.0, 689.1, 691.2)])           # low 689.10 under the range, close 691.20 back inside
    closed = five(TIGHT + [(692.0, 689.1, 690.3)])         # close 690.30 under the 691.0 range low
    rule = {"close_beyond_range_bars": 6}
    assert not allowed(rule, wick)
    assert allowed(rule, closed)
    assert not allowed(rule, five(TIGHT[:3] + [(692.0, 689.1, 690.3)]))   # too few bars: waits (fails closed)


def test_staged_breakdown_d_premium_only_trigger_without_a_new_low_waits():
    day_low = five([(270.0, 268.2, 269.0)] + [(271.5, 268.9, 269.3)] * 8)   # session low 268.20 set early
    no_new_low = day_low + five([(269.4, 268.9, 269.1)], start=45)
    new_low = day_low + five([(269.4, 268.0, 268.3)], start=45)
    trigger = Bar(minute(50), 10.5, 10.7, 10.4, 10.6, 5000)
    rule = {"underlying_confirm": True}
    assert not allowed(rule, no_new_low, trigger, level=271.65, atr=7.63, lot=1600)
    assert allowed(rule, new_low, trigger, level=271.65, atr=7.63, lot=1600)
    # a close through the setup level from the other side also confirms
    cross = five([(272.5, 271.8, 272.0)] * 3) + five([(272.0, 271.0, 271.2)], start=15)
    assert allowed(rule, cross, Bar(minute(20), 1, 1, 1, 1, 1), level=271.65, atr=7.63, lot=1600)


def test_staged_breakdown_e_a_one_lot_print_is_not_a_trigger():
    bars = five(TIGHT)
    rule = {"min_trigger_volume_lots": 5}
    one_lot = Bar(minute(50), 40.0, 40.95, 40.0, 40.95, 350)
    assert not allowed(rule, bars, one_lot, lot=350)
    assert allowed(rule, bars, Bar(minute(50), 40.0, 40.95, 40.0, 40.95, 1750), lot=350)
    assert not allowed(rule, bars, Bar(minute(50), 40.0, 40.95, 40.0, 40.95, 1750), lot=None)   # lot unknown: waits


def test_staged_breakdown_b_compression_defers_activation():
    quiet = five([(692.5 + 0.3, 692.5 - 0.3, 692.5)] * 16)    # 5m true range 0.6 vs daily ATR 15.24 (0.04)
    wide = five([(700.0 - 2 * i, 694.0 - 2 * i, 696.0 - 2 * i) for i in range(16)])
    late = Bar(minute(80), 16.0, 16.4, 15.9, 16.3, 1050)        # all 16 buckets closed by 10:36
    assert not allowed({"compression_atr_ratio": 0.10}, quiet, late)
    assert allowed({"compression_atr_ratio": 0.10}, wide, late)
    assert not allowed({"compression_atr_ratio": 0.10}, wide)       # 09:15-10:10: 11 buckets < 15, waits
    assert not allowed({"compression_range_atr": 0.25}, quiet, late)
    assert allowed({"compression_range_atr": 0.25}, wide, late)


def test_staged_breakdown_filtered_activation_needs_the_entry_to_trade_on_that_bar():
    bars = five(TIGHT + [(692.0, 689.1, 690.3)])
    params = dict(STAGED, activation_filters={"close_beyond_range_bars": 6})
    posted, expiry = minute(40), minute(400)
    gapped = [Bar(minute(55), 17.0, 17.5, 16.9, 17.2, 2000)]   # entry 16.2 never traded on the bar (low 16.9)
    assert staged.first_activation(gapped, bars, posted, expiry, 16.2, "PE", 698.25, 15.24, 550, params) is None
    fill = [Bar(minute(55), 16.1, 16.5, 16.0, 16.4, 2000)]
    assert staged.first_activation(fill, bars, posted, expiry, 16.2, "PE", 698.25, 15.24, 550, params) == fill[0]
    # with the filters off the current rule activates on the high alone
    assert staged.first_activation(gapped, bars, posted, expiry, 16.2, "PE", 698.25, 15.24, 550, STAGED) == gapped[0]
