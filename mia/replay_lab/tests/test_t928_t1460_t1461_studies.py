"""T-928 / T-1460 / T-1461 study tools on SIMULATED data (no data files, no engine run, no live database)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from orchestrator.clock import IST
from orchestrator.ideas.series import Bar
from replay_lab.studies import idea_rules_study as rules
from replay_lab.studies import live_ideas
from replay_lab.studies import opening_window_study as ow

DAY = "2026-10-22"


def ist(h, m, s=0):
    return datetime(2026, 10, 22, h, m, s, tzinfo=IST)


def test_opening_buckets_follow_the_ist_minute_after_the_0915_open():
    assert ow.bucket(ist(9, 14, 59)) is None
    assert ow.bucket(ist(9, 15)) == ow.OPEN15 and ow.bucket(ist(9, 29, 59)) == ow.OPEN15
    assert ow.bucket(ist(9, 30)) == ow.NEXT15 and ow.bucket(ist(9, 44)) == ow.NEXT15
    assert ow.bucket(ist(9, 45)) == ow.REST
    assert ow.bucket(ist(9, 15).astimezone(timezone.utc)) == ow.OPEN15   # a UTC stamp is read in IST


def test_every_bar_baseline_scores_a_long_and_a_short_at_each_five_minute_open():
    bars = [Bar(ist(9, 15) + timedelta(minutes=i), 100 + i, 100 + i + 0.5, 100 + i - 0.2, 100 + i + 0.3, 10)
            for i in range(12)]
    rows = ow.every_bar(bars, dist=2.0)
    assert [(r["bucket"], r["side"]) for r in rows] == [("OPEN15", "long"), ("OPEN15", "short"),
                                                        ("OPEN15", "long"), ("OPEN15", "short"),
                                                        ("OPEN15", "long"), ("OPEN15", "short")]
    first_long, first_short = rows[0], rows[1]
    assert first_long["t1"] is True and first_long["r"] == 1.0     # a rising tape: the long reaches T1
    assert first_short["t1"] is False and first_short["r"] == -1.0  # and the short is stopped


def test_quality_counts_missing_minutes_and_zero_volume_per_bucket():
    bars = [Bar(ist(9, 15) + timedelta(minutes=i), 100, 101, 99, 100, 0 if i == 0 else 5) for i in range(40) if i != 3]
    q = ow.quality(bars)
    assert q["OPEN15"]["expected"] == 15 and q["OPEN15"]["present"] == 14 and q["OPEN15"]["zero_volume"] == 1
    assert q["NEXT15"]["present"] == 15 and q["REST"]["expected"] == 10 and q["REST"]["present"] == 10


def test_spread_rows_keep_the_latest_valid_quote_per_contract_minute():
    def line(ts, bid, ask, sym="X26NOV100CE"):
        return json.dumps({"r": ts, "q": {"timestamp": ts, "tradingsymbol": sym,
                                          "leg": {"bidprice": bid, "askPrice": ask}}})
    rows = ow.spread_rows([line("2026-10-22T09:16:05+05:30", 9, 11), line("2026-10-22T09:16:40+05:30", 9.5, 10.5),
                           line("2026-10-22T09:17:00+05:30", 0, 10), line("2026-10-22T09:18:00+05:30", 11, 10), "",
                           "not json"])
    assert list(rows.values()) == [10.0]   # 09:16 latest (1 / 10 of mid); zero bid and crossed quotes dropped


def _line(idea_id, opt, since, post=None, act=None, end=None, realised=None, side="BUY", entry=10.0, risk=2.0):
    m = lambda x: None if x is None else ist(10, 0) + timedelta(minutes=x)  # noqa: E731
    return {"id": idea_id, "session": DAY, "symbol": "SIM", "family": "STAGED", "kind": "OPTION", "side": side,
            "contract": {"option_type": opt, "label": f"SIM {opt}"}, "tradingsymbol": f"SIM{opt}",
            "direction": {"CE": 1, "PE": -1}[opt], "since": m(since), "post": m(post), "act": m(act), "end": m(end),
            "entered": act is not None, "entry_price": entry, "risk_points": risk, "realised_r": realised,
            "first_outcome": None, "regime_native": None, "intraday_evidence": None}


def test_withdraw_rows_score_a_pending_older_idea_that_later_entered_as_removed_by_withdrawal():
    older = _line("ce", "CE", 0, act=90, end=200, realised=-1.0)    # APPROACHING from 0, entered after the PE posted
    newer = _line("pe", "PE", 30, post=30)
    rows = rules.withdraw_rows([older, newer], lambda idea, at: None)
    assert len(rows) == 1
    row = rows[0]
    assert row["older_state"] == "PENDING" and row["later_entered"] and row["trade_changing"]
    assert row["kept_r"] == -1.0 and row["withdrawn_r"] == 0.0
    summary = rules.withdraw_summary(rows)
    assert summary["pending_later_entered"] == 1 and summary["withdrawn_minus_kept_sum_r"] == 1.0
    assert summary["too_small"] and not summary["removed_a_winner"]


def test_withdraw_rows_close_an_active_older_idea_at_its_own_minute_close():
    older = _line("ce", "CE", 0, post=0, act=5, end=300, realised=2.0, entry=10.0, risk=2.0)
    newer = _line("pe", "PE", 60, post=60)
    seen = []
    rows = rules.withdraw_rows([older, newer], lambda idea, at: seen.append((idea["id"], at)) or 11.0)
    assert seen == [("ce", ist(11, 0))]
    assert rows[0]["older_state"] == "ACTIVE" and rows[0]["withdrawn_r"] == 0.5 and rows[0]["kept_r"] == 2.0
    unpriced = rules.withdraw_rows([older, newer], lambda idea, at: None)
    assert unpriced[0]["withdrawn_r"] is None and not unpriced[0]["trade_changing"]   # never imputed


def test_view_a_alignment_maps_forming_regimes_and_leaves_low_volatility_unknown():
    pe, ce = _line("pe", "PE", 0, act=1), _line("ce", "CE", 0, act=1)
    assert rules.align_view_a(dict(pe, regime_native="TRENDING_BULLISH")) == "AGAINST"
    assert rules.align_view_a(dict(ce, regime_native="BREAKDOWN_FORMING")) == "AGAINST"
    assert rules.align_view_a(dict(pe, regime_native="BREAKDOWN_FORMING")) == "WITH"
    assert rules.align_view_a(dict(pe, regime_native="LOW_VOLATILITY")) == "UNKNOWN"


def test_paired_difference_resamples_whole_sessions_for_both_groups():
    a = [("d1", 1.0), ("d1", 1.0), ("d2", 3.0)]
    b = [("d1", 0.0), ("d2", 1.0)]
    out = live_ideas.paired_difference(a, b, samples=500)
    assert out["diff"] == round(5 / 3 - 0.5, 4) and out["sessions"] == 2
    lo, hi = out["ci"]
    assert lo <= out["diff"] <= hi
    assert live_ideas.paired_difference([], b)["diff"] is None


def test_load_reads_a_database_copy_into_timelines(tmp_path):
    db = tmp_path / "copy.sqlite3"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE ideas (idea_id TEXT, mode TEXT, payload_json TEXT);
        CREATE TABLE idea_events (idea_id TEXT, mode TEXT, type TEXT, at TEXT, detail_json TEXT, void_reason TEXT);
        CREATE TABLE idea_outcomes (idea_id TEXT, mode TEXT, entry_bar_time TEXT, entry_price REAL, risk_points REAL,
            realised_r REAL, first_outcome TEXT, regime_json TEXT, tradingsymbol TEXT);
    """)
    payload = {"idea_id": "i1", "opened_session": DAY, "symbol": "SIM", "family": "STAGED_BREAKDOWN", "kind": "OPTION",
               "side": "BUY", "contract": {"option_type": "PE", "tradingsymbol": "SIM26NOV100PE"}}
    con.execute("INSERT INTO ideas VALUES ('i1', 'LIVE', ?)", (json.dumps(payload),))
    evidence = {"evidence": {"intraday_regime": {"alignment": "WITH", "regime": {"basis": "CURRENT_INTRADAY"}}}}
    con.executemany("INSERT INTO idea_events VALUES ('i1', 'LIVE', ?, ?, ?, ?)", [
        ("APPROACHING", "2026-10-22T04:30:00+00:00", "{}", None),
        ("IDEA", "2026-10-22T04:40:00+00:00", "{}", None),
        ("ACTIVATED", "2026-10-22T04:50:00+00:00", json.dumps(evidence), None),
        ("STOP_HIT", "2026-10-22T05:00:00+00:00", "{}", "voided")])
    con.execute("INSERT INTO idea_outcomes VALUES ('i1', 'LIVE', '2026-10-22T10:20:00+05:30', 10, 2, -1.0, 'STOP', ?, "
                "'SIM26NOV100PE')", (json.dumps({"native": "TRENDING_BEARISH"}),))
    con.commit()
    con.close()
    (row,) = live_ideas.load(db)
    assert row["direction"] == -1 and row["since"] == ist(10, 0) and row["post"] == ist(10, 10)
    assert row["act"] == ist(10, 20) and row["end"] is None   # the voided stop event is not read
    assert row["entered"] and row["realised_r"] == -1.0 and rules.align_view_a(row) == "WITH"
    assert rules.align_view_b(row) == ("WITH", True)


def test_t928_registry_row_records_the_owner_decision_as_a_convention_with_the_study():
    registry = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "settings_registry.yaml")
                              .read_text(encoding="utf-8"))
    row = next(r for r in registry["settings"] if r["id"] == "limits.opening_phase")
    assert row["default"] == 15 and row["enforcement"] == "ENFORCED"          # behaviour unchanged
    assert row["status"] == "UNVALIDATED"                                      # no primary source: never VALIDATED
    assert "convention" in row["label"].lower()
    assert "Owner decision 24 Oct 2026" in row["meaning"] and "docs/designs/T-928-study.md" in row["meaning"]
