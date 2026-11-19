"""T-3529: multi-leg strategy research in the backtest (backtest.core.multileg). Synthetic days, a fixed friction stub
and the real cost schedule; no stored market data, no Kite, no orders.

Old code: there was no multi-leg unit at all (a spread could not be replayed, priced leg by leg, charged per leg or
compared with a control)."""
from __future__ import annotations

import json

import random
from datetime import date, datetime, timedelta

import pytest

from backtest import trial_ledger
from backtest.core import MODELLED, REAL_OPTION
from backtest.core import multileg as ml
from backtest.core.gate_rules import screen_only
from shared.contracts.option_contract import Contract
from shared.session import IST
from shared.contracts.bar import Bar
from option_charges import backtest_costs, load_costs, round_trip, schedule_for_trade

CFG = ml.load_config()
COSTS = backtest_costs(load_costs())
FLAT_H = 0.01


def _bar(day: date, hh: int, mm: int, o: float, c: float) -> Bar:
    return Bar(datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST), o, max(o, c), min(o, c), c, 0.0)


def _contract(expiry: date, strike: float, kind: str, tag: str = "") -> Contract:
    return Contract(f"NIFTY{expiry:%y%b%d}{strike:g}{kind}{tag}".upper(), 1, "NIFTY", expiry, float(strike), kind, 75, 0.05)


def _chain(expiries, lo=23000, hi=27000, step=50, tag=""):
    return [_contract(e, k, t, tag) for e in expiries for k in range(lo, hi + step, step) for t in ("CE", "PE")]


