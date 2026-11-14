"""T-3518: a personal F&O leg held into expiry gets a settlement + charge record apart from its order charges.
Fixed dates, fixture legs (no Kite): exercised ITM index option -> cash settlement at intrinsic + exercise STT at the
dated rate; OTM -> worthless, no STT; squared off before expiry -> no settlement, no exercise charge; stock option ITM
-> delivery pending, no P&L invented. The rules are config/derivatives_settlement.yaml and config/costs.yaml."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

import option_charges
from trades import expiry_settlement as es
from trades.personal_config import PersonalConfig, contract_expired
from trades.personal_trades import IST, PersonalTracker
from trades.storage import TradeRepository

COSTS = option_charges.load_costs()
DAY_END = datetime(2026, 11, 17, 16, 0, tzinfo=IST)   # passed in: the session owner's end of the expiry day


def _leg(**extra):
    """NIFTY 17 Nov 2026 25300 CE bought 75 at 100, held into expiry; the index closed 25500 (quote after the end)."""
    return {"id": "n1", "position_key": "NFO|NIFTY26N1725300CE|NRML", "status": "OPEN", "kind": "OPTION",
            "exchange": "NFO", "tradingsymbol": "NIFTY26N1725300CE", "underlying": "NIFTY", "product": "NRML",
            "option_type": "CE", "strike": 25300.0, "expiry": "2026-11-17", "side": "BUY", "quantity": 75,
            "lot_size": 75, "avg_price": 100.0, "realised": 0.0, "ltp": 199.5,
            "underlying_quote": {"ltp": 25500.0, "as_of": "2026-11-17T16:05:00+05:30"}, **extra}


@pytest.fixture()
def tracker(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    t = PersonalTracker(repo, PersonalConfig())
    t.initialize()
    return t


def test_an_exercised_itm_index_option_settles_in_cash_at_intrinsic_with_exercise_stt_at_the_dated_rate():
    rec = es.settlement_record(_leg(), day_end=DAY_END, costs=COSTS)
    assert rec["state"] == es.CASH_EXERCISED and rec["settlement"] == "CASH"
    assert rec["final_price"] == 25500.0 and rec["final_price_basis"] == "NSE INDEX_CLOSE"
    assert rec["intrinsic"] == 200.0 and rec["settlement_value"] == 15000.0       # 200 x 75 received
    assert rec["exercise_stt"]["pct_of_intrinsic"] == 0.15 and rec["charges"] == 22.5   # 0.15 % x 15,000
    assert rec["broker_last_price"] == 199.5                                       # Kite's figure beside, not used
    # the same leg expiring before the Finance Act 2026 rate (1 Apr 2026): the schedule in force that day, 0.125 %
    march = _leg(expiry="2026-03-31", underlying_quote={"ltp": 25500.0, "as_of": "2026-03-31T16:05:00+05:30"})
    old = es.settlement_record(march, day_end=datetime(2026, 3, 31, 16, 0, tzinfo=IST), costs=COSTS)
    assert old["exercise_stt"]["pct_of_intrinsic"] == 0.125 and old["charges"] == 18.75
    # a sold ITM option pays the intrinsic and no exercise STT (the buyer's tax)
    short = es.settlement_record(_leg(side="SELL"), day_end=DAY_END, costs=COSTS)
    assert short["settlement_value"] == -15000.0 and short["exercise_stt"] is None and short["charges"] == 0.0


def test_t3467_a_sensex_leg_settles_at_the_bse_index_close_before_7_dec_2026():
    """T-3467 (old code: no BSE rule before 7 Dec 2026, so a SENSEX leg held into its 3 Dec 2026 expiry was CASH_UNKNOWN
    and the personal view kept its last price). SEBI master circular 30 Dec 2024 ch. 5 cl. 1.1.9 / 2.1.9."""
    leg = _leg(exchange="BFO", tradingsymbol="SENSEX26D0380000CE", underlying="SENSEX", strike=80000.0,
               expiry="2026-12-03", quantity=20, lot_size=20, position_key="BFO|SENSEX26D0380000CE|NRML",
               underlying_quote={"ltp": 80150.0, "as_of": "2026-12-03T16:05:00+05:30"})
    rec = es.settlement_record(leg, day_end=datetime(2026, 12, 3, 16, 0, tzinfo=IST), costs=COSTS)
    assert rec["state"] == es.CASH_EXERCISED and rec["final_price_basis"] == "BSE INDEX_CLOSE"
    assert rec["intrinsic"] == 150.0 and rec["settlement_value"] == 3000.0          # 150 x 20 received
    late = es.settlement_record({**leg, "expiry": "2026-12-10", "underlying_quote": {
        "ltp": 80150.0, "as_of": "2026-12-10T16:05:00+05:30"}}, day_end=datetime(2026, 12, 10, 16, 0, tzinfo=IST),
        costs=COSTS)
    assert late["state"] == es.CASH_UNKNOWN and late["final_price"] is None    # 7 Dec 2026: constituent VWAP basis


def test_an_otm_index_option_expires_worthless_with_no_stt():
    rec = es.settlement_record(_leg(strike=25600.0), day_end=DAY_END, costs=COSTS)
    assert rec["state"] == es.EXPIRED_WORTHLESS and rec["settlement_value"] == 0.0
    assert rec["exercise_stt"] is None and rec["charges"] == 0.0


def test_an_unknown_final_settlement_price_stays_unknown_never_zero():
    early = _leg(underlying_quote={"ltp": 25500.0, "as_of": "2026-11-17T15:10:00+05:30"})   # before the day's end
    rec = es.settlement_record(early, day_end=DAY_END, costs=COSTS)
    assert rec["state"] == es.CASH_UNKNOWN and rec["charges"] is None and rec["settlement_value"] is None
    assert es.net_after_settlement(1000.0, rec) == (None, rec["reason"])
    # BSE before its first dated final-settlement rule (30 Dec 2024, T-3467): unknown with the reason
    sensex = _leg(exchange="BFO", tradingsymbol="SENSEX24D2782600CE", underlying="SENSEX", strike=82600.0,
                  expiry="2024-12-27", underlying_quote={"ltp": 84000.0, "as_of": "2024-12-27T16:05:00+05:30"})
    bse = es.settlement_record(sensex, day_end=datetime(2024, 12, 27, 16, 0, tzinfo=IST), costs=COSTS)
    assert bse["state"] == es.CASH_UNKNOWN and bse["charges"] is None and "no dated final settlement" in bse["reason"]


def test_a_square_off_before_expiry_has_no_settlement_and_no_exercise_charge(tracker):
    squared = _leg(status="CLOSED", close_kind="EXIT_FILLS", closed_quantity=75, closed_at="2026-11-17T05:00:00+00:00")
    assert es.settlement_record(squared, day_end=DAY_END, costs=COSTS) is None
    after = datetime(2026, 11, 18, 10, 0, tzinfo=IST)
    assert tracker._expiry_settlement(squared, COSTS, now=after) is None
    # the same leg gone from the account on its expiry day with no exit fill: held into expiry, settled
    held = {**squared, "close_kind": "NOT_IN_ACCOUNT", "closed_at": "2026-11-17T12:00:00+00:00"}
    rec = tracker._expiry_settlement(held, COSTS, now=after)
    assert rec is not None and rec["state"] == es.CASH_EXERCISED and rec["charges"] == 22.5
    assert es.net_after_settlement(7400.0, rec) == (7377.5, None)


def test_a_stock_option_itm_at_expiry_is_delivery_pending_with_no_invented_pnl():
    stock = _leg(tradingsymbol="RELIANCE26NOV1400CE", underlying="RELIANCE", strike=1400.0, expiry="2026-11-24",
                 quantity=500, lot_size=500, underlying_quote={"ltp": 1450.0, "as_of": "2026-11-24T16:05:00+05:30"})
    rec = es.settlement_record(stock, day_end=datetime(2026, 11, 24, 16, 0, tzinfo=IST), costs=COSTS)
    assert rec["settlement"] == "PHYSICAL" and rec["state"] == es.DELIVERY_PENDING
    assert rec["delivery"] == {"direction": "TAKE", "quantity": 500, "value_at_strike": 700000.0,
                               "if": "exercised / assigned in the money at expiry"}
    assert rec["settlement_value"] is None and rec["charges"] is None and "settlement pending" in rec["reason"]
    assert es.net_after_settlement(2500.0, rec) == (None, rec["reason"])


def test_the_day_book_settles_an_expired_index_leg_at_intrinsic_and_a_stock_leg_as_pending(tracker):
    now = datetime(2026, 11, 17, 19, 30, tzinfo=IST).astimezone(timezone.utc)
    expired = contract_expired(_leg(), now, PersonalConfig())
    assert expired is not None and expired["day_end"].startswith("2026-11-17T")
    leg = tracker._risk_inputs(_leg(), COSTS, day_basis=False, expired=expired)
    assert leg["status"] == "CLOSED" and leg["settle_basis"] == "FINAL_SETTLEMENT_INTRINSIC"
    assert leg["realised_gross"] == 7500.0 and leg["exercise_stt"] == 22.5          # (200 - 100) x 75; old: 0.15 % of LTP
    assert leg["settlement"]["state"] == es.CASH_EXERCISED
    stock = _leg(tradingsymbol="RELIANCE26NOV1400CE", underlying="RELIANCE", strike=1400.0, expiry="2026-11-17",
                 quantity=500, underlying_quote={"ltp": 1450.0, "as_of": "2026-11-17T16:05:00+05:30"})
    pending = tracker._risk_inputs(stock, COSTS, day_basis=False, expired=contract_expired(stock, now, PersonalConfig()))
    assert pending["realised_gross"] is None and "settlement pending" in pending["realised_reason"]
