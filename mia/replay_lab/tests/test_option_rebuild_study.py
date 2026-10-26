"""Option idea rebuild study (26 Oct 2026): the one exit policy, measured slippage, liquidity class, the confirmation
entry and the one-bet cap, on SIMULATED bars (no replay cache, no Kite). The study reports; it never changes a rule."""
from __future__ import annotations

import json
import math
from datetime import date, datetime, time, timedelta

from orchestrator.ideas.options import Contract
from orchestrator.ideas.series import IST, Bar
from replay_lab.tools import option_rebuild_study as orb
from replay_lab.tools import target_exit_study as tes

DAY = date(2026, 10, 21)
CONTRACT = Contract("AXISBANK26OCT1260CE", 1, "AXISBANK", date(2026, 10, 27), 1260.0, "CE", 625)
SPREADS = {"half_spread_pct": {"stock|5-20": {"median": 1.0, "n": 3}, "stock|20-50": {"median": 0.8, "n": 3},
                               "index|100-250": {"median": 0.12, "n": 3}},
           "underlyings": {"AXISBANK": {"spread_pct": 1.2, "oi_lots": 900, "contracts": 3},
                           "IDEA": {"spread_pct": 3.0, "oi_lots": 9000, "contracts": 3}}}


def at(hm: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hm), IST)


def bars(start: str, prices) -> list[Bar]:
    return [Bar(at(start) + timedelta(minutes=i), p, p, p, p, 0) for i, p in enumerate(prices)]


def cand(premium, underlying=(), level=1260.0) -> tes.Candidate:
    return tes.Candidate("REAL_OPTION", "AXISBANK", DAY, CONTRACT, 20.0, at("10:20"), at("10:31"), 17.0,
                         [22.0, 24.0, 26.0], 1262.0, 20.0, premium, None, list(underlying), level, [])


def test_static_exit_is_stop_first_gap_at_the_open_and_15_15_last_close():
    assert orb.static_exit(bars("10:31", [20, 18, 16.5]), 17.0, 24.5)[::2] == (16.5, "STOP")
    gap = [Bar(at("10:31"), 16.0, 16.2, 15.9, 16.1, 0)]
    assert orb.static_exit(gap, 17.0, 24.5)[0] == 16.0                         # opened through the stop
    both = [Bar(at("10:31"), 20.0, 25.0, 16.0, 21.0, 0)]
    assert orb.static_exit(both, 17.0, 24.5)[2] == "STOP"                       # a bar touching both: stop first
    price, end, reason = orb.static_exit(bars("15:10", [20, 21, 21.5, 22, 22.5]), 17.0, math.inf)
    assert (price, reason, end) == (22.5, "SESSION_EXIT", at("15:15"))


def test_measured_half_spread_uses_the_bucket_and_the_nearest_measured_bucket():
    assert orb.half_spread_pct(SPREADS, "AXISBANK", 12.0) == 1.0
    assert orb.half_spread_pct(SPREADS, "AXISBANK", 400.0) == 0.8              # no >=250 stock bucket: nearest measured
    assert orb.half_spread_pct(SPREADS, "NIFTY", 150.0) == 0.12
    cfg = orb.costs_with({"slippage": {"use_half_spread_when_quoted": True, "fallback_pct_of_premium_per_side": 0.5}}, 1.0)
    assert cfg["slippage"]["fallback_pct_of_premium_per_side"] == 1.0


def test_liquidity_class_needs_oi_and_spread():
    assert orb.liquid(SPREADS, "AXISBANK") and not orb.liquid(SPREADS, "IDEA") and not orb.liquid(SPREADS, "SONACOMS")


def test_measure_spreads_reads_recorded_quotes(tmp_path):
    def q(sym, bid, ask, oi, lot=625, und="AXISBANK"):
        return json.dumps({"q": {"tradingsymbol": sym, "underlying": und, "lot_size": lot,
                                 "leg": {"bidprice": bid, "askPrice": ask, "openInterest": oi}}})
    f = tmp_path / "option_quotes.ndjson"
    f.write_text("\n".join([q("A1", 9.9, 10.1, 625 * 600), q("A1", 9.8, 10.2, 625 * 600), "not json",
                            q("A2", 0, 10, 1)]) + "\n", encoding="utf-8")
    got = orb.measure_spreads([f])
    assert got["contracts"] == 1                                               # a zero bid is no quote
    assert got["half_spread_pct"]["stock|5-20"]["median"] == 1.5               # median of 2 % and 4 % spreads, halved
    assert got["underlyings"]["AXISBANK"]["oi_lots"] == 600.0


