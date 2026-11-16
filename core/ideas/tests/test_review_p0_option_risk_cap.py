"""Committee review 17 Nov 2026, P0: an option alert's plan stop never risks more than ``options.max_risk_pct`` of its
premium (the 12 Nov replay alerted PAGEIND NOV PE at entry 999.85 with the structural stop 280.05: 72 % of the premium at
risk). The alert is still made; the card says the chart stop's share in plain words and shows the capped plan stop; risk
per lot and the R targets use the plan stop. An alert inside the cap is unchanged. Fixed instants, mocked quotes; every
price is SIMULATED. Fails on the code before the change (no cap: the plan stop was 280.05)."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from ideas.ideas.option_lane import check, fire, fire_context, record, runner
from ideas.ideas.options import premium_levels
from ideas.ideas.store import IdeaStore
from shared.contracts.ideas_params import load_params
from shared.contracts.option_contract import Contract
from shared.session import IST

PARAMS = load_params()
AT = datetime(2026, 11, 12, 11, 0, tzinfo=IST)
PAGEIND = Contract("PAGEIND26NOV31000PE", 1, "PAGEIND", date(2026, 11, 24), 31000.0, "PE", 15, 0.05, "NFO")
SPOT, ENTRY = 30200.0, 999.85
FAR = 31646.9      # the underlying invalidation that maps to the replay's 280.05 at the entry's implied volatility
NEAR = 30500.0     # an invalidation inside the cap


def test_the_config_cap_is_35_percent_of_the_premium():
    assert PARAMS["options"]["max_risk_pct"] == 35.0


def test_a_structural_stop_beyond_the_cap_gives_the_capped_plan_stop_and_says_so():
    levels = premium_levels(ENTRY, SPOT, FAR, PAGEIND, AT, PARAMS)
    assert levels.structural_stop == 280.05                     # the chart stop, kept and named
    assert levels.stop == 649.95                                # 999.85 x 0.65 = 649.9025, up to the tick
    assert (ENTRY - levels.stop) / ENTRY * 100 <= 35.0
    risk = ENTRY - levels.stop
    assert levels.targets == (round(ENTRY + risk, 2), round(ENTRY + 1.5 * risk, 2), 1815.1)   # R of the plan stop
    assert levels.stop_note == ("The chart stop (280.05) would risk 72% of the premium: the plan stop is 649.95, "
                                "capped at 35% of the premium; risk and targets use the plan stop")


def test_a_stop_inside_the_cap_is_unchanged():
    levels = premium_levels(ENTRY, SPOT, NEAR, PAGEIND, AT, PARAMS)
    uncapped = premium_levels(ENTRY, SPOT, NEAR, PAGEIND, AT,
                              {**PARAMS, "options": {k: v for k, v in PARAMS["options"].items() if k != "max_risk_pct"}})
    assert levels == uncapped and levels.structural_stop is None and levels.stop_note is None
    assert (ENTRY - levels.stop) / ENTRY * 100 < 35.0


def _alert(invalidation: float):
    trigger = fire.Trigger("t-pageind", "PAGEIND", "PE", "INTRADAY_BREAKDOWN", "watchlist", 30250.0, AT, SPOT,
                           invalidation, "Not tested yet")
    verdict = check.Verdict(True, None, True, "Alert sent", {"bid": 999.0, "ask": ENTRY, "oi_lots": 700.0})
    d = runner._decision(trigger, PAGEIND, verdict, AT, PARAMS, None, None, {"slippage_ticks": 0})
    return fire_context.judge(d, None, AT, None, PARAMS, None)


def test_the_lane_card_shows_the_plan_stop_the_plain_line_and_risk_per_lot_from_the_plan_stop(tmp_path):
    d = _alert(FAR)
    assert d.state == record.ALERTED and d.stop == 649.95
    assert d.context["risk_rs_per_lot"] == pytest.approx((ENTRY - 649.95) * 15)       # Rs 5,248.50, not Rs 10,796
    store = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    store.initialize()
    store.desk_confirms = False
    out = record.record(store, d)
    with store.connect() as conn:
        message = conn.execute("SELECT message FROM notification_inbox WHERE event_id=?", (out["event_id"],)).fetchone()[0]
    assert "stop 649.95" in message and "The chart stop (280.05) would risk 72% of the premium" in message


def test_the_lane_card_inside_the_cap_has_no_plain_line():
    d = _alert(NEAR)
    assert d.state == record.ALERTED and d.stop_note is None and d.stop < ENTRY


# P0 check 17 Nov 2026 (live paper row of 16 Nov: BANKNIFTY NOV 61400 CE, entry 491.7, stop 3.65 = 99.3 % of the premium
# at risk, GET /api/ideas/paper-today). Producer: the options lane, source my_strategy (MY_BANKNIFTY_TREND_CALLS_SAME_DAY,
# a same-day row, so no far backstop): runner._decision -> option_lane/contract.levels -> options.premium_levels. Its
# underlying invalidation 58,540.43 (4.6 % under the 61,347.9 spot) mapped at the ask's implied volatility to 3.65, kept by
# min() against the 17.5 % floor. Decided 16 Nov, before the cap; the cap sits in that same branch, so it applies now.
BANK = Contract("BANKNIFTY26NOV61400CE", 15961602, "BANKNIFTY", date(2026, 11, 23), 61400.0, "CE", 30, 0.05, "NFO")
BANK_AT = datetime(2026, 11, 16, 9, 30, 17, tzinfo=IST)


class _SameDay:   # the My strategy row's only field the levels read (my_strategies.Strategy.holds_overnight)
    holds_overnight = False


def test_the_16_nov_banknifty_my_strategy_stop_is_now_capped_through_the_one_function():
    trigger = fire.Trigger("t-bank", "BANKNIFTY", "CE", "MY_BANKNIFTY_TREND_CALLS_SAME_DAY", fire.MY_STRATEGY, None,
                           datetime(2026, 11, 16, 9, 30, tzinfo=IST), 61347.9, 58540.43, "No edge yet")
    verdict = check.Verdict(True, None, True, "Alert sent", {"bid": 490.05, "ask": 491.7, "oi_lots": 7035.0})
    d = runner._decision(trigger, BANK, verdict, BANK_AT, PARAMS, _SameDay(), None, {"slippage_ticks": 0})
    assert d.state == record.ALERTED and d.entry == 491.7
    assert d.stop == 319.65                                   # 491.7 x 0.65 = 319.605, up to the tick
    assert (d.entry - d.stop) / d.entry * 100 <= 35.0
    assert "would risk 99% of the premium" in d.stop_note     # the chart stop (about 3.65) named, not the plan

