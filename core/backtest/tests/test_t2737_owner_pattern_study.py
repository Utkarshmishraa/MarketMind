"""T-2737 owner pattern study on fixed synthetic bars. Pins: H1's trend carry decides only on facts known at the
decision bar and needs the multi-day trend (the control does not); the shared carry leg (R1 and H1) exits by the gap
plan and an open through the stop fills at the open; H3 keeps only a winning, trend-side TIME exit overnight with the
stop at entry (a gap through it fills at the open); H2 removes the target; H4 keeps only signals with the day; the
pre-registered verdict and holdout bars; every non-reference variant is a registered trial; a spent holdout is
refused."""
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta

import pytest

from backtest import trial_ledger
from backtest.tools import owner_pattern_study as op
from backtest.tools import strategy_matrix_study as sm
from shared.session import IST
from shared.contracts.bar import Bar

P = sm.load_prereg()["params"]
Q = {**P["owner"], **op.load_prereg()["params"]}
TIMES = {"from": time(9, 20), "until": time(14, 30), "exit_by": time(15, 15), "cut": time(13, 30)}
DAYS = [date(2026, 10, 5) + timedelta(days=i) for i in range(8)]


def session(day, path, base=100.0):
    out, prev = [], base + path(0)
    for k in range(75):
        c = base + path(k)
        out.append(Bar(datetime.combine(day, time(9, 15), IST) + timedelta(minutes=5 * k), prev, max(prev, c) + 0.05,
                       min(prev, c) - 0.05, c, 0))
        prev = c
    return out


def data(paths, bases=None, trend=1, tsmom=0.05):
    bases = bases or [100.0] * len(paths)
    bars = [b for day, f, base in zip(DAYS, paths, bases) for b in session(day, f, base)]
    d = sm.build_data(bars, {x.isoformat() for x in DAYS[:len(paths)]}, 60)
    sm.daily_context(d, P)
    d.daily = [None] + [dict(x, trend=trend, tsmom=tsmom) for x in d.daily[1:]]
    return d


RISE = lambda k: 0.1 * k
FLAT = lambda k: 0.0


@dataclass
class Contract:
    lot_size: int = 50
    expiry: date = date(2026, 10, 30)
    strike: float = 100.0
    tradingsymbol: str = "X~MODEL"


class FakePricer:
    """Premium = intrinsic + 2 (call) so moves are linear; no costs."""
    def contract(self, session, spot, side, vehicle, min_days):
        return Contract(), "TEST", "TEST"

    def premium(self, c, spot, at):
        return max(spot - c.strike, 0.0) + 2.0

    def cost(self, p0, p1, lot, session, symbol):
        return 0.0


def i_at(d, k, hhmm):
    return next(x for x in range(d.first[k], d.last[k] + 1) if d.close_time(x) == sm.hm(hhmm))


def test_h1_decides_on_known_bars_and_needs_the_trend():
    d = data([RISE] * 8, bases=[90 + 2 * n for n in range(8)])
    k = 7
    i = i_at(d, k, Q["carry_decision"])
    assert op.tcarry_ok(d, k, i, d.daily[k], 1, True, Q)
    # bars after the decision never change it
    bars = [Bar(d.ts[x], d.o[x], d.h[x], d.l[x], d.c[x], 0) if not (d.sess[x] == k and x > i) else
            Bar(d.ts[x], 50.0, 50.1, 49.9, 50.0, 0) for x in range(len(d.ts))]
    e = sm.build_data(bars, {x.isoformat() for x in DAYS}, 60)
    sm.daily_context(e, P)
    e.daily = d.daily
    assert op.tcarry_ok(e, k, i, e.daily[k], 1, True, Q)
    against = dict(d.daily[k], trend=-1)
    assert not op.tcarry_ok(d, k, i, against, 1, True, Q)            # below the trend average: no trend carry
    assert op.tcarry_ok(d, k, i, against, 1, False, Q)               # the control ignores the trend
    assert not op.tcarry_ok(d, k, i, d.daily[k], -1, False, Q)       # a put needs a falling day


def test_the_carry_leg_follows_the_gap_plan_and_an_open_through_the_stop_fills_at_the_open():
    d = data([RISE, RISE, RISE], bases=[95, 97, 110])                 # day 2 gaps far up
    k = 1
    i = i_at(d, k, Q["carry_decision"])
    row = sm.carry_leg(d, k, i, "CE", "FLOOR", 4, Q, FakePricer())
    assert row["gap_next"] > Q["carry_gap_pct"] and row["exit_at"].startswith(DAYS[2].isoformat())
    assert row["exit_at"][11:16] == Q["carry_last_exit"] and row["net_r"] > 0
    down = data([RISE, RISE, RISE], bases=[95, 97, 80])               # gaps below the day's low
    row = sm.carry_leg(down, k, i, "CE", "FLOOR", 4, Q, FakePricer())
    assert row["outcome"] == "STOP" and row["exit_at"][11:16] == "09:15"   # filled at the open, not at the stop
    assert row["net_r"] < -1                                          # the gap loss is measured, not capped


def test_r1_carry_still_uses_the_shared_leg():
    d = data([RISE, RISE, RISE], bases=[95, 97, 99])
    v = sm.Variant("CARRY_ANY", "5m", ("CE",), (), "FLOOR")
    rows = sm.carry_trades(d, v, P, FakePricer())
    k, i, _ = next(sm.carry_decisions(d, sm.hm(P["owner"]["carry_decision"])))
    assert rows[0] == sm.carry_leg(d, k, i, "CE", "FLOOR", P["swing_min_expiry_days"], P["owner"], FakePricer())