def test_confirmation_entry_waits_for_a_5_minute_close_beyond_the_level_and_caps_the_chase():
    und = bars("10:31", [1259.0] * 8 + [1261.0] * 31)                          # the 10:39 bar closes 1261: candle ends 10:40
    c = cand(bars("10:31", [20.0 + 0.01 * i for i in range(40)]), und)
    got = orb.confirmed_entry(c, 5)
    assert got.activated_at == at("10:40") and abs(got.entry - 20.08) < 1e-9 and got.premium[0].ts == at("10:40")
    pricey = cand(bars("10:31", [20.0 + 0.2 * i for i in range(40)]), und)     # 21.6 at 10:40 > 20 x 1.05
    assert orb.confirmed_entry(pricey, 5) == "chase above the entry cap"
    assert orb.confirmed_entry(cand(c.premium, bars("10:31", [1259.0] * 39)), 5) == "never confirmed"
    assert orb.confirmed_entry(cand(c.premium, und, level=None), 5) == "no level"


def test_variant_skips_illiquid_and_cheap_premiums_and_prices_one_target_at_k_r():
    params, costs_cfg, _ = tes.study_config()
    c = cand(bars("10:31", [20.0, 21.0, 23.0]) + [Bar(at("10:34"), 24.0, 25.0, 23.9, 24.8, 0)])
    got = orb.variant_trade(c, orb.VARIANTS["V3 L + T1 1.5R / stop / 15:15"], params, costs_cfg, SPREADS)
    assert got["reason"] == "T1" and got["gross"] == (24.5 - 20.0) * 625      # T1 = 20 + 1.5 x 3
    idea = tes.Candidate(**{**c.__dict__, "contract": Contract("IDEA26OCT11CE", 2, "IDEA", date(2026, 10, 27), 11.0,
                                                               "CE", 71475)})
    assert orb.variant_trade(idea, orb.VARIANTS["V1 L + live exits"], params, costs_cfg, SPREADS) == "illiquid underlying"
    cheap = tes.Candidate(**{**c.__dict__, "entry": 4.0, "stop": 3.5})
    assert orb.variant_trade(cheap, orb.VARIANTS["V2 L + T1 1.0R / stop / 15:15"], params, costs_cfg, SPREADS) \
        == "premium below floor"


def test_one_bet_follows_nifty_direction_and_caps_same_side_open_ideas(monkeypatch):
    monkeypatch.setattr(orb, "nifty_side", lambda session, when: "CE")
    rows = [{"session": DAY.isoformat(), "side": "CE", "entry_at": at(f"10:0{i}").isoformat(),
             "exit_at": at("11:00").isoformat(), "net": 1.0} for i in range(5)]
    rows.append({"session": DAY.isoformat(), "side": "PE", "entry_at": at("10:06").isoformat(),
                 "exit_at": at("11:00").isoformat(), "net": 1.0})
    rows.append({"session": DAY.isoformat(), "side": "CE", "entry_at": at("11:05").isoformat(),
                 "exit_at": at("12:00").isoformat(), "net": 1.0})                    # the first three have exited
    kept, skipped = orb.one_bet(rows)
    assert [r["entry_at"][11:16] for r in kept] == ["10:00", "10:01", "10:02", "11:05"]
    assert skipped == {"same-side cap": 2, "against or no NIFTY direction": 1}


def test_holm_selection_rule_needs_enough_modelled_trades_and_real_not_below_b0():
    v = lambda e, n=400: {"exp_net": e, "n": n}  # noqa: E731
    layers = {"MODELLED": {"variants": {"B0 live rules": v(-5), "V2 a": v(30), "V3 b": v(50, 100), "V4 c": v(40)}},
              "REAL_OPTION": {"variants": {"B0 live rules": v(-100), "V2 a": v(-50), "V3 b": v(10), "V4 c": v(-150)}}}
    assert orb.select(layers) == "V2 a"


