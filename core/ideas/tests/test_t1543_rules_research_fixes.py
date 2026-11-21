"""T-1543..T-1546 (rules research 23 Oct 2026, owner approved 23:25; D-004: market rules from primary sources).

Expected values are written out from the sources, never derived from the code under test:
* T-1543 F&O futures pre-open since 7 Sep 2026: NSE "Pre-Open Session" (Equity Derivatives) page, SEBI CAS circular of
  16 Jan 2026 para 5.1, NSE/FAOP/74970 (supersedes the 09:00-09:08 entry of NSE/FAOP/73928 sec. 1.1).
* T-1544 index freeze quantities: NSE/FAOP/76693 (1 Oct 2026, effective 5 Oct 2026); NSE/FAOP/73928 ch. 1.9.
* T-1545 the 20 % candle jump is a data-quality heuristic: NSE/FAOP/73928 sec. 1.6 bands flex past 20 %.
* T-1546 dated note for the SEBI 15 Oct 2026 CAS review (effective 7 Dec 2026), no value change.
"""
from __future__ import annotations

import inspect
from datetime import date, time
from pathlib import Path

import yaml

import shared.session as ms
from data_quality import validate
from ideas import capital_snapshot, risk_budget as rb
from shared.contracts import daily_budget

CORE = Path(__file__).resolve().parents[2]
CONFIG = CORE / "config"
REGISTRY = yaml.safe_load((CONFIG / "settings_registry.yaml").read_text(encoding="utf-8"))
ROWS = {r["id"]: r for r in REGISTRY["settings"]}
OLD_DAY, NEW_DAY, TODAY = date(2026, 9, 4), date(2026, 9, 7), date(2026, 10, 6)


# --- T-1543: the F&O pre-open split ---------------------------------------------------------------------------
def test_the_modified_fo_preopen_is_a_new_era_from_7_sep_2026():
    s = ms.load()
    assert s.era_for(OLD_DAY).id == "NSE-CAS-2026-08" and s.era_for(NEW_DAY).id == "NSE-CAS-2026-09"
    assert s.era_of(date(2026, 9, 6)).id == "NSE-CAS-2026-08" and s.era_for(TODAY).id == "NSE-CAS-2026-09"
    assert s.window(OLD_DAY, "FO", "preopen") == (time(9, 0), time(9, 8))      # old era keeps its own split
    # the order-entry window ends at the latest random close (09:10), not 09:08 (fails on the old value)
    assert s.window(TODAY, "FO", "preopen") == (time(9, 0), time(9, 10))
    phases = s.era_for(TODAY).segments["FO"]["preopen_phases"]
    assert phases == {"order_entry": (time(9, 0), time(9, 5)), "limit_only": (time(9, 5), time(9, 10)),
                      "random_close": (time(9, 8), time(9, 10)), "matching": (time(9, 10), time(9, 12)),
                      "buffer": (time(9, 12), time(9, 15))}
    assert s.era_for(OLD_DAY).segments["FO"]["preopen_phases"] == {}
    assert "NSE/FAOP/74970" in s.era_for(TODAY).circulars


def test_everything_else_in_the_new_era_equals_the_august_era():
    raw = yaml.safe_load((CONFIG / "session_schedule.yaml").read_text(encoding="utf-8"))
    aug, sep = (next(e for e in raw["eras"] if e["id"] == i) for i in ("NSE-CAS-2026-08", "NSE-CAS-2026-09"))
    # T-1546: the September era ends on 6 Dec 2026 (era NSE-CAS-2026-12 of the SEBI CAS review follows)
    assert aug["valid_to"] == "2026-09-06" and sep["valid_from"] == "2026-09-07" and sep["valid_to"] == "2026-12-06"
    assert sep["index_option_expiry_instant"] == aug["index_option_expiry_instant"]
    for seg in ("CM_CAS", "CM_NONCAS", "INDEX"):
        assert sep["segments"][seg] == aug["segments"][seg]
    fo_aug = {k: v for k, v in aug["segments"]["FO"].items() if k != "preopen"}
    fo_sep = {k: v for k, v in sep["segments"]["FO"].items() if k not in ("preopen", "preopen_phases")}
    assert fo_sep == fo_aug
    assert not ms.load().errors


def test_readers_of_the_preopen_still_work():
    assert capital_snapshot.preopen_start(TODAY) == time(9, 0)      # Kite start-of-day cash read time
    assert capital_snapshot.preopen_start(OLD_DAY) == time(9, 0)
    s = ms.load()
    assert s.window(TODAY, "CM_CAS", "preopen") == (time(9, 0), time(9, 15))   # session.py / chain.py
    assert s.window(TODAY, "FO") == (time(9, 15), time(15, 40))


