"""strategy_lab: declared specs, causal S01-S03 evaluators, separate product policies and the research ledger.
Synthetic bars only (no market data, no network)."""
from __future__ import annotations

import copy
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
import yaml

from signal_engine.state import connect_db
from strategy_lab.ledger import ResearchLedger
from strategy_lab.products import product_views
from strategy_lab.spec import CONFIG_PATH, SpecError, load_specs
from strategy_lab.strategies import Bar5, BarView, evaluate_bar, s01_orb, s02_trend_pullback, s03_vol_compression

IST = timezone(timedelta(hours=5, minutes=30))
DAY = datetime(2026, 10, 15, 9, 15, tzinfo=IST)
SPECS, SETTINGS = load_specs()


def bars(ohlcv):
    return tuple(Bar5(DAY + timedelta(minutes=5 * i), o, h, l, c, v) for i, (o, h, l, c, v) in enumerate(ohlcv))


def view(seq, kind="STOCK", **over):
    base = dict(symbol="RELIANCE", kind=kind, bars=bars(seq), atr=2.0, ema9=None, ema21=None, ema44=None, rsi=55.0,
                vol_mean=1000.0, trend15=None, warm=True, gap_open=False, volume_known=kind != "INDEX")
    base.update(over)
    return BarView(**base)


def close_of(v):
    return v.bars[-1].ts_open + timedelta(minutes=5)


# ── specs ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_committed_specs_declare_everything_and_none_is_actionable():
    assert set(SPECS) == {"S01_ORB", "S02_TREND_PULLBACK", "S03_VOL_COMPRESSION"}
    assert all(s.stage == "SHADOW" and not s.actionable for s in SPECS.values())
    assert SETTINGS["option_indices"]


def test_a_missing_declared_field_or_unapproved_approval_refuses_the_file(tmp_path):
    raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    broken = copy.deepcopy(raw)
    del broken["strategies"]["S01_ORB"]["invalidation"]
    (tmp_path / "a.yaml").write_text(yaml.safe_dump(broken), encoding="utf-8")
    with pytest.raises(SpecError, match="invalidation"):
        load_specs(tmp_path / "a.yaml")
    approved = copy.deepcopy(raw)
    approved["strategies"]["S01_ORB"]["stage"] = "APPROVED"
    (tmp_path / "b.yaml").write_text(yaml.safe_dump(approved), encoding="utf-8")
    with pytest.raises(SpecError, match="approval"):
        load_specs(tmp_path / "b.yaml")


# ── S01 opening-range breakout ───────────────────────────────────────────────────────────────────────────────

OR3 = [(100, 101, 99, 100, 1000), (100, 101.5, 99.5, 101, 1000), (101, 101.2, 99.8, 100.5, 1000)]  # range 101.5/99


def test_s01_first_close_above_the_range_is_a_candidate_with_a_structural_invalidation():
    v = view(OR3 + [(100.5, 101.3, 100.2, 101.0, 900), (101.0, 102.5, 100.9, 102.2, 2500)])
    d = s01_orb(SPECS["S01_ORB"], v, close_of(v))
    assert d.status == "CANDIDATE" and d.direction == "LONG" and d.trigger == 102.2
    assert d.invalidation == round(100.25 - 0.1 * 2.0, 2) and d.targets[0] > d.trigger
    later = view(OR3 + [(101.0, 102.5, 100.9, 102.2, 2500), (102.2, 103, 102, 102.8, 2500)])
    assert s01_orb(SPECS["S01_ORB"], later, close_of(later)) is None          # not the first close beyond


def test_s01_is_causal_a_later_bar_never_changes_an_earlier_decision():
    seq = OR3 + [(101.0, 102.5, 100.9, 102.2, 2500)]
    early = view(seq)
    with_future = view(seq + [(102.2, 90, 80, 85, 9000)])
    first = s01_orb(SPECS["S01_ORB"], replace(with_future, bars=with_future.bars[:len(seq)]), close_of(early))
    assert first == s01_orb(SPECS["S01_ORB"], early, close_of(early))


def test_s01_rejections_low_volume_and_late_and_wide_range():
    low = view(OR3 + [(101.0, 102.5, 100.9, 102.2, 500)])
    d = s01_orb(SPECS["S01_ORB"], low, close_of(low))
    assert d.status == "REJECTED" and any("volume" in r for r in d.reasons)
    wide = view(OR3 + [(101.0, 102.5, 100.9, 102.2, 2500)], atr=0.5)
    assert any("wider" in r for r in s01_orb(SPECS["S01_ORB"], wide, close_of(wide)).reasons)
    late_close = DAY.replace(hour=13, minute=45)
    v = view(OR3 + [(101.0, 102.5, 100.9, 102.2, 2500)])
    assert any("after last entry" in r for r in s01_orb(SPECS["S01_ORB"], v, late_close).reasons)


def test_s01_index_participation_is_unavailable_not_a_pass_or_a_rejection():
    idx = view(OR3 + [(101.0, 102.5, 100.9, 102.2, 0)], kind="INDEX", symbol="NIFTY 50", vol_mean=None)
    d = s01_orb(SPECS["S01_ORB"], idx, close_of(idx))
    assert d.status == "CANDIDATE" and d.features["participation"].startswith("UNAVAILABLE")


# ── S02 trend pullback, S03 volatility compression ───────────────────────────────────────────────────────────

