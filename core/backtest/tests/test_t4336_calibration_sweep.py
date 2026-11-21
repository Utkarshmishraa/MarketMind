"""T-4336: the calibration sweep (c1 cut-offs, c3 pre-trade limits effect). SIMULATED trades with a fixed seed; fails on the old
code (no such tool). The pinned holdout is never read."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from backtest.tools import calibration_sweep as cs


@pytest.fixture(autouse=True)
def fast_bootstrap(monkeypatch):
    monkeypatch.setattr(cs, "BOOT", 600)


def weekdays(start="2018-01-01", n=1800):
    out, d = [], date.fromisoformat(start)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def trade(session, r, risk_pct=18.0, dte=10, time="11:00", rupees=None):
    return {"session": session, "entry_at": f"{session}T{time}:00+05:30", "exit_at": f"{session}T15:30:00+05:30", "r": r,
            "net_rupees": rupees if rupees is not None else r * 1000.0, "risk_pct": risk_pct, "sessions_to_expiry": dte,
            "entry_minute": int(time[:2]) * 60 + int(time[3:]) - 555, "t1": r > 0}


def build(removed_r_sel, removed_r_conf, noise=0.3, per_session=10, seed=7, removed_share=0.1, base=0.0):
    """10 trades a session; ``removed_share`` of them have a stop share of 33 percent (the cap candidates remove them)."""
    rng = np.random.default_rng(seed)
    sessions = weekdays()
    trades = []
    for s in sessions:
        for k in range(per_session):
            big = k < int(per_session * removed_share)
            late = s >= cs.CONFIRM_START
            mean = (removed_r_conf if late else removed_r_sel) if big else base
            trades.append(trade(s, float(rng.normal(mean, noise)), risk_pct=33.0 if big else 18.0))
    return trades, sessions


def study(trades, sessions):
    span = cs.spans(sessions)
    return cs.run_c1(trades, span), span


def test_the_split_reads_only_development_and_never_the_holdout():
    _, sessions = build(0.0, 0.0)
    span = cs.spans(sessions)
    assert span["selection"][-1] <= cs.SELECTION_END and span["confirmation"][0] >= cs.CONFIRM_START
    assert not set(span["selection"]) & set(span["holdout"]) and not set(span["confirmation"]) & set(span["holdout"])
    assert set(span["selection"]) | set(span["confirmation"]) <= set(span["development"])
    assert span["holdout"][0] > span["confirmation"][-1]


def test_a_cut_that_removes_losers_in_both_spans_is_a_proposal_the_loosest_one():
    trades, sessions = build(-0.5, -0.5)
    result, _ = study(trades, sessions)
    v = result["verdicts"]["rules.option_max_risk_pct"]
    assert v["verdict"] == "CHANGE_PROPOSED" and v["candidate"] == 30.0     # the loosest cap that passes
    assert result["tries"] == 12


def test_a_family_that_loses_on_the_whole_does_not_make_every_cut_a_proposal():
    """The pre-registered rule alone passes any subset of a family whose mean is below zero; the removed trades must also be
    worse than the kept ones on the later span (T-4336: found on the first real run, where the family's mean was -0.2 R)."""
    trades, sessions = build(-0.3, -0.3, base=-0.3)
    result, _ = study(trades, sessions)
    v = result["verdicts"]["rules.option_max_risk_pct"]
    assert v["verdict"] == "KEPT" and v["prereg_rule_passed"] is True and "not worse than the kept ones" in v["reason"]
    worse, sessions = build(-0.8, -0.8, base=-0.3)                      # the removed trades are clearly worse than the rest: a proposal
    result, _ = study(worse, sessions)
    assert result["verdicts"]["rules.option_max_risk_pct"]["verdict"] == "CHANGE_PROPOSED"


def test_a_gain_that_does_not_come_back_on_the_later_span_is_kept_not_proposed():
    trades, sessions = build(-0.5, +0.2)
    result, _ = study(trades, sessions)
    v = result["verdicts"]["rules.option_max_risk_pct"]
    assert v["verdict"] == "KEPT" and "not confirmed" in v["reason"]


def test_a_cut_that_removes_winners_keeps_the_current_value():
    trades, sessions = build(+0.4, +0.4)
    result, _ = study(trades, sessions)
    assert result["verdicts"]["rules.option_max_risk_pct"]["verdict"] == "KEPT"


def test_noise_around_zero_is_flat_with_a_wide_enough_sample_and_insufficient_without_one():
    trades, sessions = build(0.0, 0.0)
    result, _ = study(trades, sessions)
    assert result["verdicts"]["rules.option_max_risk_pct"]["verdict"] == "FLAT"
    few, sessions = build(0.0, 0.0, per_session=1, removed_share=1.0)         # one trade a session: under 200 removed per cap? no, all removed
    for t in few[:-1]:
        t["risk_pct"] = 18.0                                                  # only the last trade could ever be removed
    result, _ = study(few, sessions)
    assert result["verdicts"]["rules.option_max_risk_pct"]["verdict"] == "INSUFFICIENT"


def test_the_last_entry_time_only_gets_its_effect_measured_never_a_proposal():
    trades, sessions = build(-0.5, -0.5)
    for i, t in enumerate(trades):
        t["entry_minute"] = 330 if i % 10 == 0 else 105          # 14:45 and 11:00 on a 09:15 open
    result, _ = study(trades, sessions)
    v = result["verdicts"]["limits.last_entry_time"]
    assert v["verdict"] == "EFFECT_MEASURED"
    rows = [r for r in result["candidates"] if r["setting"] == "limits.last_entry_time"]
    assert [r["candidate"] for r in rows] == [315, 285, 255, 225]
    assert rows[0]["selection"]["removed"]["n"] > 0 and rows[0]["selection"]["share_kept"] < 1.0


def test_a_candidate_that_removes_too_many_trades_is_not_eligible():
    trades, sessions = build(-0.5, -0.5, removed_share=0.4)                  # every cap removes 40 percent: kept share 0.6 < 0.7
    result, _ = study(trades, sessions)
    assert result["verdicts"]["rules.option_max_risk_pct"]["verdict"] != "CHANGE_PROPOSED"


def test_bootstrap_mean_and_sign_p():
    sessions = weekdays(n=300)
    sure = [trade(s, -0.5) for s in sessions for _ in range(3)]
    m = cs.cluster_mean(sure, lambda t: True, sessions, boot=400)
    assert m["n"] == 900 and m["mean"] == pytest.approx(-0.5) and m["p"] < 0.01 and m["hi"] < 0
    rng = np.random.default_rng(1)
    noise = [trade(s, float(rng.normal(0, 0.3))) for s in sessions for _ in range(3)]
    assert cs.cluster_mean(noise, lambda t: True, sessions, boot=400)["p"] > 0.05
    assert cs.cluster_mean(noise, lambda t: False, sessions)["mean"] is None


def test_holm_adjusts_the_smallest_by_the_count_and_never_lowers_a_p():
    adj = cs.holm_adjusted([0.01, 0.04, 0.5])
    assert adj == [pytest.approx(0.03), pytest.approx(0.08), pytest.approx(0.5)]
    assert cs.holm([0.01, 0.04, 0.5]) == [True, False, False]


def test_sessions_to_expiry_come_from_the_session_owner_calendar_holidays_included():
    import shared.session
    schedule = shared.session.load()
    assert cs.sessions_to_expiry("2026-11-20", "2026-11-23", schedule) == 1       # Friday to Monday
    assert cs.sessions_to_expiry("2026-11-23", "2026-11-23", schedule) == 0
    assert cs.sessions_to_expiry("2024-01-25", "2024-01-29", schedule) == 1       # 26 Jan 2024 is a holiday, the weekend follows
    assert cs.sessions_to_expiry("2024-03-04", "2024-03-28", schedule) == 16      # 18 weekdays less 8 and 25 March 2024


def test_the_pre_trade_replay_skips_at_the_open_lot_cap_and_after_a_drawdown_and_at_the_order_cap():
    day = "2026-01-05"
    sessions = [day, "2026-01-06"]
    a = trade(day, 0.5, time="10:00")
    a["exit_at"] = f"{day}T12:00:00+05:30"
    b = trade(day, 0.5, time="10:30")
    b["exit_at"] = f"{day}T12:00:00+05:30"
    c = trade(day, 0.5, time="11:00")                                  # a and b still open: skipped at 2 lots
    out = cs.replay_limits([a, b, c], sessions, lots=2, halt_pct=None, orders_day=None)
    assert out["allowed"] == 2 and out["skipped_by"]["open_lots"] == 1
    # a loser worth more than the halt closes, the next entry is refused; the next session re-arms
    loser = trade(day, -3.0, time="10:00", rupees=-12_000.0)
    loser["exit_at"] = f"{day}T10:30:00+05:30"
    after = trade(day, 1.0, time="11:00")
    next_day = trade("2026-01-06", 1.0, time="11:00")
    out = cs.replay_limits([loser, after, next_day], sessions, lots=None, halt_pct=10.0, orders_day=None)
    assert out["allowed"] == 2 and out["skipped_by"]["drawdown_halt"] == 1 and out["sessions_halted"] == 1
    out = cs.replay_limits([a, b, c], sessions, lots=None, halt_pct=None, orders_day=1)
    assert out["allowed"] == 1 and out["skipped_by"]["orders_day"] == 2


def test_the_study_registers_one_try_per_candidate_with_its_ticket():
    rows = cs.ledger_rows({"candidates": [{"setting": "s", "candidate": 1}, {"setting": "s", "candidate": 2}]}, "2026-11-22", "abc")
    assert [r["variant"] for r in rows] == ["s=1", "s=2"] and {r["ticket"] for r in rows} == {"T-4336"}
    assert all(r["layer"] == "MODELLED_OPTION" and r["scope"] == "RESEARCH" for r in rows)


def test_unfinished_rows_are_dropped_and_counted_never_scored(tmp_path):
    import gzip
    import json
    base = {"layer": "MODELLED", "family": "INTRADAY_44EMA_PULLBACK", "session": "2024-03-04", "entry_at": "2024-03-04T11:00:00+05:30",
            "entry": 20.0, "stop": 16.0, "expiry": "2024-03-28", "risk_rupees": 1000.0, "net_rupees": 500.0, "outcome": "T1_BEFORE_STOP"}
    rows = [base, {**base, "net_rupees": None}, {**base, "layer": "EQUITY"}, {**base, "family": "OTHER"}, {**base, "stop": None}]
    path = tmp_path / "trades.jsonl.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write("\n".join(json.dumps(r) for r in rows) + "\n")
    trades, dropped = cs.load_trades(path)
    assert len(trades) == 1 and dropped == 2
    assert trades[0]["r"] == pytest.approx(0.5) and trades[0]["risk_pct"] == pytest.approx(20.0) and trades[0]["entry_minute"] == 105
    assert trades[0]["sessions_to_expiry"] == 16 and trades[0]["t1"] is True


def test_an_entry_cut_off_is_labelled_by_its_clock_time_so_the_ledger_rows_do_not_double():
    rows = cs.ledger_rows({"candidates": [{"setting": "limits.last_entry_time", "kind": "entry_minute", "candidate": 315},
                                          {"setting": "limits.last_entry_time", "kind": "entry_minute", "candidate": 225}]}, "2026-11-22", "abc")
    assert [r["variant"] for r in rows] == ["limits.last_entry_time=14:30", "limits.last_entry_time=13:00"]


def test_the_stock_universe_loader_takes_turnover_from_the_twenty_sessions_before_the_entry_only(tmp_path):
    import gzip
    import json
    folder = tmp_path / "days" / "ABC"
    folder.mkdir(parents=True)
    candles = [[f"2026-01-{d:02d}T00:00:00+0530", 100, 100, 100, 100.0, 1_000_000 if d < 25 else 9_000_000_000] for d in range(1, 29)]
    with gzip.open(folder / "2026.json.gz", "wt", encoding="utf-8") as handle:
        json.dump({"year": 2026, "candles": candles}, handle)
    row = {"layer": "EQUITY", "symbol": "ABC", "session": "2026-01-26", "entry_at": "2026-01-26T10:00:00+05:30", "entry": 250.0,
           "risk_rupees": 100.0, "net_rupees": 50.0, "exit_reason": "T1"}
    short = {**row, "session": "2026-01-10"}                                  # fewer than 20 sessions before: no turnover, never guessed
    path = tmp_path / "t.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in (row, short, {**row, "net_rupees": None})) + "\n", encoding="utf-8")
    trades, dropped = cs.load_equity(path, tmp_path / "days")
    assert dropped == 1 and trades[0]["price"] == 250.0 and trades[0]["r"] == pytest.approx(0.5) and trades[1]["turnover_cr"] is None
    # the 20 sessions before 26 Jan are 6 Jan .. 25 Jan; only the 25th carries the huge volume (the 26th and later are never read)
    assert trades[0]["turnover_cr"] == pytest.approx((19 * 100.0 * 1_000_000 + 100.0 * 9_000_000_000) / 20 / 1e7)


def test_the_stock_study_clusters_by_blocks_of_ten_sessions_and_drops_an_embargo_between_the_spans():
    sessions = weekdays("2025-10-01", 280)
    span = cs.equity_spans(sessions)
    assert span["confirmation"][0] > span["selection"][-1] and not set(span["holdout"]) & set(span["confirmation"])
    gap = sessions.index(span["confirmation"][0]) - sessions.index(span["selection"][-1]) - 1
    assert gap == cs.EQUITY_EMBARGO
    trades = [trade(s, -0.2, risk_pct=0.0) for s in span["selection"]]
    blocked, ids = cs._blocked(trades, span["selection"])
    assert len(ids) == -(-len(span["selection"]) // cs.EQUITY_BLOCK) and blocked[0]["session"] == ids[0] == "B0000"


def test_a_price_or_turnover_floor_that_removes_losers_is_a_proposal_only_when_they_are_worse_than_the_rest():
    sessions = weekdays("2025-10-01", 280)
    span = cs.equity_spans(sessions)
    rng = np.random.default_rng(5)

    def make(removed_mean, base):
        out = []
        for s in sessions:
            for k in range(12):
                low = k < 2
                t = trade(s, float(rng.normal(removed_mean if low else base, 0.3)))
                t["price"], t["turnover_cr"] = (80.0 if low else 900.0), (7.0 if low else 90.0)
                out.append(t)
        return out
    worse = cs.run_c4(make(-0.8, -0.1), span)
    assert worse["verdicts"]["rules.idea_universe min_price"]["verdict"] == "CHANGE_PROPOSED"
    same = cs.run_c4(make(-0.1, -0.1), span)
    assert same["verdicts"]["rules.idea_universe min_price"]["verdict"] in ("FLAT", "KEPT", "INSUFFICIENT")
