"""T-3775 slice (roadmap Phase 1, design V-21): awareness snapshots, the evidence store of what MarketMind showed at the
moments of the owner's own trades. Fails on the old code: there was no such store (the entry's plan, the alerts shown and
the exit were only reconstructable from later state). Every value is SIMULATED (the mocked server and ideas service of
test_personal_trades), a fixed clock, no Kite, no network, no orders."""
from __future__ import annotations

import ast
import json
import logging
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest

from trades import awareness
from trades.tests.test_personal_trades import NOW, fill, run, setup, sync   # noqa: F401  (the fixture and the helpers)

CORE = Path(awareness.__file__).resolve().parents[1]


def snapshots(repo, position_id=None):
    with repo.connect() as conn:
        rows = conn.execute("SELECT moment, discriminator, at, params_hash, facts_json, position_id FROM awareness_snapshots "
                            "ORDER BY seq").fetchall()
    return [dict(zip(("moment", "discriminator", "at", "params_hash", "facts", "position_id"),
                     (r[0], r[1], r[2], r[3], json.loads(r[4]), r[5]))) for r in rows
            if position_id is None or r[5] == position_id]


def test_entry_plan_and_exit_are_each_stored_once_with_what_was_on_show(setup):
    tracker, upstream, repo = setup
    run(sync(upstream, tracker, NOW))
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))   # a second pass never writes the entry again
    [entry] = snapshots(repo)
    assert entry["moment"] == "ENTRY" and entry["facts"]["position"]["tradingsymbol"] == "APLAPOLLO26OCT2140PE"
    assert entry["facts"]["position"]["side"] == "BUY" and entry["facts"]["position"]["quantity"] == 700
    assert entry["facts"]["price"]["ltp"] == 52.0 and entry["facts"]["state_line"]
    assert "alerts" not in entry["facts"] and entry["params_hash"]
    pid = entry["position_id"]

    assert tracker.record_awareness(NOW + timedelta(minutes=2)) == 1       # the plan is on screen by now
    assert tracker.record_awareness(NOW + timedelta(minutes=3)) == 0       # once
    plan = snapshots(repo)[1]
    assert plan["moment"] == "PLAN" and plan["facts"]["plan"]["levels"]["stop"] == 42.0
    assert plan["facts"]["plan"]["levels"]["targets"] == [60.0, 65.0, 72.0]
    assert plan["facts"]["plan"]["levels"]["method"] == "staged.staged_levels"

    upstream.ltp = 61.0
    run(sync(upstream, tracker, NOW + timedelta(minutes=5)))
    upstream.open = False
    upstream.fills = [fill("BUY", 700, 51.0, NOW, "t1"), fill("SELL", 700, 60.0, NOW + timedelta(minutes=29), "t2")]
    run(sync(upstream, tracker, NOW + timedelta(minutes=30)))
    moments = [s["moment"] for s in snapshots(repo, pid)]
    assert moments == ["ENTRY", "PLAN", "EXIT"]
    exit_ = snapshots(repo, pid)[-1]
    assert exit_["facts"]["exit"]["price"] == 60.0 and exit_["facts"]["exit"]["basis"] == "FILLS_AVERAGE_EXIT"
    shown = [a["type"] for a in exit_["facts"]["alerts"]]
    assert "PERSONAL_OPENED" in shown and "TARGET_1_HIT" in shown and shown[-1] == "PERSONAL_CLOSED"

    # the trade file carries the evidence: the snapshots, the plan it entered with against what he did
    body = tracker.closed_trade(pid)
    shown = body["awareness"]
    assert [s["moment"] for s in shown["snapshots"]] == ["ENTRY", "PLAN", "EXIT"] and "evidence" in shown["label"].lower()
    outcome = shown["outcome"]
    assert outcome["r_multiple"] == 1.0 and outcome["left"] == "at_target" and outcome["targets_reached"] == 1
    assert outcome["stop_reached"] is False and outcome["alerts_shown"] >= 3


