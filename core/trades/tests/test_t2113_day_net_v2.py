"""T-2113 V2 (owner 29 Oct ~16:00: "I am seeing 19603 as my P&L without the 2650 virtual contract note; the values are
wrong on the board"). The owner reads Kite's positions P&L, which is since-entry; the board showed 25,237.62 =
27,909.40 (each leg's pnl_today: a carried leg marked from the PREVIOUS SESSION CLOSE, Kite's M2M view) - 2,671.78.

    headline day net = sum over today's legs (closed today or open now) of gross_since_entry - today's charges
    m2m (secondary, labelled) = sum of pnl_today, never mixed into the headline

Old code: value 25,237.62 and no `m2m` block, so these tests fail on it."""
from datetime import timedelta

import pytest

from trades import fills_basis
from trades.tests.test_t2168_carry_in_realised import (D28, D29, FILLS_28, at, env, read,  # noqa: F401
                                                              row)
from trades.tests.test_t2113_day_net import at as at28, session_28_oct, setup  # noqa: F401


def leg(name, gross, today, charges, status="CLOSED", unreal_today=0.0):
    return {"name": name, "status": status, "book_gross": gross, "book_reason": None,
            "realised_today": round(today - unreal_today, 2), "unrealised_today": unreal_today, "reason": None,
            "charges_today": charges, "charges_reason": None, **({"open_pnl": unreal_today} if status == "OPEN" else {})}


# live 29 Oct (Tracker read after the close): 3 legs carried from 28 Oct and closed today, 11 intraday closed legs,
# 1 open intraday short; (name, gross_since_entry, pnl_today, charges_today)
LEGS_29_OCT = [
    leg("NIFTY 26 NOV 22500 CE (carried)", 11108.5, 6584.5, 171.0),
    leg("NIFTY 26 NOV 22700 CE (carried)", 10819.25, 14449.5, 439.29),
    leg("RELIANCE 26 NOV 1200 CE (carried)", -8050.0, 1150.0, 69.88),
    leg("TATAPOWER 345 CE", 507.5, 507.5, 77.57), leg("INDUSINDBK 860 CE", 875.0, 875.0, 85.81),
    leg("BANDHANBNK 160 CE", 540.0, 540.0, 107.55), leg("GLENMARK 2320 CE", -600.0, -600.0, 118.23),
    leg("NIFTY 03 NOV 22750 CE", 8173.75, 8173.75, 312.15), leg("NIFTY 03 NOV 22800 CE", 26.0, 26.0, 205.51),
    leg("AMBUJACEM 360 CE", -3000.0, -3000.0, 130.18), leg("NIFTY 03 NOV 22800 CE #2", -1277.25, -1277.25, 635.5),
    leg("NIFTY 03 NOV 22800 PE", -260.0, -260.0, 70.19), leg("LAURUSLABS 2220 CE", 425.0, 425.0, 138.7),
    leg("NIFTY 03 NOV 22800 CE #3", 325.0, 325.0, 86.04),
    leg("JPL (open short)", -9.6, -9.6, 24.18, status="OPEN", unreal_today=-9.6),
]


def test_29_oct_headline_is_kite_positions_pnl_minus_todays_charges_and_m2m_is_reported_apart():
    out = fills_basis.day_net(LEGS_29_OCT)
    assert out["version"] == "DAY_NET_V2" and out["legs"] == 15 and out["open_legs"] == 1
    assert out["gross"] == 19603.15                              # what the owner reads on Kite's positions
    assert (out["charges_closed"], out["charges_open"], out["charges"]) == (2647.6, 24.18, 2671.78)
    assert out["value"] == 16931.37                              # old: 25,237.62 (the M2M gross - charges)
    assert out["closed_gross"] == 19612.75 and out["open_gross"] == -9.6
    m2m = out["m2m"]
    assert m2m["gross"] == 27909.4 and m2m["label"] == "today's move from the previous close"
    assert m2m["reason"] is None and "previous session close" in m2m["basis"]
    assert "realised" not in out and "unrealised" not in out     # the M2M parts live only in m2m: never mixed
    assert out["basis"].startswith("Kite positions P&L minus today's charges")


