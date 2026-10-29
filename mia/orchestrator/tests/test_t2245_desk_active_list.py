"""T-2245: view=desk open-position rows carry only fields some script in mia/web reads.

Root cause (live 29 Oct 2026 13:36): a position row is 5-10 KB (`active` 44,704 B for 5 positions); about a fifth of it
is fields no web script reads. A position has no detail read on open, so only those can go
(read_views.DESK_ACTIVE_LIST_CUT). Which positions are listed, and every other lane, never change (T-1972).
Every value SIMULATED. No Kite, no network, no orders."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from orchestrator.ideas import read_views
from orchestrator.tests.test_t2243_desk_held_list import BUDGET_BYTES, LANES, result_with

WEB = Path(__file__).resolve().parents[2] / "web"


def position(n: int) -> dict:
    cut = read_views.DESK_ACTIVE_LIST_CUT
    row = {"key": f"k{n}", "position_id": f"p{n}", "tradingsymbol": f"SIM{n}26NOV900CE", "ltp": 9.1, "closing": False,
           "avg_price": 8.55, "current_stop": 8.25, "stop": 8.25, "targets": [10.0, 11.0], "quantity": 1450,
           "link": {"idea_id": f"i{n}", "entered_at": "2026-10-29T07:23:23+00:00"},
           "alerts": [{"type": "TRAIL_MOVED", "at": "2026-10-29T08:05:46+00:00", "price": 9.25, "message": "m" * 150,
                       "latency_seconds": 0.9, "retired": False, "retired_label": None}]}
    for k in cut[""]:
        row[k] = {"filler": "x" * 200}
    for block, keys in cut.items():
        if block:
            row[block] = {**{k: "x" * 120 for k in keys}, "state": "OK", "reason": "r", "active": [], "basis": "BEST_BID",
                          "side": "bid", "price": 9.1, "value": 13195.0, "headline": "Hold", "action": "HOLD",
                          "stop": 8.25, "risk_at_stop": 583.25, "mis_note": "NRML", "carry": {"sessions_left": 17}}
    return row


def with_positions(n_pos: int, n_held: int) -> dict:
    result = result_with(n_held)
    result["active"] = [position(i) for i in range(n_pos)]
    return result


def desk(result: dict) -> dict:
    return json.loads(read_views.render_monitor(copy.deepcopy(result), "desk")[0])


def test_ten_positions_and_150_held_fit_the_budget():
    body = read_views.render_monitor(copy.deepcopy(with_positions(10, 150)), "desk")[0]
    print(f"T-2245 view=desk, 10 positions + 150 held: {len(body)} B")
    assert len(body) < BUDGET_BYTES


def test_fields_the_list_reads_stay_and_the_cut_ones_go():
    result = with_positions(3, 30)
    new = desk(result)["active"]
    full = json.loads(read_views.render_monitor(copy.deepcopy(result), None)[0])["active"]
    assert [r["key"] for r in new] == [r["key"] for r in full] == ["k0", "k1", "k2"]
    cut = read_views.DESK_ACTIVE_LIST_CUT
    for row, was in zip(new, full):
        for k in cut[""]:
            assert k not in row and k in was
        for block, keys in cut.items():
            if not block:
                continue
            assert not set(keys) & set(row[block]) and set(keys) <= set(was[block])
            kept = {k: v for k, v in was[block].items() if k not in keys}
            assert row[block] == kept
        rest = {k: v for k, v in was.items() if k not in cut[""] and k not in cut and k != "alerts"}
        assert {k: row[k] for k in rest} == rest
        assert row["alerts"][0]["type"] == "TRAIL_MOVED" and "latency_seconds" not in row["alerts"][0]


def test_every_lane_lists_the_same_rows_before_and_after():
    result = with_positions(4, 30)
    q = result["queue"]
    q["items"] = [dict(q["held"][0], event_id="it1", status="PENDING_APPROVAL")]
    before = {lane: [r["event_id"] for r in q[lane]] for lane in LANES}
    got = desk(result)["queue"]
    for lane in LANES:
        assert [r["event_id"] for r in got[lane]] == before[lane], lane


def test_no_web_script_reads_a_cut_field():
    """If a script starts reading one, this fails: take it out of DESK_ACTIVE_LIST_CUT first."""
    names = set(read_views.DESK_ACTIVE_ALERT_CUT)
    for keys in read_views.DESK_ACTIVE_LIST_CUT.values():
        names |= set(keys)
    text = ""
    for root in ("lib", "components", "app"):
        for p in (WEB / root).rglob("*"):
            if p.suffix in (".js", ".jsx", ".ts", ".tsx", ".mjs") and "node_modules" not in p.parts \
                    and "test" not in p.name.lower():
                text += p.read_text(encoding="utf-8", errors="ignore") + "\n"
    for name in sorted(names):
        hit = re.search(r"\b" + re.escape(name) + r"\b", text)
        assert hit is None, f"mia/web reads {name!r}"
