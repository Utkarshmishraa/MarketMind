"""T-2873: each family row of the Backtest page carries the owner go-live switch beside its readiness, READ ONLY and OFF
by default, from the existing gate store: ON only for a CERTIFIED holdout verdict with the owner's approval reference
and no newer withdraw / suspend / rollback. Before, the rows had no such field (only ``approval``, which ignored an
owner withdraw). Nothing here writes or approves. Fixture rows; no clock, no network."""
from __future__ import annotations

from backtest.core.manifest import go_live_switch
from ideas import backtest_summary as bs

CERT = {"family": "STAGED_BREAKOUT", "side": "CE", "market_regime": "ALL", "layer": "REAL_OPTION|minute",
        "verdict": "CERTIFIED", "evaluated_at": "2026-11-01T10:00:00", "approval_ref": None, "approved_at": None}


def test_off_by_default_and_never_on_without_the_owner():
    assert go_live_switch(None)["switch"] == "OFF"
    got = go_live_switch(CERT)
    assert got["switch"] == "OFF" and got["certified"] is True and got["missing"] == "the owner's approval reference"
    failed = go_live_switch({**CERT, "verdict": "FAILED", "approval_ref": "owner 1 Nov"})
    assert failed["switch"] == "OFF" and failed["missing"] == "a CERTIFIED holdout verdict"
    assert got["read_only"] is True


def test_on_with_the_owners_reference_and_off_again_after_a_withdraw():
    approved = {**CERT, "approval_ref": "owner chat 2 Nov", "approved_at": "2026-11-02T09:00:00"}
    on = go_live_switch(approved)
    assert on["switch"] == "ON" and on["owner_approved"] is True and on["approval_ref"] == "owner chat 2 Nov"
    withdraw = {"action": "WITHDRAW", "at": "2026-11-03T09:00:00", "reason": "drawdown"}
    off = go_live_switch(approved, withdraw)
    assert off["switch"] == "OFF" and off["owner_hold"] == "WITHDRAWN" and "drawdown" in off["missing"]
    older = {"action": "WITHDRAW", "at": "2026-11-01T09:00:00", "reason": "before the approval"}
    assert go_live_switch(approved, older)["switch"] == "ON"


def _cell():
    return {"scope": "UNIVERSE", "family": "STAGED_BREAKOUT", "side": "CE", "n": 10, "expectancy": 5.0,
            "t1_rate": 0.5, "regime_key": "RANGE|NORMAL|ALIGNED"}


def test_the_family_row_carries_the_switch_beside_its_readiness():
    [row] = bs.summarize([_cell()], [CERT])
    assert row["owner_go_live"]["switch"] == "OFF" and row["certification"] == "CERTIFIED"
    approved = {**CERT, "approval_ref": "owner chat 2 Nov", "approved_at": "2026-11-02T09:00:00"}
    [row] = bs.summarize([_cell()], [approved])
    assert row["approval"] == "APPROVED" and row["owner_go_live"]["switch"] == "ON"
    seen = []
    [row] = bs.summarize([_cell()], [approved], owner_action=lambda c: seen.append(c["layer"]) or
                         {"action": "SUSPEND", "at": "2026-11-04T09:00:00", "reason": "review"})
    assert seen == ["REAL_OPTION|minute"] and row["owner_go_live"]["switch"] == "OFF"


def test_a_recent_only_row_is_off():
    recent = {"state": "OK", "windows": {"60": {"sessions": 60}}, "minimum": {},
              "families": {"PULLBACK|BUY": {"deciding": {"layer": "EQUITY|15minute", "trades": 8, "expectancy_rs": 1.0,
                                                         "t1_rate": 0.5, "sessions": 6, "enough": False}}}}
    [row] = bs.recent_only_rows([], recent)
    assert row["owner_go_live"]["switch"] == "OFF"
