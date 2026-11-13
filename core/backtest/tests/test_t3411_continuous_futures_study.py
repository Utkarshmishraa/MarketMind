"""T-3411: the continuous futures before / after study (backtest.tools.continuous_futures_study) on fixed, SIMULATED day bars."""
from datetime import date, datetime, timedelta, timezone

import pytest

from backtest.core import continuous
from backtest.tools import continuous_futures_study as cfs
from backtest.core.data import Bar

IST = timezone(timedelta(hours=5, minutes=30))


def bars(days, closes, volume=1000):
    return [Bar(datetime(d.year, d.month, d.day, tzinfo=IST), c, c * 1.01, c * 0.99, c, volume) for d, c in zip(days, closes)]


def weekdays(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def test_roll_day_is_the_first_held_session_after_each_expiry():
    sessions = weekdays(date(2024, 1, 22), 20)
    assert continuous.roll_days(sessions, [date(2024, 1, 25), date(2024, 2, 9)]) == [date(2024, 1, 26), date(2024, 2, 12)]
    assert cfs.expired_in_span([date(2024, 1, 25), date(2024, 2, 29), date(2024, 3, 28)], date(2024, 1, 22), date(2024, 3, 1)) == 2


def test_monthly_expiries_follow_the_engine_calendar():
    from backtest.core import load_config
    model = load_config()["engine"]["modelled"]
    got = continuous.monthly_expiries("RELIANCE", date(2025, 7, 1), date(2025, 7, 31), model)
    assert got == [date(2025, 7, 31)]     # the engine's own test: July 2025 stock monthly expiry (last Thursday)


def test_basis_step_shows_a_roll_and_the_adjustment_removes_it():
    days = weekdays(date(2024, 1, 1), 12)
    spot = [100.0 + i for i in range(12)]
    fut = [s * 1.005 for s in spot]
    fut[6:] = [s * 1.010 for s in spot[6:]]                # the series switches to the next contract on day 6: +0.5 % basis
    f, s = bars(days, fut), bars(days, spot)
    steps = continuous.basis_steps(f, s)
    assert steps[days[6]] == pytest.approx(0.5, abs=1e-6) and abs(steps[days[3]]) < 1e-9
    report = cfs.roll_report(steps, [days[6]])
    assert report["roll_days"] == 1 and report["roll_step_median_pct"] == pytest.approx(0.5, abs=1e-3)
    adjusted = continuous.back_adjusted(f, continuous.step_ratios(f, s), [days[6]], [])
    after = continuous.basis_steps(adjusted, s)
    assert all(abs(v) < 1e-9 for v in after.values())        # no step left anywhere
    assert adjusted[-1].close == f[-1].close                 # the latest bars stay as Kite gave them


def test_a_misplaced_roll_and_a_corporate_action_are_found():
    days = weekdays(date(2024, 1, 1), 15)
    spot = [100.0] * 15
    fut = [100.5] * 15
    fut[5:] = [101.0] * 10                                   # the real roll one session BEFORE the modelled roll day (6)
    fut[11:] = [50.5] * 4                                    # an unadjusted 1:1 bonus in the futures bars only
    steps = continuous.basis_steps(bars(days, fut), bars(days, spot))
    report = cfs.roll_report(steps, [days[6]])
    assert report["misplaced_rolls"] == 1 and report["misplaced_sample"][0]["largest_step_on"] == days[5].isoformat()
    actions = continuous.corporate_actions(bars(days, fut), bars(days, spot))
    rolls, missed = continuous.step_days(steps, [days[6]], set(actions))
    assert rolls == [days[5]] and actions == [days[11]] and missed == []


def test_summary_reads_both_sides_and_the_drawdown():
    trades = [{"signal_day": "2024-01-0%d" % (i + 1), "side": side, "net_pct": v}
              for i, (side, v) in enumerate([(1, 1.0), (1, -2.0), (-1, 0.5), (-1, -1.0)])]
    out = cfs.summary(trades)
    assert out["n"] == 4 and out["sum_net_pct"] == -1.5 and out["max_drawdown_pct"] == 2.5 and out["win_pct"] == 50.0
    assert out["long"]["n"] == 2 and out["short"]["mean_net_pct"] == -0.25
    assert out["r"].startswith("not defined")
    assert cfs.summary([]) == {"n": 0}


class FakeCache:
    """Day bars of NIFTY 50 (cash) and one underlying's continuous futures; nothing else."""

    def __init__(self, tmp_path, cash, fut):
        self.own, self.cash, self.fut = tmp_path, cash, fut
        (tmp_path / "futures_continuous" / "XYZ").mkdir(parents=True)

    def daily(self, symbol):
        return self.cash

    def continuous_futures(self, name, adjusted=True):
        from backtest.core import load_config
        if not adjusted:
            return {"bars": self.fut, "segments": [self.fut], "gaps": [], "refused": [],
                    "provenance": {"series": "KITE_CONTINUOUS", "label": continuous.RAW_LABEL}}
        out = continuous.adjust(name, self.fut, self.cash, load_config()["engine"]["modelled"])
        return {"bars": out["bars"], "segments": out["segments"], "gaps": out["gaps"], "refused": [],
                "provenance": {"series": "KITE_CONTINUOUS", "label": continuous.ADJUSTED_LABEL,
                               "method": continuous.ADJUSTED_METHOD, "adjustment": out["adjustment"]}}

    def partition_dir(self, kind, symbol):
        return self.own / kind / symbol


def test_study_never_reads_the_holdout_and_scores_every_series(tmp_path, monkeypatch):
    from backtest.core import load_config
    from backtest.tools.index_study_common import research_split
    from option_charges import load_costs
    days = weekdays(date(2016, 1, 4), 2200)                     # to 2024: past the research embargo
    cash = bars(days, [100 + 10 * ((i // 15) % 2) + i * 0.05 for i in range(len(days))])
    fut = bars(days, [b.close * 1.004 for b in cash])
    seen, real = [], cfs.rule_trades

    def spy(name, params, given, market, keep, costs):
        seen.append(max(b.session for b in given))
        return real(name, params, given, market, keep, costs)
    monkeypatch.setattr(cfs, "rule_trades", spy)
    body = cfs.study(FakeCache(tmp_path, cash, fut), load_config(), load_costs(), days[-1], ["XYZ"])
    row = body["underlyings"][0]
    assert row["futures_before"] == {"bars": 0, "expired_contracts": 0} and row["futures_now"]["bars"] == len(days)
    assert row["futures_now"]["expired_contracts"] > 90 and row["adjustment"]["rolls_unmeasured"] == []
    assert body["tries"] == 18 and "not read" in body["label"]
    embargo = research_split([d.isoformat() for d in days])["embargo_from"]
    assert days[-1].isoformat() >= embargo and seen and max(seen).isoformat() < embargo   # bars cut before any rule ran
    stock = body["before_after"]["stock"]
    for series in cfs.SERIES:
        assert stock["CONTROL_EVERY3"][series]["n"] > 0