def _weekdays(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


class World:
    """A synthetic world: underlying bars per session, a catalogue per session and optional real option candles."""

    def __init__(self, days, spot: dict, catalogue, real: dict | None = None, vol=0.15, closes: dict | None = None):
        self.days, self.spot, self._catalogue, self.real, self._vol = list(days), spot, catalogue, real, vol
        self.closes = closes or {}
        self.rate, self.minutes, self.costs = 0.06, 5, COSTS
        self.friction = (lambda c, premium, at, s: FLAT_H, 0)
        self.catalogue_calls: list = []
        self.real_bars = (lambda c: self.real.get(c.tradingsymbol, [])) if real is not None else None

    def path(self, underlying, entry_day):
        return [ml.Mark(d, _bar(d, 9, 15, *self.spot[d][:1] * 2), _bar(d, 15, 25, *self.spot[d][1:] * 2),
                        self.closes.get(d)) for d in self.days if d >= entry_day]

    def vol(self, underlying, session):
        return self._vol

    def catalogue(self, underlying, session):
        self.catalogue_calls.append((underlying, session))
        return self._catalogue(session)

    def sessions(self, underlying):
        return [d.isoformat() for d in self.days]


# â”€â”€ 1. a bull call spread on a fixed synthetic day: exact payoff and exit â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def test_bull_call_spread_gives_the_exact_payoff_and_exit():
    d0, d1, d2 = date(2025, 3, 3), date(2025, 3, 4), date(2025, 3, 5)
    expiry = date(2025, 3, 13)
    chain = _chain([expiry], 24800, 25300)
    real = {c.tradingsymbol: [] for c in chain}
    marks = {"NIFTY25MAR1325000CE": [(120.0, 125.0), (126.0, 230.0), (231.0, 240.0)],
             "NIFTY25MAR1325200CE": [(40.0, 42.0), (43.0, 70.0), (71.0, 75.0)]}
    for sym, pairs in marks.items():
        real[sym] = [b for d, (o, c) in zip((d0, d1, d2), pairs) for b in (_bar(d, 9, 15, o, o), _bar(d, 15, 25, c, c))]
    world = World([d0, d1, d2], {d0: (25010, 25020), d1: (25030, 25150), d2: (25150, 25160)}, lambda s: chain, real)
    unit = ml.run_unit(CFG["templates"]["BULL_CALL_DEBIT"], world, "NIFTY", 1, d0, CFG["unit"], *world.friction)

    assert [leg["tradingsymbol"] for leg in unit["legs"]] == list(marks)   # ATM 25000 and 4 listed strikes higher
    assert [leg["entry"] for leg in unit["legs"]] == [121.2, 39.6]          # ask on the bought leg, bid on the sold one
    assert unit["price_label"] == "REAL"
    assert unit["net_premium"] == 6120.0 and unit["max_loss"] == 6120.0 and unit["max_profit"] == 8880.0
    assert unit["outcome"] == ml.TARGET and unit["exit_day"] == d1.isoformat() and unit["sessions_held"] == 2
    assert [leg["exit"] for leg in unit["legs"]] == [227.7, 70.7]            # bid on the long leg, ask on the short one
    assert unit["gross"] == round(75 * (227.7 - 121.2) - 75 * (70.7 - 39.6), 2) == 5655.0
    long_sched, _ = schedule_for_trade(COSTS, d0, d1)
    short_sched, _ = schedule_for_trade(COSTS, d0, d0)
    charges = (round_trip(121.2, 227.7, 75, long_sched, None, "NIFTY")
               + round_trip(70.7, 39.6, 75, short_sched, None, "NIFTY"))
    assert unit["charges"] == round(charges, 2)
    assert unit["net"] == round(5655.0 - charges, 2)
    assert unit["max_loss_after_costs"] == round(6120.0 + charges, 2)


def test_a_bull_call_spread_held_to_expiry_settles_at_its_payoff():
    days = _weekdays(date(2025, 3, 3), date(2025, 3, 13))
    expiry = date(2025, 3, 13)
    chain = _chain([expiry], 24800, 25300)
    spot = {d: (25010, 25010) for d in days}
    spot[expiry] = (25010, 25300)   # settles above the short strike: the full width
    world = World(days, spot, lambda s: chain)
    template = {**CFG["templates"]["BULL_CALL_DEBIT"], "exits": {"target_pct": 1000.0, "target_of": "MAX_PROFIT",
                                                                  "stop_pct": 1000.0, "time_stop_sessions": None}}
    unit = ml.run_unit(template, world, "NIFTY", 1, days[0], CFG["unit"], *world.friction)
    assert unit["price_label"] == "MODELLED" and unit["outcome"] == ml.EXPIRY and unit["exit_day"] == expiry.isoformat()
    assert unit["gross"] == round(200 * 75 - unit["net_premium"], 2) == unit["max_profit"]
    assert "UNVALIDATED" in unit["settlement"]
    # no day close stored: the last 5-minute close is the labelled stand-in
    assert unit["settlement_source"] == ml.STAND_IN and unit["settlement_price"] == 25300
    assert unit["settlement"].startswith(ml.SETTLED_STAND_IN.format(why=ml.STAND_IN_WHY["NO_DAY_CLOSE"]))


def test_t3550_an_expiry_settles_at_the_index_close_not_the_last_stored_bar():
    """T-3550 (old code: the expiry payoff read the last stored 5-minute close, 25300, as an UNVALIDATED stand-in):
    NSE settles an expiring index option at the index's closing value of the day (NSE Clearing), here 25120."""
    days = _weekdays(date(2025, 3, 3), date(2025, 3, 13))
    expiry = date(2025, 3, 13)
    chain = _chain([expiry], 24800, 25300)
    spot = {d: (25010, 25010) for d in days}
    spot[expiry] = (25010, 25300)
    world = World(days, spot, lambda s: chain, closes={expiry: 25120.0})
    template = {**CFG["templates"]["BULL_CALL_DEBIT"], "exits": {"target_pct": 1000.0, "target_of": "MAX_PROFIT",
                                                                  "stop_pct": 1000.0, "time_stop_sessions": None}}
    unit = ml.run_unit(template, world, "NIFTY", 1, days[0], CFG["unit"], *world.friction)
    assert unit["outcome"] == ml.EXPIRY and unit["settlement_source"] == ml.CLOSE and unit["settlement_price"] == 25120
    assert unit["gross"] == round(120 * 75 - unit["net_premium"], 2)          # 25000 CE worth 120, 25200 CE worthless
    assert [leg["exit"] for leg in unit["legs"]] == [120.0, 0.0]
    assert unit["settlement"].startswith(ml.SETTLED_AT_CLOSE) and ml.EXERCISE_NOTE in unit["settlement"]
    assert ml.summarise([unit])["settled"] == {ml.CLOSE: 1, ml.STAND_IN: 0}


@pytest.mark.parametrize("day, settle, source, why", [
    (date(2019, 12, 31), 25120.0, ml.STAND_IN, "UNKNOWN"),          # before the first dated rule (1 Jan 2020)
    (date(2025, 3, 13), None, ml.STAND_IN, "NO_DAY_CLOSE"),
    (date(2026, 11, 24), 25120.0, ml.CLOSE, None),                  # CAS era: still the index close
    (date(2026, 12, 8), 25120.0, ml.STAND_IN, "OTHER_BASIS"),       # from 7 Dec 2026: constituents' 15:00-15:30 VWAP
])
def test_t3550_the_settlement_basis_is_dated(day, settle, source, why):
    mark = ml.Mark(day, _bar(day, 9, 15, 25000, 25000), _bar(day, 15, 25, 25300, 25300), settle)
    price, got, note = ml.settlement_spot(mark)
    assert got == source
    assert price == (25120.0 if source == ml.CLOSE else 25300.0)
    assert note == (ml.SETTLED_AT_CLOSE if why is None else ml.SETTLED_STAND_IN.format(why=ml.STAND_IN_WHY[why]))


@pytest.mark.parametrize("day, expected", [
    (date(2024, 12, 26), (80300.0, ml.STAND_IN, ml.SETTLED_STAND_IN.format(why=ml.STAND_IN_WHY["UNKNOWN"]))),
    (date(2026, 12, 3), (80120.0, ml.CLOSE, ml.SETTLED_AT_CLOSE)),   # T-3467: SEBI master circular ch. 5 cl. 1.1.9
    (date(2026, 12, 10), (80300.0, ml.STAND_IN, ml.SETTLED_STAND_IN.format(why=ml.STAND_IN_WHY["OTHER_BASIS"]))),
])
def test_t3555_a_sensex_unit_settles_by_the_bse_rule(day, expected):
    """T-3555 / T-3467: a SENSEX unit reads the BSE rows: no rule before 30 Dec 2024 (never NSE's borrowed), the index
    close until 6 Dec 2026 (old code: UNKNOWN, a stand-in), SEBI para 4.9.1's constituent VWAP from 7 Dec 2026."""
    sensex = Contract("SENSEX26D1080000CE", 1, "SENSEX", day, 80000.0, "CE", 20, 0.05)
    assert ml.settlement_exchange(sensex) == "BSE" and ml.settlement_exchange(_contract(day, 25000, "CE")) == "NSE"
    mark = ml.Mark(day, _bar(day, 9, 15, 80000, 80000), _bar(day, 15, 25, 80300, 80300), 80120.0)
    assert ml.settlement_spot(mark, ml.settlement_exchange(sensex)) == expected


# â”€â”€ 2. a credit spread never loses more than its max loss after costs â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
@pytest.mark.parametrize("template", ["BULL_PUT_CREDIT", "BEAR_CALL_CREDIT", "IRON_CONDOR"])
def test_a_credit_spread_never_loses_more_than_its_max_loss_after_costs(template):
    days = _weekdays(date(2025, 3, 3), date(2025, 3, 13))
    expiry = date(2025, 3, 13)
    chain = _chain([expiry])
    closed = 0
    for seed in range(60):
        rnd = random.Random(seed)
        level, spot = 25000.0, {}
        for d in days:
            move = rnd.choice([-0.06, -0.03, -0.01, 0.0, 0.01, 0.03, 0.06])
            spot[d] = (level, level * (1 + move))
            level = spot[d][1]
        world = World(days, spot, lambda s: chain)
        h = rnd.choice([0.005, 0.05, 0.3, 0.8])   # up to absurdly wide spreads: liquidation may cost more than the width
        world.friction = (lambda c, p, at, s, h=h: h, 2)
        unit = ml.run_unit(CFG["templates"][template], world, "NIFTY", 1 if template != "BEAR_CALL_CREDIT" else -1,
                           days[0], CFG["unit"], *world.friction)
        if unit["outcome"] not in ml.CLOSED:
            continue
        closed += 1
        assert unit["net_premium"] < 0 or h > 0.05                      # a credit, unless the spread ate it
        assert unit["max_loss_after_costs"] == pytest.approx(unit["max_loss"] + unit["charges"], abs=0.011)
        assert unit["net"] >= -unit["max_loss_after_costs"] - 0.01, (seed, unit)
        assert unit["gross"] >= -unit["max_loss"] - 0.01
    assert closed >= 50


# â”€â”€ 3. legs come from that day's catalogue only â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def test_legs_are_chosen_from_the_entry_days_catalogue_only():
    days = _weekdays(date(2025, 3, 3), date(2025, 3, 13))
    later_expiry, expiry = date(2025, 3, 10), date(2025, 3, 13)
    entry_list = _chain([expiry], 24000, 26000, step=100)
    later_list = _chain([later_expiry, expiry], 24000, 26000, step=50)   # a nearer expiry and finer strikes added later

    def catalogue(session):
        return entry_list if session == days[0] else later_list
    world = World(days, {d: (25010, 25010) for d in days}, catalogue)
    for name in ("BULL_CALL_DEBIT", "BULL_PUT_CREDIT", "IRON_CONDOR", "LONG_STRADDLE"):
        world.catalogue_calls.clear()
        unit = ml.run_unit(CFG["templates"][name], world, "NIFTY", 1, days[0], CFG["unit"], *world.friction)
        assert world.catalogue_calls == [("NIFTY", days[0])]          # never a later session's list
        listed = {c.tradingsymbol for c in entry_list}
        assert unit["legs"] and all(leg["tradingsymbol"] in listed for leg in unit["legs"])
        assert unit["expiry"] == expiry.isoformat()
    bull = ml.run_unit(CFG["templates"]["BULL_CALL_DEBIT"], world, "NIFTY", 1, days[0], CFG["unit"], *world.friction)
    assert [leg["strike"] for leg in bull["legs"]] == [25000.0, 25400.0]   # 4 LISTED strikes of that day (100 apart)


def test_no_expiry_far_enough_is_not_evaluated():
    days = _weekdays(date(2025, 3, 3), date(2025, 3, 6))
    world = World(days, {d: (25010, 25010) for d in days}, lambda s: _chain([date(2025, 3, 6)]))
    unit = ml.run_unit(CFG["templates"]["BULL_CALL_DEBIT"], world, "NIFTY", 1, days[0], CFG["unit"], *world.friction)
    assert unit["outcome"] == ml.NOT_EVALUATED and unit["reason"] == "NO_EXPIRY_LISTED"


# â”€â”€ 4 and 5. research rows: MODELLED never reaches certification; controls exist and are counted â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def _research_world(real: bool):
    days = _weekdays(date(2025, 3, 3), date(2025, 5, 30))
    expiries = [d for d in days if d.weekday() == 3]
    rnd = random.Random(7)
    level, spot = 25000.0, {}
    for d in days:
        spot[d] = (level, level * (1 + rnd.uniform(-0.01, 0.01)))
        level = spot[d][1]
    chain = _chain(expiries, 23000, 27000, tag="" if real else ml.MODEL_TAG)
    candles = None
    if real:   # a crude synthetic premium: 300 at the money, 0.5 a point away, never below 5
        def premium(strike, s):
            return round(max(300.0 - abs(strike - s) * 0.5, 5.0), 2)
        candles = {c.tradingsymbol: [b for d in days if d <= c.expiry and (c.expiry - d).days <= 20
                                     for b in (_bar(d, 9, 15, premium(c.strike, spot[d][0]), premium(c.strike, spot[d][0])),
                                               _bar(d, 15, 25, premium(c.strike, spot[d][1]), premium(c.strike, spot[d][1])))]
                   for c in chain}
    return World(days, spot, lambda s: chain, candles), days


def _signals(days):
    picks = days[::9][:6]
    return {name: [{"underlying": "NIFTY", "side": 1 if i % 2 == 0 else -1, "entry_day": d.isoformat()} for i, d in enumerate(picks)]
            for name in CFG["signals"]["rows"]}


def _windows(days):
    iso = [d.isoformat() for d in days]
    return {"selection": set(iso[:len(iso) // 2]), "oos": set(iso[len(iso) // 2:])}


def test_modelled_results_never_reach_certification():
    world, days = _research_world(real=False)
    body = ml.research(CFG, _signals(days), world, _windows(days))
    assert body["rows"] and all(r["layer"] == MODELLED for r in body["rows"])
    for r in body["rows"]:
        assert r["status"] == ml.SCREEN_ONLY and r["certifiable"] is False and r["screen_only"] is True
        assert screen_only(r["layer"])
    assert body["proposals"] == []
    assert ml.proposals(body["rows"], 0) == []   # whatever the minimum


def test_real_candles_give_the_real_layer_and_a_mixed_unit_is_modelled():
    world, days = _research_world(real=True)
    body = ml.research(CFG, _signals(days), world, _windows(days))
    real_rows = [r for r in body["rows"] if r["splits"]["development"]["signal"]["n"]]
    assert real_rows and all(r["layer"] == REAL_OPTION and r["status"] == ml.STATUS for r in real_rows)
    assert all(r["certifiable"] is False for r in body["rows"])
    one = next(iter(world.real))
    del world.real[one]     # one contract without candles: any unit using it is MODELLED
    contract = next(c for c in world._catalogue(days[0]) if c.tradingsymbol == one)
    path = world.path("NIFTY", days[0])[:2]
    assert ml.price_leg(contract, path, world.real_bars, 0.15, 0.06, 5)["label"] == ml.MODEL


def test_every_research_row_has_its_matched_control_and_controls_are_counted_not_tried(tmp_path):
    world, days = _research_world(real=False)
    signals = _signals(days)
    body = ml.research(CFG, signals, world, _windows(days))
    rows = ml.registered_rows(CFG)
    assert len(rows) == len(CFG["signals"]["rows"]) * len(CFG["templates"]) == len(body["rows"])
    assert body["controls"] == [ml.CONTROL_PREFIX + r["name"] for r in rows]
    draws = CFG["control"]["draws_per_unit"]
    for r in body["rows"]:
        for split in ml.SPLITS:
            sig, ctl = r["splits"][split]["signal"], r["splits"][split]["control"]
            units = sum(sig["outcomes"].values())
            assert sum(ctl["outcomes"].values()) == draws * units      # every signal unit has its draws
        assert r["control_units"] == sum(r["splits"][s]["control"]["n"] for s in ml.SPLITS)
    assert any(r["control_units"] for r in body["rows"])
    assert any(r["splits"][s]["incremental"] for r in body["rows"] for s in ml.SPLITS)
    tries = ml.trial_rows(CFG, "abc123def456", "2026-11-14")
    assert len(tries) == len(rows) and not any(t["family"].startswith(ml.CONTROL_PREFIX) for t in tries)
    ledger = tmp_path / "trials.jsonl"
    assert trial_ledger.register(tries, ledger) == len(rows)
    assert trial_ledger.register(ml.trial_rows(CFG, "abc123def456", "2026-11-15"), ledger) == 0   # same version: no new try


def test_a_control_draw_is_reproducible_and_never_a_signal_day():
    pool = [f"2025-03-{d:02d}" for d in range(3, 29)]
    a = ml.control_days("ML_X", "NIFTY", "2025-03-03", pool, 5, 3529)
    assert a == ml.control_days("ML_X", "NIFTY", "2025-03-03", pool, 5, 3529) and len(a) == 5 and set(a) <= set(pool)


def test_the_config_and_preregistration_are_valid():
    assert ml.PREREGISTRATION.is_file()
    first_six = {"BULL_CALL_DEBIT", "BEAR_PUT_DEBIT", "BULL_PUT_CREDIT", "BEAR_CALL_CREDIT", "LONG_STRADDLE", "IRON_CONDOR"}
    prereg = json.loads(ml.PREREGISTRATION.read_text(encoding="utf-8"))
    # T-4069 step A: the twelve structures added 19 Nov 2026 are pre-registered in the addendum, before any result
    assert set(CFG["templates"]) == first_six | set(prereg["addenda"][0]["templates"])
    assert set(prereg["templates"]) == first_six and prereg["addenda"][0]["registered"] == "2026-11-19"
    bad = {**CFG, "templates": {"X": {**CFG["templates"]["IRON_CONDOR"], "legs": [
        {"side": "SELL", "type": "PE", "lots": 1, "strike": {"rule": "FROM_LEG", "leg": 0, "n": 1}}]}}}
    with pytest.raises(ml.ConfigError):
        ml.check_config(bad)