def test_the_store_is_append_only(setup):
    tracker, upstream, repo = setup
    run(sync(upstream, tracker, NOW))
    with repo.connect() as conn:
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute("UPDATE awareness_snapshots SET facts_json='{}'")
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute("DELETE FROM awareness_snapshots")
    assert len(snapshots(repo)) == 1


def test_a_leg_with_no_entry_snapshot_is_never_given_a_late_plan_snapshot(setup):
    """A leg opened before this store existed: nothing was recorded at its entry, so nothing is made up for it later."""
    tracker, upstream, repo = setup
    pos = {"id": "old1", "levels": {"stop": 42.0, "targets": [60.0]}, "position_key": "NFO|X|NRML"}
    with repo.connect() as conn:
        assert awareness.plan_pending(conn, [pos]) == []


def test_params_hash_follows_the_rules_that_made_the_plan():
    base = {"id": "p", "position_key": "NFO|X|NRML", "levels": {"method": "m", "config_version": "v1"}}
    same = awareness.params_hash(base, {"code_commit": "c1", "config_id": "k1"})
    assert same == awareness.params_hash({**base}, {"code_commit": "c1", "config_id": "k1"})
    assert same != awareness.params_hash({**base, "levels": {"method": "m", "config_version": "v2"}},
                                         {"code_commit": "c1", "config_id": "k1"})
    assert same != awareness.params_hash(base, {"code_commit": "c2", "config_id": "k1"})


@pytest.mark.parametrize("side,entry,exit_,stop,targets,left,r,reached", [
    ("BUY", 51.0, 60.0, 42.0, [60.0, 65.0], "at_target", 1.0, 1),
    ("BUY", 51.0, 55.0, 42.0, [60.0, 65.0], "between", 0.44, 0),      # left before the plan's own exits
    ("BUY", 51.0, 40.0, 42.0, [60.0], "past_stop", -1.22, 0),          # held through the stop
    ("SELL", 100.0, 90.0, 110.0, [90.0, 80.0], "at_target", 1.0, 1),   # a sold leg: down is the way it wants to go
    ("SELL", 100.0, 112.0, 110.0, [90.0], "past_stop", -1.2, 0),
    ("BUY", 51.0, 60.0, None, [60.0], "unknown", None, None),          # a price of the plan missing: never guessed
])
def test_plan_outcome_reads_the_exit_against_the_plan_from_prices_only(side, entry, exit_, stop, targets, left, r, reached):
    got = awareness.plan_outcome(side=side, entry=entry, exit_price=exit_, stop=stop, targets=targets)
    assert got["left"] == left and got["r_multiple"] == r and got["targets_reached"] == reached
    assert "prices only" in got["basis"]


def test_a_failed_write_is_logged_and_never_stops_the_tracking(caplog):
    bare = sqlite3.connect(":memory:")      # no awareness table here
    pos = {"id": "p", "position_key": "NFO|X|NRML", "tradingsymbol": "X", "side": "BUY", "quantity": 1}
    with caplog.at_level(logging.WARNING, logger="trades.personal_trades"):
        assert awareness.record_safely(bare, pos, "ENTRY", NOW) is False
    assert any("awareness_snapshot_failed" in r.getMessage() and "OperationalError" in r.getMessage() for r in caplog.records)
    with pytest.raises(ValueError):
        awareness.facts_of(pos, "SKIPPED")      # a moment the store does not know is refused, not stored


def test_one_writer_per_store_and_no_order_call():
    """Only trades/awareness.py writes the table (its schema is in migration 20 of trades/migrations.py); nothing in
    the module places, modifies or cancels an order."""
    writers = []
    for path in CORE.rglob("*.py"):
        if "tests" in path.parts or path.name == "awareness.py":
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "awareness_snapshots" in text and ("INSERT" in text or "UPDATE" in text or "DELETE" in text):
            writers.append(str(path.relative_to(CORE)))
    assert writers == []
    tree = ast.parse(Path(awareness.__file__).read_text(encoding="utf-8"))
    called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
              for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert not called & {"place_order", "modify_order", "cancel_order"}