def test_s02_resumption_after_a_touch_of_ema21_in_an_uptrend():
    seq = [(105, 106, 104.5, 105.5, 1000), (105.5, 105.6, 103.9, 104.2, 1000), (104.2, 104.4, 103.8, 104.0, 1000),
           (104.0, 104.6, 103.9, 104.5, 1000), (104.5, 105.0, 104.3, 104.8, 1000), (104.8, 105.0, 104.5, 104.9, 1000),
           (104.9, 106.0, 104.8, 105.8, 1500)]
    v = view(seq, ema9=105.0, ema21=104.2, ema44=103.0, ema21_history=(104.0,) * 7,
             trend15={"close": 106.0, "ema21": 104.5, "ema44": 103.5})
    d = s02_trend_pullback(SPECS["S02_TREND_PULLBACK"], v, close_of(v))
    assert d.status == "CANDIDATE" and d.direction == "LONG" and d.invalidation < 103.8
    no_trend = replace(v, trend15={"close": 103.0, "ema21": 104.5, "ema44": 103.5})
    assert s02_trend_pullback(SPECS["S02_TREND_PULLBACK"], no_trend, close_of(v)) is None


def test_s03_breakout_from_compression_needs_expansion():
    tight = [(100, 100.4, 99.8, 100.1, 1000)] * 6
    v = view(tight + [(100.1, 103.0, 100.0, 102.8, 3000)])
    d = s03_vol_compression(SPECS["S03_VOL_COMPRESSION"], v, close_of(v))
    assert d.status == "CANDIDATE" and d.direction == "LONG" and d.invalidation == round(99.8 - 0.2, 2)
    weak = view(tight + [(100.1, 100.6, 100.0, 100.5, 3000)])
    w = s03_vol_compression(SPECS["S03_VOL_COMPRESSION"], weak, close_of(weak))
    assert w.status == "REJECTED" and any("expansion" in r for r in w.reasons)


def test_an_evaluator_error_is_recorded_not_raised(monkeypatch):
    from strategy_lab import strategies
    monkeypatch.setitem(strategies.EVALUATORS, "S01_ORB", lambda *a: 1 / 0)
    out = evaluate_bar(SPECS, view(OR3 + OR3), close_of(view(OR3 + OR3)))
    assert any(d.strategy_id == "S01_ORB" and "EVALUATION_ERROR" in d.reasons[0] for d in out)


# ── products and ledger ──────────────────────────────────────────────────────────────────────────────────────

def test_product_policies_are_separate_and_selling_is_not_enabled():
    nifty = product_views("NIFTY_50", "INDEX", "LONG", "INTRADAY", ["OPTION_BUYING", "STOCK"], SETTINGS["option_indices"])
    assert nifty["OPTION_BUYING"]["right"] == "CE" and not nifty["STOCK"]["eligible"]
    sector = product_views("NIFTY IT", "INDEX", "SHORT", "INTRADAY", ["OPTION_BUYING"], SETTINGS["option_indices"])
    assert not sector["OPTION_BUYING"]["eligible"]
    stock = product_views("SBIN", "STOCK", "SHORT", "INTRADAY", ["OPTION_BUYING", "STOCK"], SETTINGS["option_indices"])
    assert stock["OPTION_BUYING"]["right"] == "PE" and stock["STOCK"]["eligible"]
    assert all(not v["OPTION_SELLING"]["eligible"] for v in (nifty, sector, stock))


def test_ledger_records_once_per_bar_and_tracks_the_first_candidate(tmp_path):
    ledger = ResearchLedger(lambda: connect_db(tmp_path / "engine.sqlite3"))
    v = view(OR3 + [(101.0, 102.5, 100.9, 102.2, 2500)])
    d = s01_orb(SPECS["S01_ORB"], v, close_of(v))
    assert ledger.first_today("S01_ORB", "RELIANCE", "LONG", "2026-10-15")
    assert ledger.record(d, "fp", {"x": 1}, "OBSERVE") is True
    assert ledger.record(d, "fp", {"x": 1}, "OBSERVE") is False
    assert not ledger.first_today("S01_ORB", "RELIANCE", "LONG", "2026-10-15")
    rows = ledger.rows("2026-10-15")
    assert len(rows) == 1 and rows[0]["status"] == "CANDIDATE" and rows[0]["products"] == {"x": 1}


# ── replay walk (underlying only) ────────────────────────────────────────────────────────────────────────────

def _decision(direction="LONG", stop=99.0):
    from strategy_lab.strategies import Decision
    return Decision("S01_ORB", "v", "SHADOW", "X", direction, "CANDIDATE", DAY + timedelta(minutes=30), 100.0, stop, (), ())


def test_replay_enters_next_open_and_checks_the_stop_first_on_an_ambiguous_bar():
    from strategy_lab.replay import walk
    after = bars([(100.0, 101.5, 98.5, 100.5, 0)])            # both 1R target (101) and stop (99) inside one bar
    t = walk(_decision(), list(after), "15:10")
    assert t.entry == 100.0 and t.outcome == "STOP" and t.r == -1.0


def test_replay_gap_through_and_time_exit():
    from strategy_lab.replay import walk
    gapped = walk(_decision(stop=99.0), list(bars([(98.0, 98.5, 97.0, 97.5, 0)])), "15:10")
    assert gapped.outcome == "GAP_THROUGH" and gapped.r == -1.0
    quiet = walk(_decision(), list(bars([(100.0, 100.4, 99.8, 100.2, 0)])), "09:20")
    assert quiet.outcome == "TIME" and quiet.r == pytest.approx(0.2)