# ── T-2038: premium floor Rs 10, side follows NIFTY vs its open, premium holds the entry 3 minutes ────────────

def test_t2038_floor_skips_premiums_under_rs_10_and_side_follows_nifty(monkeypatch):
    params, costs_cfg, _ = tes.study_config()
    v = orb.T2038_VARIANTS
    c = cand(bars("10:31", [20.0, 21.0, 23.0]))
    cheap = tes.Candidate(**{**c.__dict__, "entry": 9.95, "stop": 8.0, "targets": [11.0, 12.0, 13.0]})
    assert orb.variant_trade(cheap, v["F1 premium floor Rs 10"], params, costs_cfg, SPREADS) \
        == "premium below the Rs 10 floor"
    assert isinstance(orb.variant_trade(c, v["F1 premium floor Rs 10"], params, costs_cfg, SPREADS), dict)
    seen = []
    monkeypatch.setattr(orb, "nifty_side", lambda session, when: seen.append(when) or "PE")
    assert orb.variant_trade(c, v["F2 side follows NIFTY vs open"], params, costs_cfg, SPREADS) \
        == "against or no NIFTY side"                                              # a CE while NIFTY is below its open
    assert seen == [at("10:31")]                                                    # read at the trigger minute
    monkeypatch.setattr(orb, "nifty_side", lambda session, when: None)
    assert orb.variant_trade(c, v["F4 F1 + F2"], params, costs_cfg, SPREADS) == "against or no NIFTY side"
    monkeypatch.setattr(orb, "nifty_side", lambda session, when: "CE")
    assert isinstance(orb.variant_trade(c, v["F5 F1 + F2 + L"], params, costs_cfg, SPREADS), dict)


def test_t2038_hold_enters_at_the_3_minute_mark_only_when_the_premium_is_at_or_above_the_entry():
    held = orb.held_entry(cand(bars("10:31", [19.0, 19.5, 20.4, 21.0, 22.0])), 3)
    assert held.activated_at == at("10:34") and held.entry == 20.4 and held.premium[0].ts == at("10:34")
    assert orb.held_entry(cand(bars("10:31", [21.0, 20.5, 19.9, 22.0])), 3) == "premium below the entry at the hold mark"
    assert orb.held_entry(cand(bars("10:31", [21.0, 21.0, 21.0])), 3) == "no premium after the hold mark"
    params, costs_cfg, _ = tes.study_config()
    got = orb.variant_trade(cand(bars("10:31", [19.0, 19.5, 20.4, 21.0, 22.0])),
                            orb.T2038_VARIANTS["F3 premium holds entry 3 min"], params, costs_cfg, SPREADS)
    assert got["entry_at"] == at("10:34").isoformat()


def test_t2038_selection_and_holm_use_the_f_rules_only_and_the_in_sample_day_is_excluded(monkeypatch):
    v = lambda e, n=400: {"exp_net": e, "n": n}  # noqa: E731
    layers = {"MODELLED": {"variants": {"B0 live rules": v(-5), "V1 L + live exits": v(99), "F1 a": v(30),
                                        "F2 b": v(20)}},
              "REAL_OPTION": {"variants": {"B0 live rules": v(-100), "V1 L + live exits": v(500), "F1 a": v(-50),
                                           "F2 b": v(10)}}}
    assert orb.select(layers, "t2038") == "F1 a"                                     # V1 is a baseline, never picked
    assert orb.tested("t2038") == ["F1 premium floor Rs 10", "F2 side follows NIFTY vs open",
                                   "F3 premium holds entry 3 min", "F4 F1 + F2", "F5 F1 + F2 + L"]
    monkeypatch.setattr(orb, "scan", lambda path: {"sessions": [f"2026-10-{d:02d}" for d in range(12, 27)]})
    _info, dev, hold = orb.layer_split("x", {"2026-10-26"})
    assert "2026-10-26" not in dev + hold and len(dev) + len(hold) == 14
