"""T-3586: at 8,700 capture slots the current- and next-month index and stock futures are pinned ahead of the wings.

Old behaviour these tests fail on: futures ranked in class 5 after every wing, so near the money plus the wings filled
all 8,700 slots and not one index or stock future was planned (measured on the 13 Nov 2026 lists: 0 of 666), and no
rotation window ever reached them first. Fixed data; no Kite."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import yaml

from collector import instruments as ins
from collector.tests.test_t3531_capture_priority import DAY, FUT_EXPIRIES, INDEX, RULES, SPOT, VALUE, master  # noqa: F401

SLOTS = 3 * 2900                                       # 1 extra connection + 2 on the second key, 2900 each
CONFIG = Path(__file__).resolve().parents[2] / "config" / "signal_engine.yaml"


def _plan(master, rules):
    uni = ins.intended_universe(master, DAY, ("SENSEX", "BANKEX"))
    ranked = ins.tiers(uni, set(), rules, SPOT, VALUE)
    order, _facts, _ = ins.rotate(ranked, SLOTS, 0.05, {}, DAY)
    lists, other = ins.split(order, 1, 2, 2900)
    return uni, ranked, [i for x in lists + other for i in x]


def test_current_and_next_month_futures_are_planned_ahead_of_the_wings(master):
    months = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["capture"]["future_months"]
    assert months == 2
    uni, ranked, flat = _plan(master, replace(RULES, future_months=months))
    planned = {i.token for i in flat}
    near = {i.token for i in uni if i.kind == "FUT" and i.expiry in FUT_EXPIRIES[:2] and i.exchange == "NFO"}
    near |= {i.token for i in uni if i.kind == "FUT" and i.exchange == "BFO"}
    assert {i.token for i in ranked["near_futures"]} == near
    assert near <= planned                              # every index and stock future of the two nearest months
    assert all(f"{n}{FUT_EXPIRIES[0]}FUT" in {i.tradingsymbol for i in flat} for n in INDEX)
    assert not {i.token for i in ranked["futures"]} & {i.token for i in flat if i.expiry in FUT_EXPIRIES[:2]}
    pos = {i.token: n for n, i in enumerate(flat)}
    assert max(pos[t] for t in near) < min(pos[i.token] for i in ranked["wings"] if i.token in pos)
    assert set(ins.PINNED_TIERS) >= {"near_futures"} and ins.CLASSES["near_futures"] == 3
    # the far month stays in class 5 and gets no fixed slot here
    assert all(i.expiry == FUT_EXPIRIES[2] for i in ranked["futures"])


def test_with_no_pinned_months_the_futures_get_no_slot_at_8700(master):
    _uni, ranked, flat = _plan(master, replace(RULES, future_months=0))
    assert not ranked["near_futures"]
    assert not any(i.kind == "FUT" for i in flat)        # the measured gap the pin closes
