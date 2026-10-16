"""T-873 (industry-standard audit 16 Oct 2026): market times come from the sourced session schedule
(config/session_schedule.yaml, NSE circulars), never from code or config literals. Since 3 Aug 2026 continuous trading
in F&O stocks ends 15:15 (closing auction to 15:35, NSE/CMTR/74466) and the F&O segment closes 15:40 (NSE/FAOP/74467);
before that both ended 15:30. Each anchor must therefore resolve differently in the two eras. No Kite, no orders."""
from __future__ import annotations

from datetime import date, time

import yaml

from orchestrator.ideas import early_exit, monitor, picks
from orchestrator.ideas.params import load_params

CAS_DAY, PRE_CAS_DAY = date(2026, 10, 16), date(2026, 7, 1)


def test_t873_lapse_close_is_the_fo_close_of_each_era():
    cfg = monitor.load_monitoring()
    assert cfg["session_close_spec"] == "FO.close"                      # old: "15:30" literal
    assert monitor.close_on(cfg, CAS_DAY) == time(15, 40)
    assert monitor.close_on(cfg, PRE_CAS_DAY) == time(15, 30)


def test_t873_plan_last_exit_is_the_index_close_of_each_era():
    spec = early_exit.load_config()["time_stop"]["last_exit_spec"]
    assert spec == "INDEX.close"                                         # old: "15:15" literal
    assert early_exit.last_exit_on(spec, CAS_DAY) == time(15, 15)
    assert early_exit.last_exit_on(spec, PRE_CAS_DAY) == time(15, 30)


def test_t873_picks_session_end_is_the_cas_continuous_close():
    raw = yaml.safe_load(open(picks.PICKS_CONFIG, encoding="utf-8"))
    spec = raw["tracking"]["session_end_ist"]
    assert spec == "CM_CAS.close"                                        # old: "15:30" literal
    cfg = {"session_end": time(0, 0), "session_end_spec": spec}
    assert picks.session_end_on(cfg, CAS_DAY) == time(15, 15)
    assert picks.session_end_on(cfg, PRE_CAS_DAY) == time(15, 30)
    assert picks.session_open_on(CAS_DAY) == time(9, 15)


def test_t873_equity_trigger_cutoff_is_an_anchor_with_a_labelled_margin():
    import market_schedule
    spec = load_params()["equity"]["last_trigger_ist"]
    assert spec == "CM_CAS.close"                                        # old: "15:00" literal
    assert market_schedule.resolve_time(spec, CAS_DAY) == time(15, 15)
    assert market_schedule.resolve_time(spec, PRE_CAS_DAY) == time(15, 30)


def test_t873_no_session_literals_left_in_these_settings():
    ideas = load_params()
    assert ideas["options"]["last_signal_ist"] == "INDEX.close"          # was a 14:30 code default
    assert ideas["monitoring"]["approval_lapse"]["session_close"] != "15:30"
    assert yaml.safe_load(open(early_exit.CONFIG_PATH, encoding="utf-8"))["time_stop"]["last_exit_ist"] != "15:15"
