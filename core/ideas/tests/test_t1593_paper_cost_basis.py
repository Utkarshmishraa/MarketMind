"""T-1593 (owner approved 24 Oct 2026): the paper-cost spread fallback is the measured ~0.9 % per side for NEW paper
trades (sessions from 26 Oct 2026), past paper P&L is not rewritten, and each row says its cost basis version.

Old behaviour: every paper row of every session used costs.yaml's 0.5 % fallback (the paper ledger looked 0.21-0.28 R
too good per trade below 500 lots OI, local-data/perf/liquidity-calibration-2026-10-24.md), and nothing in a row told
which cost basis priced it; config/paper_ledger.yaml and paper_ledger.cost_base did not exist. SIMULATED fixtures."""
from __future__ import annotations

import pytest
import yaml

from ideas import held_track as ht
from ideas import paper_ledger as pl
from ideas.tests.test_t1588_held_track import held_ledger_row
from option_charges import load_costs

COSTS = load_costs()
OLD, NEW = "2026-10-23", "2026-10-26"


def item(session: str) -> dict:
    """One entered, closed option BUY idea with no recorded quote: FALLBACK entry, CANDLE exit (both unquoted)."""
    return {"idea_id": f"I-{session}", "side": "BUY", "kind": "OPTION", "symbol": "X", "tradingsymbol": "X26NOV100CE",
            "entry": 100.0, "stop": 90.0, "targets": [120.0], "levels_valid": True, "lot_size": 50.0,
            "entry_at": f"{session}T10:00:00+05:30", "exit_at": f"{session}T11:00:00+05:30",
            "exit_type": "STOP_HIT", "outcome": "STOP_FIRST", "exit_price": 90.0,
            "exit_fill": {"price": 90.0, "basis": "CANDLE", "label": None}}


def test_the_measured_fallback_is_in_its_own_config_with_its_start_session():
    data = yaml.safe_load(pl.PAPER_COSTS_PATH.read_text(encoding="utf-8"))
    assert data["cost_bases"][0] == {"version": "paper_costs/2", "from_session": NEW,
                                     "fallback_pct_of_premium_per_side": 0.9}
    assert data["cost_bases"][1] == {"version": "paper_costs/3", "from_session": "2026-11-08", "friction_table": True}
    assert COSTS["slippage"]["fallback_pct_of_premium_per_side"] == 0.5, "costs.yaml (backtest library) is unchanged"
    assert pl.cost_base(OLD) is None
    assert pl.cost_base(NEW)["version"] == "paper_costs/2"
    assert pl.cost_base("2026-11-06")["fallback_pct_of_premium_per_side"] == 0.9
    assert pl.cost_base("2026-11-30")["friction_table"] is True


def test_new_sessions_pay_the_measured_fallback_and_past_sessions_keep_theirs():
    old = pl.paper_row(item(OLD), OLD, COSTS, None)
    new = pl.paper_row(item(NEW), NEW, COSTS, None)
    assert old["entry_fill_basis"] == new["entry_fill_basis"] == "FALLBACK"
    assert old["exit_fill_basis"] == new["exit_fill_basis"] == "CANDLE"
    assert old["gross_rupees_1_lot"] == new["gross_rupees_1_lot"] == -500.0
    # slippage 0.5 % -> 0.9 % of premium per side on 1 lot of 50: (100 + 90) x 50 x 0.4 % = Rs 38 more
    assert round(new["costs_rupees_1_lot"] - old["costs_rupees_1_lot"], 2) == 38.0
    assert new["net_r"] < old["net_r"]
    assert old["cost_basis"] == "costs.yaml fallback slippage", "a past row reads exactly as before T-1593"
    assert new["cost_basis"] == "costs.yaml fallback slippage; paper_costs/2 fallback 0.9 %/side"


def test_a_quoted_entry_new_row_is_labelled_too():
    quoted = {**item(NEW), "journal": {"at_alert": {"ask": 100.0, "bid": 99.0, "quote_as_of": f"{NEW}T10:00:05+05:30"}}}
    row = pl.paper_row(quoted, NEW, COSTS, None)
    assert row["entry_fill_basis"] == "ALERT_QUOTE"
    assert row["cost_basis"] == "costs.yaml quoted entry; paper_costs/2 fallback 0.9 %/side"


def test_the_run_costs_version_carries_the_paper_basis():
    assert pl.run_costs_version(COSTS, OLD) == COSTS["config_version"]
    assert pl.run_costs_version(COSTS, NEW) == f"{COSTS['config_version']}+paper_costs/2"
    assert pl.run_costs_version(None, NEW) is None


def test_the_held_track_uses_the_same_session_basis():
    old = ht.held_row(held_ledger_row(session=OLD), {"modelled": {}}, None, COSTS, 2.0)
    new = ht.held_row(held_ledger_row(session=NEW), {"modelled": {}}, None, COSTS, 2.0)
    assert old["cost_basis"] == "costs.yaml entry fallback, exit candle"
    assert new["cost_basis"] == "costs.yaml entry fallback, exit candle; paper_costs/2 fallback 0.9 %/side"
    assert new["costs_rupees_1_lot"] > old["costs_rupees_1_lot"]


def test_an_unreadable_paper_cost_file_never_fakes_a_rupee_figure(monkeypatch, tmp_path):
    broken = tmp_path / "paper_ledger.yaml"
    broken.write_text("cost_bases: [{version: x}]\n", encoding="utf-8")
    monkeypatch.setattr(pl, "PAPER_COSTS_PATH", broken)
    with pytest.raises(KeyError):
        pl.cost_base(NEW)
    row = pl.paper_row(item(NEW), NEW, COSTS, None)
    assert row["cost_basis"] == "COSTS_UNAVAILABLE" and row["net_r"] is None
    assert pl.run_costs_version(COSTS, NEW).endswith("+PAPER_COSTS_UNAVAILABLE")


def test_the_registry_records_the_owner_revisit_note():
    """Owner 25 Oct 2026: 0.9 % now, revisit when more recorded quote data exists. Old behaviour: no revisit note."""
    from pathlib import Path
    registry = yaml.safe_load((Path(pl.PAPER_COSTS_PATH).parent / "settings_registry.yaml").read_text(encoding="utf-8"))
    row = next(r for r in registry["settings"] if r.get("id") == "rules.paper_cost_bases")
    assert "REVISIT when more recorded quote data exists" in row["note"]
