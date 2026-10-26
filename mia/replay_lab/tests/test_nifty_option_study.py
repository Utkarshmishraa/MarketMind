"""R-112 NIFTY-only option study (26 Oct 2026): the entry window, one open idea at a time, the expiry-day flag and
skip, and the selection rule, on SIMULATED bars (no replay cache, no Kite). The study reports; it never changes a
rule."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from orchestrator.ideas.options import Contract
from orchestrator.ideas.series import IST, Bar
from replay_lab.tools import nifty_option_study as nos
from replay_lab.tools import target_exit_study as tes

DAY = date(2026, 10, 21)                                    # a Wednesday: not a NIFTY weekly expiry (Tuesday)
CONTRACT = Contract("NIFTY26OCT2725500CE", 1, "NIFTY", date(2026, 10, 27), 25500.0, "CE", 75)
SPREADS = {"half_spread_pct": {"index|100-250": {"median": 0.12, "n": 3}}, "underlyings": {}}


def at(hm: str, day: date = DAY) -> datetime:
    return datetime.combine(day, time.fromisoformat(hm), IST)


def bars(start: str, prices) -> list[Bar]:
    return [Bar(at(start) + timedelta(minutes=i), p, p, p, p, 0) for i, p in enumerate(prices)]


def cand(activated: str, premium) -> tes.Candidate:
    return tes.Candidate("REAL_OPTION", "NIFTY", DAY, CONTRACT, 120.0, at(activated), at(activated), 100.0,
                         [125.0, 130.0], 25510.0, 150.0, premium, None, [], 25500.0, [])


def params() -> dict:
    return tes.study_config()[0]


def costs() -> dict:
    return tes.study_config()[1]


def test_window_skips_the_first_15_minutes_and_entries_from_14_30():
    assert not nos.in_window(DAY, at("09:29"))
    assert nos.in_window(DAY, at("09:30")) and nos.in_window(DAY, at("14:29"))
    assert not nos.in_window(DAY, at("14:30"))


def test_variant_trade_applies_window_and_expiry_skip_and_tags_the_expiry_day():
    c = cand("09:20", bars("09:20", [120, 121, 122, 140]))
    spec = nos.VARIANTS["N7 N2 + one open + window"]
    assert nos.variant_trade(c, spec, params(), costs(), SPREADS, lambda u, s: False) == "outside the entry window"
    late = cand("10:00", bars("10:00", [120, 121, 122, 151]))   # T1 = 120 + 1.5 x 20 = 150
    row = nos.variant_trade(late, spec, params(), costs(), SPREADS, lambda u, s: True)
    assert row["expiry_day"] is True and row["reason"] == "T1" and row["underlying"] == "NIFTY"
    skip = nos.VARIANTS["N9 N7 non-expiry days"]
    assert nos.variant_trade(late, skip, params(), costs(), SPREADS, lambda u, s: True) == "expiry day"
    assert isinstance(nos.variant_trade(late, skip, params(), costs(), SPREADS, lambda u, s: False), dict)


def test_live_rows_get_an_exit_time_for_the_one_open_cap():
    c = cand("10:00", bars("10:00", [120, 121, 99, 99]))                 # stop at 100 hit on the third bar
    row = nos.variant_trade(c, nos.VARIANTS["N8 live exits + one open + window"], params(), costs(), SPREADS,
                            lambda u, s: False)
    assert row["exit_at"] is not None and datetime.fromisoformat(row["exit_at"]) <= at("10:03")


def test_one_open_skips_ideas_while_one_is_open_and_counts_them():
    def r(entry: str, exit_: str) -> dict:
        return {"session": DAY.isoformat(), "underlying": "NIFTY", "entry_at": at(entry).isoformat(),
                "exit_at": at(exit_).isoformat()}
    kept, skipped = nos.one_open([r("10:00", "11:00"), r("10:30", "10:45"), r("11:00", "11:30")], 1)
    assert [k["entry_at"] for k in kept] == [at("10:00").isoformat(), at("11:00").isoformat()]
    assert skipped == {"one open at a time": 1}


def test_expiry_day_uses_the_replay_expiry_calendar():
    assert nos.expiry_day("NIFTY", date(2026, 10, 27)) is True           # Tuesday weekly
    assert nos.expiry_day("NIFTY", date(2026, 10, 19)) is True           # Tue 20 Oct holiday: Monday
    assert nos.expiry_day("NIFTY", DAY) is False


def test_selection_needs_trades_and_a_real_layer_not_below_the_live_rules():
    def layer(values: dict) -> dict:
        return {"variants": {n: {"n": v[0], "exp_net": v[1]} for n, v in values.items()}}
    names = list(nos.VARIANTS)
    model = layer({names[0]: (500, -50), names[1]: (150, 40), names[2]: (90, 90), names[3]: (200, 60)})
    real = layer({names[0]: (20, -100), names[1]: (10, 0), names[2]: (5, 50), names[3]: (8, -200)})
    assert nos.select({"MODELLED": model, "REAL_OPTION": real}) == names[1]    # names[3] is below N0 on REAL
    small = layer({names[0]: (50, -50), names[2]: (40, 90), names[1]: (20, 300)})
    assert nos.select({"MODELLED": small}) == names[2]                          # fallback >= 30 trades
