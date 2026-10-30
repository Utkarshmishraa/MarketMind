"""T-407: the audited repair of carried legs stored by the old code (helpers kept for trade_tracker.holdings_sale_repair;
trade_tracker.carry_repair). One record per carried leg, figures from the leg's fills across sessions, the duplicate
kept as SUPERSEDED and never counted; exact plan, one transaction, idempotent."""
import json
import sqlite3
from datetime import datetime, timedelta

import pytest

from trade_tracker import carry_repair
from trade_tracker.personal_trades import PersonalTracker
from trade_tracker.storage import TradeRepository
from trade_tracker.tests.test_personal_trades import IST, NOW, fill

KEY = "NFO|APLAPOLLO26OCT2140PE|NRML"
D1 = NOW - timedelta(days=1)


def _rec(rid, session, first_seen, **kw):
    base = {"id": rid, "position_key": KEY, "source": "PERSONAL", "tradingsymbol": "APLAPOLLO26OCT2140PE",
            "exchange": "NFO", "product": "NRML", "kind": "OPTION", "lot_size": 350, "side": "BUY",
            "session_date": session.date().isoformat(), "first_seen": first_seen.isoformat(), "levels": None}
    base.update(kw)
    return base


def _legacy_state(tmp_path, dup_realised=-3500.0):
    """What the old code left (live 8 Oct, 22550 CE): the D-1 record (re-entry, leg 2) closed and reopened at the
    first sync of D with an unknown P&L, and a carried record of D priced from Kite pnl."""
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    tracker = PersonalTracker(repo)
    tracker.initialize()
    keep = _rec("keep", D1, D1 + timedelta(minutes=10, seconds=5), status="CLOSED", leg_no=2, carried=False,
                opened_at=(D1 + timedelta(minutes=10)).isoformat(), opened_at_basis="FIRST_FILL", quantity=350,
                entry_price=100.0, avg_price=100.0, realised=None, pnl_basis="UNKNOWN_NO_FILLS",
                exit_price=95.0, exit_price_basis="LAST_POLLED_LTP", closed_at=NOW.isoformat())
    dup = _rec("dup", NOW, NOW, status="CLOSED", leg_no=1, carried=True, opened_at=None,
               opened_at_basis="CARRIED_FROM_EARLIER_SESSION", quantity=350, closed_quantity=350, entry_price=100.0,
               avg_price=100.0, exit_price=90.0, realised=dup_realised, pnl_basis="FILLS_FIFO_V1",
               carry_basis="DERIVED_FROM_KITE_PNL", closed_at=(NOW + timedelta(minutes=5)).isoformat())
    with repo.connect() as conn:
        for p in (keep, dup):
            tracker._save(conn, p, NOW)
    fills = [fill("BUY", 350, 95.0, D1, "y1"), fill("SELL", 350, 97.0, D1 + timedelta(minutes=5), "y2"),
             fill("BUY", 350, 100.0, D1 + timedelta(minutes=10), "y3"),
             fill("SELL", 350, 90.0, NOW + timedelta(minutes=5), "s")]
    return repo, tracker, fills


def _plan(repo, fills):
    with repo.connect() as conn:
        return carry_repair.build_plan(carry_repair.load_records(conn), fills, NOW.isoformat())


def _apply(repo, plan):
    with repo.connect() as conn:
        conn.isolation_level = None
        out = carry_repair.apply_plan(conn, plan, NOW.isoformat())
        return out, carry_repair.verify(conn, plan)


def _rows(repo):
    with repo.connect() as conn:
        return {r["id"]: (r["status"], json.loads(r["payload"]))
                for r in conn.execute("SELECT id, status, payload FROM personal_positions")}


