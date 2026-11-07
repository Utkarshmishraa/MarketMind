"""T-3200: the filter search's own rules on small fixed tables: the hard filters, the one rule table, no look-ahead, the luck map, the bands and the regimes. Every figure SIMULATED. No Kite. Each test fails on the code before the change."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pytest

from backtest.tools import alert_noise_search as s
from ideas.alerts import alert_filter as live
from ideas.alerts.filter_facts import FEATURES, SymbolView, features_of
from ideas.ideas.series import IST, Bar


def table(rows: list[dict], days=("2026-10-15", "2026-10-16", "2026-10-19")) -> dict:
    """rows: symbol, side, contract, at (minutes), exit (minutes), day index, half_spread, and any feature."""
    events = []
    for k, r in enumerate(rows):
        base = 1_700_000_000.0 + r["day"] * 86400
        ev = {f: 0.0 for f in FEATURES}
        ev.update({"id": str(k), "session": days[r["day"]], "symbol": r.get("symbol", "X"), "side": r.get("side", "CE"), "family": r.get("family", "F"), "tradingsymbol": r.get("contract", "XCE"), "lot": 10, "at": base + r.get("at", 0) * 60,
                   "exit_at": base + r.get("exit", 30) * 60, "t1": r.get("t1", 0.0), "r2": r.get("r", 0.0), "rs2": r.get("r", 0.0), "r3": r.get("r", 0.0), "rs3": r.get("rs", r.get("r", 0.0)), "t1_r": 1.0, "risk": 1.0,
                   "half_spread": r.get("half_spread", 1.0), "is_long": float(r.get("side", "CE") == "CE"), "regime": r.get("regime", 1.0), "regime_with": r.get("regime", 1.0)})
        ev.update(r.get("f", {}))
        events.append(ev)
    return s.table_of(sorted(events, key=lambda e: e["at"]))


ANY = {"switches": {"spread": "half-spread <= 1.5 %"}, "pick": "first", "cap": 0}


def run(t, cand=ANY):
    return s.run_candidate(t, s.switch_values(t), s.orders_of(t), cand)


def test_one_contract_once_a_session_even_after_it_ended():
    t = table([{"at": 0, "exit": 5, "day": 0}, {"at": 10, "exit": 20, "day": 0}, {"at": 0, "exit": 5, "day": 1}])
    assert run(t).tolist() == [0, 2]


def test_a_side_held_stops_the_next_contract_until_it_ends():
    t = table([{"at": 0, "exit": 30, "contract": "A", "day": 0}, {"at": 10, "exit": 40, "contract": "B", "day": 0}, {"at": 31, "exit": 40, "contract": "C", "day": 0}, {"at": 10, "exit": 40, "contract": "D", "side": "PE", "day": 0}])
    assert t["labels"] == ["A", "B", "D", "C"]
    assert [t["labels"][i] for i in run(t)] == ["A", "D", "C"]


def test_the_side_cap_counts_the_market_not_the_stock():
    t = table([{"symbol": "A", "contract": "A", "at": 0, "exit": 60, "day": 0}, {"symbol": "B", "contract": "B", "at": 1, "exit": 60, "day": 0}, {"symbol": "C", "contract": "C", "at": 2, "exit": 60, "day": 0}, {"symbol": "D", "contract": "D", "at": 61, "exit": 70, "day": 0}])
    assert len(run(t)) == 4
    assert [t["labels"][i] for i in run(t, {**ANY, "cap": 2})] == ["A", "B", "D"]


def test_the_declared_pick_rule_chooses_inside_one_minute():
    t = table([{"contract": "WIDE", "half_spread": 1.4, "at": 0, "day": 0}, {"contract": "TIGHT", "half_spread": 0.5, "at": 0, "day": 0}])
    assert t["labels"][run(t)[0]] == "WIDE"
    assert t["labels"][run(t, {**ANY, "pick": "tightest"})[0]] == "TIGHT"


def test_an_unknown_spread_fails():
    t = table([{"half_spread": float("nan"), "contract": "N", "at": 0, "day": 0}, {"contract": "K", "at": 40, "day": 0}])
    assert [t["labels"][i] for i in run(t)] == ["K"]


def test_the_search_runs_the_live_rule():
    rows = [{"symbol": f"S{k % 4}", "contract": f"C{k}", "side": "CE" if k % 3 else "PE", "at": k * 3, "exit": k * 3 + 20, "day": k % 3, "half_spread": 0.5 + (k % 5) / 2} for k in range(60)]
    t = table(rows)
    cand = {"switches": {"spread": "half-spread <= 1.5 %"}, "pick": "first", "cap": 2}
    assert s.live_rule_check(t, cand, run(t, cand))


def test_every_search_switch_value_is_a_live_value():
    t = table([{"day": 0}])
    masks = s.switch_values(t)
    for name, values in masks.items():
        for value in values:
            if name != "row":
                assert live.conditions_of(name, value)
    assert set(live.SWITCHES) <= set(masks)


def test_three_definitions_of_right_are_counted_apart():
    t = table([{"t1": 1.0, "r": 0.5, "rs": -10.0, "contract": "A", "at": 0, "day": 0}, {"t1": 0.0, "r": -1.0, "rs": 50.0, "contract": "B", "at": 40, "day": 0}])
    r = s.read_candidate(t, np.arange(2))
    assert (r["t1_pct"], r["net_r_win_pct"], r["managed_win_pct"]) == (50.0, 50.0, 50.0)
    assert r["avg_win_rs"] == 50 and r["avg_loss_rs"] == -10 and r["days_covered"] == 1


def test_a_window_counts_its_own_days_and_its_own_removed_share():
    t = table([{"contract": f"C{k}", "at": k * 40, "day": 0} for k in range(4)] + [{"contract": f"D{k}", "at": k * 40, "day": 2} for k in range(4)])
    r = s.read_candidate(t, np.array([0]), (0, 1))
    assert r["alerts_day"] == 1.0 and r["removed_pct"] == 75.0
    assert s.read_candidate(t, np.array([0]), (1, 2))["days_none_pct"] == 100.0


def test_the_luck_map_moves_facts_to_another_day_and_keeps_the_side():
    rows = [{"contract": f"C{d}{k}", "side": "CE" if k % 2 else "PE", "at": k, "day": d, "half_spread": float(d)} for d in range(3) for k in range(6)]
    t = table(rows)
    masks = {"spread": {"low": t["half_spread"] <= 0.5}}
    fake = s.shuffled_masks(t, masks, np.random.default_rng(1))
    today = t["half_spread"] <= 0.5
    assert not np.array_equal(fake["spread"]["low"], today) and fake["spread"]["low"][:6].tolist() != today[:6].tolist()


def test_settle_holds_keeps_one_position_per_hold_row():
    events = [{"family": "H", "symbol": "X", "at": 0, "holds": True, "plan_end": 100}, {"family": "H", "symbol": "X", "at": 50, "holds": True, "plan_end": 150}, {"family": "H", "symbol": "X", "at": 101, "holds": True, "plan_end": 200}]
    kept, dropped = s.settle_holds(events)
    assert [e["at"] for e in kept] == [0, 101] and dropped == 1


def test_a_candidate_leaning_on_one_regime_is_marked():
    rows = [{"contract": f"U{k}", "at": k * 40, "day": 0, "r": 1.0, "regime": 1.0} for k in range(12)] + [{"contract": f"D{k}", "at": k * 40, "day": 1, "r": -0.5, "regime": -1.0} for k in range(12)]
    t = table(rows)
    read = s.by_regime(t, np.arange(t["n"]))
    assert read["leans"] == "up" and read["spread_r"] == 1.5 and read["worst_r"] == -0.5 and read["rows"]["sideways"]["sessions"] == 0


def test_one_regime_alone_says_so():
    t = table([{"contract": f"U{k}", "at": k * 40, "day": 0, "r": 1.0} for k in range(12)])
    assert s.by_regime(t, np.arange(t["n"]))["leans"] == "one regime only: up"


def test_the_calibration_row_says_if_the_later_sessions_fell_inside():
    train = {"k|a|stock|CE": {f"2026-10-{10 + d}": [10, 4, 0.0] for d in range(6)}}
    got = s.calibration_rows(train, {"k|a|stock|CE": {"2026-11-02": [40, 16, 80.0]}}, 1.0)
    assert got[0]["inside"] and got[0]["test_pct"] == 40.0
    assert not s.calibration_rows(train, {"k|a|stock|CE": {"2026-11-02": [40, 36, 0.0]}}, 1.0)[0]["inside"]
    assert s.calibration_rows(train, {"k|a|stock|CE": {"2026-11-02": [5, 1, 0.0]}}, 1.0) == []    # too few later alerts: no read


def test_the_quote_read_is_never_older_than_its_limit():
    quotes = [(100.0, 99.0, 100.0, 0, 0, 1, 1, 10), (500.0, 98.0, 99.0, 0, 0, 1, 1, 10)]
    assert s.quote_at(quotes, 200.0)[0] == 100.0
    assert s.quote_at(quotes, 400.0) is None
    assert s.quote_after(quotes, 480.0)[0] == 500.0 and s.quote_after(quotes, 300.0) is None


# ── no look-ahead ──
def _bars(day: date, n: int, close: float) -> list[Bar]:
    start = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [Bar(start + timedelta(minutes=5 * k), close + k * 0.1, close + k * 0.1 + 1, close + k * 0.1 - 1, close + k * 0.1 + 0.2, 1000) for k in range(n)]


def _series() -> tuple[list[Bar], list[tuple]]:
    bars, daily, day = [], [], date(2026, 1, 1)
    while len(daily) < 170:
        if day.weekday() < 5:
            bars += _bars(day, 75, 100 + len(daily))
            daily.append((day, 100.0 + len(daily), 102.0 + len(daily), 99.0 + len(daily), 101.0 + len(daily)))
        day += timedelta(days=1)
    return bars, daily


def test_no_feature_reads_a_later_bar_or_day():
    bars, daily = _series()
    day = daily[-5][0]
    when = datetime(day.year, day.month, day.day, 11, 2, tzinfo=IST).timestamp()
    poisoned_bars = [b if b.ts.timestamp() < when - 300 else Bar(b.ts, 9e9, 9e9, 1.0, 9e9, 9e12) for b in bars]
    poisoned_days = [d if d[0] < day else (d[0], 9e9, 9e9, 1.0, 9e9) for d in daily]
    ev = {"at": when, "direction": 1, "session": day.isoformat(), "symbol": "X", "is_index": False}
    clean = features_of(ev, SymbolView(bars, daily), SymbolView(bars, daily), {}, {}, 100.0)
    dirty = features_of(ev, SymbolView(poisoned_bars, poisoned_days), SymbolView(poisoned_bars, poisoned_days), {}, {}, 100.0)
    for key, value in clean.items():
        assert value == pytest.approx(dirty[key], nan_ok=True), key
    assert clean["regime"] == 1.0 and clean["d_ema"] == 1.0


def test_a_call_and_a_put_read_the_same_fact_mirrored():
    bars, daily = _series()
    day = daily[-1][0]
    view = SymbolView(bars, daily)
    when = datetime(day.year, day.month, day.day, 12, 2, tzinfo=IST).timestamp()
    up, down = view.read(when, day, 1), view.read(when, day, -1)
    assert up["d_ema"] == -down["d_ema"] and up["rsi_day"] == pytest.approx(100 - down["rsi_day"]) and up["stretch_pct"] == pytest.approx(-down["stretch_pct"])


def test_the_history_walk_takes_the_stop_first_when_one_bar_holds_both():
    at = datetime(2026, 10, 15, 10, 0, tzinfo=IST)
    both = [Bar(at, 100, 111, 89, 100, 1)]
    hit, _, price, _, managed = s._history_walk(both, 0, 100.0, 1, 10.0)
    assert hit is False and price == 90.0 and managed == 90.0


def test_the_history_walk_moves_the_stop_to_cost_after_the_first_target():
    at = datetime(2026, 10, 15, 10, 0, tzinfo=IST)
    path = [Bar(at, 100, 111, 99, 110, 1), Bar(at + timedelta(minutes=5), 110, 110, 99, 100, 1)]
    hit, _, bracket, _, managed = s._history_walk(path, 0, 100.0, 1, 10.0)
    assert hit is True and bracket == 110.0 and managed == 100.0


def test_a_put_walks_the_mirror():
    at = datetime(2026, 10, 15, 10, 0, tzinfo=IST)
    hit, _, bracket, _, _ = s._history_walk([Bar(at, 100, 101, 89, 90, 1)], 0, 100.0, -1, 10.0)
    assert hit is True and bracket == 90.0