def _time_exit_winner(d):
    k = 1
    i = d.first[k] + 20
    sig = sm.Signal(i, 1, d.c[i] - 0.3, target=False)
    t = sm.walk(d, sig, sm.Variant("ORB", "15m", (60,)), P, TIMES)
    assert t.outcome == "TIME" and t.r > Q["winner_carry_min_r"]
    return sig, t


def test_h3_keeps_a_trend_side_winner_overnight_with_the_stop_at_entry():
    up = data([RISE, RISE, RISE], bases=[95, 97, 110])
    sig, t = _time_exit_winner(up)
    held = op.winner_carry(Q, P)(up, sig, t)
    assert held.i_exit > up.last[1] and held.outcome == "TIME" and len(held.legs) == 2   # 2/3 at 09:20, rest 12:30
    assert sum(u for u, *_ in held.legs) == pytest.approx(1.0)
    gap_down = data([RISE, RISE, RISE], bases=[95, 97, 90])
    sig, t = _time_exit_winner(gap_down)
    held = op.winner_carry(Q, P)(gap_down, sig, t)
    assert held.outcome == "STOP" and held.exit_at_open and held.exit == gap_down.o[gap_down.first[2]]
    against = data([RISE, RISE, RISE], bases=[95, 97, 110], trend=-1)
    sig, t = _time_exit_winner(against)
    assert op.winner_carry(Q, P)(against, sig, t) is t                 # index below its trend average: flat
    loser = replace(t, r=0.1)
    assert op.winner_carry(Q, P)(up, sig, loser) is loser              # not +0.5 R: flat at the plan exit


def test_h2_has_no_target_and_h4_keeps_only_signals_with_the_day():
    d = data([FLAT, RISE, RISE])
    sigs = [replace(s, target=False) for s in sm.signals(d, sm.Variant("ORB", "15m", (60,)), P)]
    for s in sigs:
        assert sm.walk(d, s, sm.Variant("ORB", "15m", (60,)), P, TIMES).outcome != "TARGET"
    k = 1
    i = d.first[k] + 30
    assert op.with_day(d, sm.Signal(i, 1, d.c[i] - 1), Q)
    assert not op.with_day(d, sm.Signal(i, -1, d.c[i] + 1), Q)
    flat = data([FLAT, FLAT])
    assert not op.with_day(flat, sm.Signal(flat.first[1] + 30, 1, 99.0), Q)


def test_verdicts_follow_the_preregistered_bars():
    sel = {"trades": 100, "mean_net_r": 0.1, "net_rupees_total": 1000}
    oos = {"trades": 40, "mean_net_r": 0.05, "net_rupees_total": 400}
    good = {"selection": {"mean_diff_r_per_session": 0.01}, "oos": {"mean_diff_r_per_session": 0.02}}
    assert op.verdict(sel, oos, 0.01, 0.6, good) == "SUPPORTED"
    assert op.verdict(sel, oos, -0.01, 0.6, good) == "PROMISING"
    assert op.verdict(sel, dict(oos, trades=20), 0.01, 0.6, good) == "PROMISING"       # >= 30 out-of-sample trades
    assert op.verdict(sel, dict(oos, net_rupees_total=-1), 0.01, 0.6, good) == "NOT PROVEN"   # rupees must be > 0 too
    worse = {"selection": {"mean_diff_r_per_session": 0.01}, "oos": {"mean_diff_r_per_session": -0.01}}
    assert op.verdict(sel, oos, 0.01, 0.6, worse) == "NOT PROVEN"                       # must beat its base
    assert op.holdout_verdict({"trades": 31, "mean_net_r": 0.1, "net_rupees_total": 10}) == "PROVEN"
    assert op.holdout_verdict({"trades": 31, "mean_net_r": 0.1, "net_rupees_total": -10}) == "REFUTED"
    assert op.holdout_verdict({"trades": 29, "mean_net_r": 0.1, "net_rupees_total": 10}) == "INSUFFICIENT"
    assert op.bh({"a": 0.001, "b": 0.04, "c": 0.9}, 0.10) == {"a": True, "b": True, "c": False}


def test_every_variant_but_the_reference_is_a_registered_trial(tmp_path):
    assert op.VARIANTS[0] == op.REFERENCE and len(op.VARIANTS) == len(set(op.VARIANTS)) == 19
    pre = op.load_prereg()
    listed = [t for h in pre["variants"].values() for t in h["trials"]]
    assert len(listed) == 18 and set(listed) == set(op.VARIANTS[1:])
    rows = trial_ledger.study_rows(op.TICKET, "backtest.tools.owner_pattern_study", ["MODELLED"], "2026-11-05", "abc",
                                   op.FAMILY)
    assert len(rows) == 18 and op.REFERENCE not in {r["variant"] for r in rows}
    reg = tmp_path / "trials.jsonl"
    assert trial_ledger.register(rows, reg) == 18 and trial_ledger.register(rows, reg) == 0


def test_a_spent_holdout_is_refused(tmp_path):
    (tmp_path / f"holdout_spent_{op.digest()}.json").write_text("{}", encoding="utf-8")
    assert op.run(tmp_path, tmp_path / "dev.json")["status"] == "REFUSED_SPENT_HOLDOUT"