def test_unknown_carried_since_entry_makes_the_headline_unknown_never_the_m2m_figure():
    legs = [*LEGS_29_OCT[:2], {**LEGS_29_OCT[2], "book_gross": None,
                               "book_reason": "the realised part booked in an earlier session is unknown"},
            *LEGS_29_OCT[3:]]
    out = fills_basis.day_net(legs)
    assert out["value"] is None and out["gross"] is None
    assert out["reason"] == "RELIANCE 26 NOV 1200 CE (carried): the realised part booked in an earlier session is unknown"
    assert out["m2m"]["gross"] == 27909.4                        # still reported, labelled, never the headline


def test_tracker_carried_leg_with_unknown_earlier_part_fails_closed(env):  # noqa: F811
    tracker, upstream, _ = env
    read(upstream, tracker, at(D28, 9, 31), [row(1000, 30.0, 30.5)], FILLS_28[:1])
    read(upstream, tracker, at(D28, 15, 40), [row(500, 30.0, 33.0)], None)   # journal down after the exit
    upstream.stored = {}                                                      # and nothing stored
    read(upstream, tracker, at(D29, 6, 55), [row(500, 30.0, 33.0, overnight=500, close=33.0)], [])
    read(upstream, tracker, at(D29, 9, 20), [row(500, 30.0, 36.0, overnight=500, close=33.0)], [])
    body = tracker.positions(at(D29, 9, 20, 30), "open")
    net, leg_ = body["day"]["day_net"], body["items"][0]
    # T-3177: the earlier part is not in Kite's book, so it no longer blanks the day: 500 x (36 - 30), Kite's row
    assert net["gross"] == 3000.0 and net["version"] == "DAY_NET_V2"
    assert leg_["booked_earlier"] is None and leg_["open_pnl"] == 3000.0     # the leg's own unknown stays unknown, never 0
    assert "earlier session is unknown" in leg_["gross_since_entry_reason"] or leg_["gross_since_entry_basis"].startswith("ESTIMATE")


def test_tracker_headline_uses_each_legs_entry_and_keeps_the_m2m_move_apart(setup):  # noqa: F811
    """28 Oct shape: two legs carried from 27 Oct (entry 548.9 / 472.8, 27 Oct close 593.85 / 464.2), one opened and
    still open, one opened and closed. Since entry: A 65x(541.9-548.9) + 65x(541.9-461) = 4803.5, B 65x(418.75-472.8)
    = -3513.25, C -9750, D -2400 -> -10,859.75; M2M (V1 headline) -13,222.50."""
    tracker, upstream, _ = setup
    session_28_oct(tracker, upstream)
    body = tracker.positions(at28(15, 0, 2), "all")
    net = body["day"]["day_net"]
    by = {i["tradingsymbol"]: i for i in body["items"]}
    assert net["gross"] == round(sum(i["gross_since_entry"] for i in by.values()), 2) == -10859.75
    assert net["m2m"]["gross"] == round(sum(i["pnl_today"] for i in by.values()), 2) == -13222.5
    assert net["value"] == round(-10859.75 - net["charges"], 2) == -11030.89


def test_a_row_kept_before_v2_is_served_as_it_was_and_says_its_older_basis(setup):  # noqa: F811
    tracker, upstream, _ = setup
    session_28_oct(tracker, upstream, last=at28(15, 45))
    tracker.positions(at28(15, 45, 1), "all")
    with tracker.repo.connect() as conn:
        conn.execute("UPDATE personal_day_net SET payload=? WHERE session='2026-10-28'",
                     ('{"version": "DAY_NET_V1", "value": -13393.64, "legs": 4}',))
    net = tracker.positions(at28(15, 45) + timedelta(hours=10), "open")["day"]["day_net"]
    assert net["value"] == -13393.64 and net["version"] == "DAY_NET_V1"
    assert net["label"] == "Closed · 28 Oct · older basis: move from the previous close"


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_segment_generic_since_entry_is_directional(side):
    sign = 1 if side == "BUY" else -1
    out = fills_basis.day_net([leg("x", sign * 500.0, sign * 200.0, 10.0, status="OPEN", unreal_today=sign * 200.0)])
    assert out["value"] == round(sign * 500.0 - 10.0, 2)
