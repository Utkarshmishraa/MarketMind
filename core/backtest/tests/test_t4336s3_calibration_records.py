"""T-4336 stage 3 S9: the owner's advisory limits, the alert hold and the dry-run book read from RECORDED rows. SIMULATED rows in an in-memory
database with the tables' real columns; fails on the old code (no such tool)."""
from __future__ import annotations

import json
import sqlite3

from backtest.tools import calibration_records as cr


def journal_db(legs):
    conn = sqlite3.connect(":memory:")
    conn.execute("create table personal_positions (id integer primary key, status text, opened_at text, closed_at text, payload text)")
    for opened, closed, pnl, under, side in legs:
        conn.execute("insert into personal_positions (status, opened_at, closed_at, payload) values ('CLOSED', ?, ?, ?)",
                     (opened, closed, json.dumps({"leg_pnl": pnl, "underlying": under, "option_type": side})))
    return conn


def test_a_leg_is_flagged_after_a_loss_within_the_window_a_streak_and_a_flip():
    # one session (UTC times: 04:00 = 09:30 IST): loss A (CE) 04:00-04:10, then B opens 04:20 (10 min after the loss), a PE on the same underlying
    conn = journal_db([("2026-10-15T04:00:00+00:00", "2026-10-15T04:10:00+00:00", -500.0, "A", "CE"),
                       ("2026-10-15T04:20:00+00:00", "2026-10-15T04:30:00+00:00", -200.0, "A", "PE"),
                       ("2026-10-15T06:30:00+00:00", "2026-10-15T06:40:00+00:00", 900.0, "B", "CE")])
    rows = cr.legs(conn)
    f = cr.flags(rows)
    assert f["after a loss within 15 min"] == [False, True, False]        # the second leg opened 10 minutes after a loss; the third 2 hours after
    assert f["flip within 15 min"] == [False, True, False]                # the second leg is the other side of the same underlying
    assert f["after 2 losses in a row"] == [False, False, True]           # the third leg follows two losses (but 2 hours later: a streak has no window)
    assert f["after a loss within 90 min"] == [False, True, False]


def test_a_group_under_thirty_legs_is_insufficient_and_a_big_one_is_measured_not_judged():
    rows = [{"pnl": float(i % 5) - 2.0 + (1.5 if i % 2 == 0 else 0.0), "session": f"2026-10-{15 + i % 8}"} for i in range(120)]
    flagged = [i % 2 == 0 for i in range(120)]
    out = cr.compare(rows, flagged, boot=200)
    assert out["verdict"] == "EFFECT_MEASURED" and out["n_flagged"] == out["n_other"] == 60 and out["ci95"][0] <= out["difference"] <= out["ci95"][1] and out["difference"] > 0
    assert cr.compare(rows[:40], [i < 5 for i in range(40)], boot=200)["verdict"] == "INSUFFICIENT"


def test_the_alert_hold_counts_the_alerts_withdrawn_within_t_seconds():
    conn = sqlite3.connect(":memory:")
    conn.execute("create table alerts (alert_id text, kind text, first_fired_at text)")
    conn.execute("create table alert_events (alert_id text, at text, action text)")
    for aid, kind, gone in (("1", "NEW_IDEA", 2), ("2", "READY_TO_TAKE", 20), ("3", "NEW_IDEA", None), ("4", "TIME_EXIT", 1)):
        conn.execute("insert into alerts values (?, ?, '2026-10-15T04:00:00+00:00')", (aid, kind))
        if gone is not None:
            conn.execute("insert into alert_events values (?, ?, 'RESOLVED')", (aid, f"2026-10-15T04:00:{gone:02d}+00:00"))
    out = cr.alert_lifecycle(conn)
    assert out["alerts"] == 3                                     # a kind that never sounds (TIME_EXIT) is not counted
    assert out["withdrawn_within_seconds"]["3"]["alerts"] == 1 and out["withdrawn_within_seconds"]["30"]["alerts"] == 2
    assert out["verdict"] == "EFFECT_MEASURED"


def test_the_dry_run_book_is_insufficient_until_twenty_orders_have_a_send_time():
    conn = sqlite3.connect(":memory:")
    conn.execute("create table dry_run_orders (outcome text, reason text, planned_at text, send_at text, slippage_points real)")
    conn.execute("insert into dry_run_orders values ('REFUSED', 'NOT_BUILDABLE', '2026-11-18T09:30:00+05:30', null, null)")
    conn.execute("insert into dry_run_orders values ('SIMULATED', null, '2026-11-18T09:30:00+05:30', '2026-11-18T09:30:00+05:30', 0.0)")
    out = cr.dry_run(conn)
    assert out["orders"] == 2 and out["outcomes"] == {"REFUSED": 1, "SIMULATED": 1} and out["verdict"] == "INSUFFICIENT"
