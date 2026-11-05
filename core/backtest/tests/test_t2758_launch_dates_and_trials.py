"""T-2758: the index F&O launch dates of the point-in-time list cite their NSE launch circulars, MIDCPNIFTY has weekly
expiries from its launch (NSE/FAOP/50968, 10 Jan 2022: "7 serial weekly contracts"; the old start 24 Apr 2023 had no
source), and the T-2736 pre-registered rule sets are counted in the study register. Reads the committed config,
pre-registration and register; no Kite, no network, no clock."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from backtest import trial_ledger as tl
from backtest.core import engine, load_config
from backtest.tools import preregistered_study as ps

PREREG = Path(__file__).resolve().parents[1] / "studies" / "t2736_preregistration.json"
SCORED_UNDER = "fd08065813f610cd"   # the digest of the scored file (its holdout_spent marker, 4 Nov 2026)


def test_index_launch_dates_cite_the_nse_launch_circulars():
    since = load_config()["engine"]["modelled"]["fo_membership"]["index_since"]
    expected = {"BANKNIFTY": "2005-06-13", "FINNIFTY": "2021-01-11", "MIDCPNIFTY": "2022-01-24",
                "NIFTYNXT50": "2024-04-24"}
    for name, start in expected.items():
        row = since[name]
        assert row["from"] == start and row["status"] == "VALIDATED"
        assert row["source"]["url"].startswith("https://") and row["source"]["retrieved"] == "2026-11-05"
    assert since["NIFTY"]["status"] == "UNVALIDATED"   # the 2001 press release has no readable text


def test_midcpnifty_has_weekly_expiries_from_its_launch():
    model = engine.modelled_settings(load_config())
    assert engine.weekly_active("MIDCPNIFTY", date(2022, 6, 1), model)
    assert engine.weekly_active("MIDCPNIFTY", date(2022, 12, 20), model)   # NSE/FAOP/54335: existing weeklies kept
    assert not engine.weekly_active("MIDCPNIFTY", date(2022, 1, 21), model)
    assert not engine.weekly_active("MIDCPNIFTY", date(2024, 11, 19), model)


def test_the_t2736_rule_sets_are_trials_in_the_study_register(tmp_path):
    prereg = json.loads(PREREG.read_text(encoding="utf-8"))
    rows = ps.trial_rows(prereg, SCORED_UNDER, "T-2736", "2026-11-04")
    assert len(rows) == len(prereg["rule_sets"]) * len(prereg["families"]) == 8
    assert {r["family"] for r in rows} == {"STAGED_BREAKOUT", "STAGED_BREAKDOWN"}
    assert {r["layer"] for r in rows} == {"MODELLED"} and all(r["config_version"] == SCORED_UNDER[:12] for r in rows)
    register = tmp_path / "research_trials.jsonl"
    assert tl.register(rows, register) == 8 and tl.register(rows, register) == 0
    committed = {tuple(r.get(k) for k in tl.STUDY_KEY) for r in tl.read_rows(tl.STUDY_REGISTER)}
    assert {tuple(r.get(k) for k in tl.STUDY_KEY) for r in rows} <= committed