def test_plan_keeps_one_record_with_fills_figures_and_supersedes_the_duplicate(tmp_path):
    repo, tracker, fills = _legacy_state(tmp_path)
    before = tracker.closed_trades(D1.date(), NOW.date())
    # the fixed code already hides the unknown copy (T-405 view rule); the stored data is still wrong until repaired
    assert [i["id"] for i in before["items"]] == ["dup"] and before["superseded"] == ["keep"]
    plan = _plan(repo, fills)
    pair = plan["pairs"][0]
    assert pair["ok"] and pair["carried_quantity"] == 350 and pair["leg_realised"] == -3500.0
    assert [c["evidence"] for c in pair["kite_checks"]] == ["Kite pnl of the flat row on D (carried record)"]
    assert [(c["id"], c["role"]) for c in plan["changes"]] == [("keep", "KEEP"), ("dup", "SUPERSEDE")]
    assert _rows(repo)["keep"][0] == "CLOSED"                                     # dry run: nothing written

    out, bad = _apply(repo, plan)
    assert out == {"applied": ["keep", "dup"], "skipped": []} and bad == []
    rows = _rows(repo)
    status, keep = rows["keep"]
    assert status == "CLOSED" and keep["realised"] == -3500.0 and keep["entry_price"] == 100.0
    assert keep["exit_price"] == 90.0 and keep["leg_no"] == 1 and keep["carried_into"] == NOW.date().isoformat()
    assert keep["carry_in"]["from_leg_no"] == 2 and keep["repaired"]["from"]["pnl_basis"] == "UNKNOWN_NO_FILLS"
    assert [f["trade_id"] for f in keep["fill_list"]] == ["y3", "s"]
    assert rows["dup"][0] == "SUPERSEDED" and rows["dup"][1]["superseded"]["by"] == "keep"
    assert rows["dup"][1]["realised"] == -3500.0                                  # old values kept
    after = tracker.closed_trades(D1.date(), NOW.date())
    assert [(i["id"], i["gross_pnl"]) for i in after["items"]] == [("keep", -3500.0)]
    view = tracker.positions(NOW + timedelta(minutes=6), "all")
    assert [i["id"] for i in view["items"]] == ["keep"] and view["day"]["trades"] == 1
    assert view["day"]["realised_since_entry"] == -3500.0 and view["day"]["entries_today"] == 0
    # T-539: the audited repair kept no previous close, so today's figure is unknown with its reason, never a guess
    assert view["day"]["realised"] is None and "before the day basis was kept" in view["day"]["pnl_day_reason"]


def test_apply_is_idempotent_and_a_second_plan_is_empty(tmp_path):
    repo, _, fills = _legacy_state(tmp_path)
    plan = _plan(repo, fills)
    _apply(repo, plan)
    out, bad = _apply(repo, plan)
    assert out == {"applied": [], "skipped": ["keep", "dup"]} and bad == []
    again = _plan(repo, fills)
    assert again["changes"] == [] and again["already_repaired"] == ["keep"]


def test_apply_refuses_a_changed_plan_or_a_changed_row_and_changes_nothing(tmp_path):
    repo, tracker, fills = _legacy_state(tmp_path)
    plan = _plan(repo, fills)
    tampered = json.loads(json.dumps(plan))
    tampered["changes"][0]["after"] = tampered["changes"][0]["after"].replace("-3500.0", "-1.0")
    with pytest.raises(ValueError, match="checksum"):
        _apply(repo, tampered)
    with repo.connect() as conn:                                   # the Tracker rewrote the duplicate meanwhile
        status, dup = _rows(repo)["dup"]
        dup["note"] = "touched"
        tracker._save(conn, dup, NOW)
    before = _rows(repo)
    with pytest.raises(ValueError, match="changed since the plan"):
        _apply(repo, plan)
    assert _rows(repo) == before                                   # one transaction: the KEEP row was rolled back


def test_a_pair_whose_fills_disagree_with_kite_is_refused(tmp_path):
    repo, _, fills = _legacy_state(tmp_path, dup_realised=-3000.0)
    plan = _plan(repo, fills)
    assert not plan["pairs"][0]["ok"] and "Kite" in plan["pairs"][0]["reason"] and plan["changes"] == []


def test_a_pair_whose_earlier_fills_never_reach_flat_is_refused(tmp_path):
    """22600 CE on 6 Oct had a MIS->NRML conversion (an NRML sell with no NRML buy): walking back must reach flat
    inside the kept record's session, otherwise nothing is planned."""
    repo, _, fills = _legacy_state(tmp_path)
    fills = [f for f in fills if f["trade_id"] != "y3"]
    plan = _plan(repo, fills)
    assert not plan["pairs"][0]["ok"] and plan["changes"] == []


def test_read_only_connection_never_writes(tmp_path):
    repo, _, _ = _legacy_state(tmp_path)
    conn = carry_repair.connect_ro(tmp_path / "tracker.sqlite3")
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("UPDATE personal_positions SET status='X'")
    finally:
        conn.close()


def test_plan_dates_use_ist_sessions():
    assert carry_repair._day(datetime(2026, 10, 7, 20, 0, tzinfo=IST).isoformat()) == "2026-10-07"