def test_risk_yaml_no_longer_states_the_old_split_as_current():
    # T-2122: the opening-phase block (and its pre-open note) left risk.yaml; the split is the schedule's fact
    assert "the 09:00-09:08 order entry" not in (CONFIG / "risk.yaml").read_text(encoding="utf-8")
    schedule = (CONFIG / "session_schedule.yaml").read_text(encoding="utf-8")
    assert "NSE-CAS-2026-09" in schedule and "equity-derivatives-pre-open-session" in schedule


# --- T-1544: index freeze quantities ---------------------------------------------------------------------------
NSE_FAOP_76693 = {"NIFTY": 3510, "BANKNIFTY": 1440, "FINNIFTY": 3240, "MIDCPNIFTY": 5760, "NIFTYNXT50": 1125}


def test_freeze_limits_are_the_circular_values_with_a_citation():
    assert rb.load_freeze_limits() == NSE_FAOP_76693
    row = ROWS["rules.exchange_freeze_quantity"]
    assert row["status"] == "VALIDATED" and row["enforcement"] == "ADVISORY"
    assert any("FAOP76693" in e["url"] and e["retrieved"] == "2026-10-23" for e in row["evidence"])


CFG = {"allowance": {"include_costs": False, "include_slippage": False}, "expectancy": {"wilson_z": 1.96}}


def _sizing(live: float, underlying: str = "NIFTY") -> dict:
    budget = rb.build_budget(CFG, {"base": live, "source": "KITE_MARGINS", "as_of": "2026-10-08T09:02:00+05:30",
                                   "live_cash": live, "unavailable": {}, "notes": []})
    return rb.item_sizing(budget, CFG, {"kind": "OPTION", "entry": 100.0, "stop": 90.0, "targets": [120.0],
                                        "contract": {"lot_size": 65, "underlying": underlying}},
                          daily=daily_budget.compute(None, None, [], {}, None))


def test_lots_the_cash_covers_above_the_freeze_limit_are_stated_never_gated():
    s = _sizing(1_000_000.0)
    lots = s["lots_that_fit_by_cash"]
    assert lots * 65 > 3510
    fact = s["freeze_quantity"]
    assert fact["above_limit"] is True and fact["limit_units"] == 3510 and fact["cash_covered_units"] == lots * 65
    assert "above the exchange freeze limit" in fact["text"] and fact["text"] in s["notes"]
    assert s["lots_that_fit"] == lots and s["fit"] == "FITS" and s["enforced"] is False   # no gate, no resize


def test_within_the_limit_and_stock_options_are_facts_too():
    s = _sizing(100_000.0)
    assert s["freeze_quantity"]["above_limit"] is False and "within" in s["freeze_quantity"]["text"]
    assert not any("freeze" in n for n in s["notes"])
    stock = _sizing(1_000_000.0, "SAIL")["freeze_quantity"]
    assert stock["limit_units"] is None and stock["above_limit"] is None and "1 % of the MWPL" in stock["text"]


def test_broker_rules_no_longer_say_orders_are_split():
    text = (CONFIG / "broker_rules.yaml").read_text(encoding="utf-8")
    assert "orders above the freeze quantity are split" not in text and "REJECTS" in text


# --- T-1545: the candle jump heuristic -------------------------------------------------------------------------
def test_the_jump_limit_is_an_uncalibrated_heuristic_not_an_nse_band():
    doc = validate.candle_quality.__doc__
    assert "beyond any NSE price band" not in doc and "UNCALIBRATED" in doc
    row = ROWS["data.candle_max_jump_pct"]
    # T-4336 (21 Nov 2026): a data-quality rule that judges the feed, not the market: OWNER_CHOICE, class OPERATIONAL, with its reason
    assert row["status"] == "OWNER_CHOICE" and row["calibration"]["class"] == "OPERATIONAL" and row["risk_class"] == "OPERATIONS"
    assert row["default"] == inspect.signature(validate.candle_quality).parameters["max_jump_pct"].default == 20.0


# --- T-1546: dated note for the 7 Dec 2026 CAS review ----------------------------------------------------------
def test_the_7_dec_2026_cas_review_is_noted_where_its_values_live():
    sebi = "1792079571420.pdf"
    for name in ("session_schedule.yaml", "risk.yaml", "broker_rules.yaml"):
        text = (CONFIG / name).read_text(encoding="utf-8")
        assert sebi in text and "7 Dec 2026" in text, name
    for rid in ("limits.last_entry_time", "limits.broker_rules"):
        assert "7 Dec 2026" in ROWS[rid]["note"], rid
    # T-1546 (29 Oct 2026): the era from 7 Dec 2026 is encoded, so the last entry (INDEX.close) moves to 15:30 then
    # (test_t1546_cas_review_era.py holds the rest) and stays 15:15 before
    assert ms.load().close_time(date(2026, 12, 7), "INDEX") == time(15, 30)
    assert ms.load().close_time(date(2026, 12, 4), "INDEX") == time(15, 15)
