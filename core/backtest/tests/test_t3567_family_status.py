"""T-3567 (owner 14 Nov 2026, "why unmapped"): the gate printout (cli.gate_report) and certify's cell report showed
UNMAPPED for the replayed families TRIAL_NIFTY_ORB60, TRIAL_NIFTY_GAPDOWN_GO, TRIAL_BANKNIFTY_ST30 and
INTRADAY_44EMA_PULLBACK: config/strategies.yaml has no row for them. Now every engine family (backtest.yaml
engine.families) has one status from gate_store.family_status (the library row, else UNPROVEN), and a family the
library does not list can never be eligible (certify and the family ladder require PUBLISHED_PRIOR). Real config, a
fake store; no data root."""
from __future__ import annotations

from backtest.core import certify, cli, gate_store, load_config
from ideas import family_ladder
from ideas.ideas.paper_trials import TRIALS

UNLISTED = ("TRIAL_NIFTY_ORB60", "TRIAL_NIFTY_GAPDOWN_GO", "TRIAL_BANKNIFTY_ST30", "INTRADAY_44EMA_PULLBACK")


def engine_families() -> list[str]:
    return list((load_config().get("engine") or {}).get("families") or [])


def test_every_engine_family_has_a_status():
    library = gate_store.load_strategies()
    assert set(UNLISTED) <= set(engine_families())
    for family in engine_families():
        assert gate_store.family_status(library, family) in gate_store.STATUSES, family


def test_an_unlisted_family_is_unproven_never_published():
    library = gate_store.load_strategies()
    for family in [*UNLISTED, *(t.family for t in TRIALS), "NOT_A_FAMILY", None]:
        assert gate_store.family_status(library, family) == "UNPROVEN", family
    # a malformed row never reads as published either
    assert gate_store.family_status({"families": {"X": {"status": "PROVEN"}}}, "X") == "UNPROVEN"
    assert gate_store.family_status({"families": {"X": {"status": "PUBLISHED_PRIOR"}}}, "X") == "PUBLISHED_PRIOR"


def cell(family):
    return {"scope": "UNIVERSE", "family": family, "side": "CE", "layer": "REAL_OPTION|minute", "regime_key": "ALL",
            "n": 500, "expectancy": 900.0, "ci_low": 100.0, "ci_high": 1500.0, "p_value": 0.001,
            "wf_positive_share": 0.9, "wf_folds": 10}


def test_the_gate_printout_says_unproven_not_unmapped():
    library = gate_store.load_strategies()
    result = {"cells": [cell(f) for f in UNLISTED], "as_of": None, "trials": 4, "trades_used": 2000, "folds": None}
    text = cli.gate_report(result, [], "v1", library, gate_store.CONFIG_DIR)
    assert "UNMAPPED" not in text and text.count("[UNPROVEN]") == len(UNLISTED)


class Store:
    """A gate store whose every cell is CERTIFIED and owner-approved: only the family status may stop promotion."""

    def cells(self, version):
        return [cell(f) for f in UNLISTED]

    def certification(self, family, side, market, layer, version):
        return {"verdict": certify.CERTIFIED, "approval_ref": "owner-test"}


def test_a_trial_never_promotes_in_certify_or_the_ladder():
    library = gate_store.load_strategies()
    gate = {"layers": {"OPTION": "REAL_OPTION|minute"}, "min_trades": 1}
    rows = certify.cell_report(Store(), "v1", gate, library)
    assert rows and all(r["family_status"] == "UNPROVEN" for r in rows)
    passing = [{**r, "thresholds": "PASS"} for r in rows]          # even with every threshold met
    assert all(r["certification"] == certify.CERTIFIED and r["approval"] == "APPROVED" for r in passing)
    text = certify.format_report({"cells": passing, "config_version": "v1"})
    assert "policy-eligible (thresholds + certified + owner approved) 0" in text
    for family in UNLISTED:
        cert = {"verdict": "CERTIFIED", "approval_ref": "owner-test"}
        assert family_ladder.step_of(gate_store.family_status(library, family), cert, None) == family_ladder.RESEARCH
    certs = [{"family": f, "side": "CE", "market_regime": "ALL", "verdict": "CERTIFIED",
              "approval_ref": "owner-test"} for f in UNLISTED]
    out = family_ladder.evaluate([], certs, library, {}, {})
    assert out["families"] and {r["step"] for r in out["families"]} == {family_ladder.RESEARCH}
