"""Owner 15 Nov 2026: the "Chance to recover by expiry" read (shared.contracts.strategy_math.recovery through the
strategy workbench, trades.day_range for the average day range). INFORMATION ONLY: market-implied odds, never advice.

Fails on the old code: there were no market-implied odds, no barrier touch odds, no time decay per session hour, no
move lines and no recovery part in the workbench answer. Every value is SIMULATED (shaped like the tracker's stored
legs and market-data's recorded day bars); fixed clock, the committed session schedule, no Kite, no network."""
from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from shared.contracts import option_facts as of
from shared.contracts import strategy_math as sm
from shared.contracts.strategy_math import Leg, Quote
from shared.session import IST
from trades import day_range, strategies, strategy_workbench as wb
from trades.storage import TradeRepository

EXPIRY = date(2026, 11, 17)                          # a NIFTY weekly (Tuesday)
MONDAY = datetime(2026, 11, 16, 11, 0, tzinfo=IST)   # in session, the day before expiry
SATURDAY = datetime(2026, 11, 14, 11, 0, tzinfo=IST)


def _d2(spot, level, years, vol, rate):
    return (math.log(spot / level) + (rate - 0.5 * vol * vol) * years) / (vol * math.sqrt(years))


def _n(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


# ── the odds match Black-Scholes N(d2) ──
def test_finish_odds_are_the_textbook_n_d2():
    # Hull, Options Futures and Other Derivatives, example 15.6: S 42, K 40, r 10 %, vol 20 %, T 0.5 -> d2 = 0.6278
    assert of.prob_finish_above(42, 40, 0.5, 0.2, 0.1) == pytest.approx(0.7349, abs=1e-4)
    assert of.prob_finish_above(25000, 25000, 0, 0.2, 0.1) == 0.0          # expired at the level: not above
    assert of.prob_touch(25000, 25000, 0.01, 0.15) == 1.0
    # reflection: touching a level is twice the (driftless) odds of finishing beyond it
    assert of.prob_touch(25000, 25500, 0.02, 0.15) == pytest.approx(2 * _n(-math.log(25500 / 25000) / (0.15 * 0.02 ** .5)))


def _mark(legs, spot, now, at=None):
    return sm.mark(legs, Quote(spot, at or now - timedelta(seconds=5)), now, index=True)


@pytest.mark.parametrize("kind,strike,premium", [("CE", 25000, 150.0), ("PE", 25000, 150.0)])
def test_a_long_option_finishes_past_breakeven_with_the_n_d2_odds(kind, strike, premium):
    leg = Leg(kind, "BUY", premium, lot_size=75, strike=strike, expiry=EXPIRY, iv=0.15,
              quote=Quote(60.0, MONDAY - timedelta(seconds=5)))
    marked, summary = _mark([leg], 24900.0, MONDAY), sm.payoff([leg])
    got = sm.recovery([leg], marked, summary, MONDAY, index=True, day_range={"points": 200.0, "basis": "test"})
    be = strike + premium if kind == "CE" else strike - premium
    years, rate = marked["legs"][0]["years"], marked["inputs"]["rate"]
    above = _n(_d2(24900.0, be, years, 0.15, rate))
    assert got["breakeven"]["price"] == be
    assert got["breakeven"]["points"] == pytest.approx(be - 24900.0)
    assert got["breakeven"]["pct"] == round((be - 24900.0) / 24900.0 * 100, 2)
    assert got["finish_odds"]["value"] == pytest.approx(above if kind == "CE" else 1 - above, abs=1e-4)
    assert got["odds_label"] == "market-implied odds, not a forecast"
    assert got["touch_odds"]["state"] == "APPROXIMATE" and "barrier approximation" in got["touch_label"]
    assert got["touch_odds"]["value"] == pytest.approx(of.prob_touch(24900.0, be, years, 0.15), abs=1e-4)
    assert got["information_only"] is True


def test_decay_is_rupees_per_session_hour_and_the_three_lines_are_pnl_at_expiry():
    leg = Leg("CE", "BUY", 150.0, lot_size=75, strike=25000, expiry=EXPIRY, quote=Quote(60.0, MONDAY))
    marked = _mark([leg], 24900.0, MONDAY)
    got = sm.recovery([leg], marked, sm.payoff([leg]), MONDAY, index=True,
                      day_range={"points": 200.0, "basis": "avg"})
    decay = got["decay"]
    assert decay["state"] == "MODELLED" and decay["value"] < 0                 # a long option loses value per hour
    assert decay["hours"] == 4.5 and decay["value"] == pytest.approx(decay["change"] / 4.5, abs=0.01)   # 11:00-15:30
    assert decay["until"] == "2026-11-16T15:30:00+05:30"
    stay, mine, theirs = got["lines"]
    assert (stay["key"], stay["pnl"]) == ("stay", -150.0 * 75)                 # 24900 at expiry: the premium is lost
    assert (mine["key"], mine["spot"], mine["pnl"]) == ("your_way", 25100.0, (100 - 150) * 75.0)
    assert (theirs["key"], theirs["spot"], theirs["pnl"]) == ("against", 24700.0, -150.0 * 75)
    no_range = sm.recovery([leg], marked, sm.payoff([leg]), MONDAY, index=True,
                           day_range={"points": None, "reason": "no recorded day bars of the underlying"})
    assert no_range["lines"][1] == {"key": "your_way", "spot": None, "move_points": None, "pnl": None,
                                    "reason": "no recorded day bars of the underlying"}


# ── a missing IV is unknown with the reason, never 0 ──
def test_no_quote_and_no_iv_is_unknown_with_the_reason_never_zero():
    leg = Leg("CE", "BUY", 150.0, lot_size=75, strike=25000, expiry=EXPIRY)    # no quote, no IV
    marked = _mark([leg], 24900.0, MONDAY)
    got = sm.recovery([leg], marked, sm.payoff([leg]), MONDAY, index=True)
    for part in ("finish_odds", "touch_odds", "decay"):
        assert got[part]["value"] is None and got[part]["state"] == "UNKNOWN"
        assert "no implied volatility" in got[part]["reason"]
    assert "25000 CE" in got["finish_odds"]["reason"] and "no quote and no IV" in got["finish_odds"]["reason"]
    assert got["breakeven"]["price"] == 25150.0                               # the exact parts still stand


# ── the expiry clock ends at the session close ──
def test_the_expiry_clock_ends_at_the_session_close():
    leg = Leg("PE", "BUY", 150.0, lot_size=75, strike=25000, expiry=EXPIRY, iv=0.15)
    last_half_hour = datetime(2026, 11, 17, 15, 0, tzinfo=IST)
    got = sm.recovery([leg], _mark([leg], 25100.0, last_half_hour), sm.payoff([leg]), last_half_hour, index=True)
    assert got["expiry"]["at"] == "2026-11-17T15:30:00+05:30"
    assert got["expiry"]["session_hours_left"] == 0.5 and got["expiry"]["sessions_after_today"] == 0
    assert got["decay"]["hours"] == 0.5 and got["decay"]["until"] == "2026-11-17T15:30:00+05:30"
    assert got["finish_odds"]["value"] is not None
    closed = datetime(2026, 11, 17, 15, 30, tzinfo=IST)
    after = sm.recovery([leg], _mark([leg], 25100.0, closed), sm.payoff([leg]), closed, index=True)
    assert after["expiry"]["session_hours_left"] == 0.0
    assert after["finish_odds"] == {"value": None, "state": "UNKNOWN",
                                    "reason": "the contract is past its expiry instant"}
    friday = datetime(2026, 11, 13, 15, 0, tzinfo=IST)                        # Fri 15:00 -> Mon, Tue: 0.5 + 6.25 + 6.25
    early = sm.recovery([leg], _mark([leg], 25100.0, friday), sm.payoff([leg]), friday, index=True)
    assert early["expiry"]["session_hours_left"] == 13.0


def test_off_market_shows_the_last_good_values_with_their_time():
    quoted = datetime(2026, 11, 13, 15, 29, tzinfo=IST)
    leg = Leg("CE", "BUY", 150.0, lot_size=75, strike=25000, expiry=EXPIRY, quote=Quote(60.0, quoted))
    got = sm.recovery([leg], _mark([leg], 24900.0, SATURDAY, at=quoted), sm.payoff([leg]), SATURDAY, index=True)
    assert got["market_open"] is False and got["quality"] == "OFF_MARKET"
    assert got["underlying"] == {"price": 24900.0, "at": quoted.isoformat()}
    assert got["finish_odds"]["value"] is not None                            # from the last good quote
    assert got["decay"]["hours"] == 6.25 and got["decay"]["until"] == "2026-11-16T15:30:00+05:30"   # Monday whole


# ── the workbench joins it, the day range comes from market-data's recorded day bars ──
def _pos(pid, *, ltp):
    at = (datetime(2026, 11, 16, 5, 29, 55, tzinfo=timezone.utc)).isoformat()
    return {"id": pid, "position_key": f"NFO|{pid}|NRML", "status": "OPEN", "kind": "OPTION", "underlying": "NIFTY",
            "tradingsymbol": "NIFTY26N1725000CE", "exchange": "NFO", "side": "BUY", "quantity": 75, "lot_size": 75,
            "expiry": EXPIRY.isoformat(), "product": "NRML", "strike": 25000, "option_type": "CE",
            "opened_at": "2026-11-13T04:00:00+00:00", "first_seen": "2026-11-13T04:00:00+00:00", "closed_at": None,
            "realised": 0.0, "unrealised": 0.0, "avg_price": 150.0, "ltp": ltp, "price_at": at,
            "price_source": "KITE_TICK", "underlying_quote": {"ltp": 24900.0, "price_at": at}, "account_id": "primary"}


class _Clock:
    @staticmethod
    def now():
        return datetime(2026, 11, 16, 5, 30, tzinfo=timezone.utc)


def _bars():
    days = [datetime(2026, 11, d, 0, 0, tzinfo=IST).isoformat() for d in (10, 11, 12, 13, 16)]
    return [[t, 0, 25100 + i, 24900 + i - 100 * (i % 2), 0, 0] for i, t in enumerate(days)]


def test_the_workbench_card_reads_the_average_day_range_and_an_unpriced_leg_stays_unknown(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    with repo.connect() as conn:
        for pos in (_pos("a", ltp=60.0), ):
            conn.execute("INSERT INTO personal_positions (id, position_key, status, opened_at, first_seen, closed_at, "
                         "updated_at, payload, account_id) VALUES (?,?,?,?,?,?,?,?,?)",
                         (pos["id"], pos["position_key"], "OPEN", pos["opened_at"], pos["first_seen"], None,
                          pos["opened_at"], json.dumps(pos), "primary"))
    seen = []

    def recorded(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"bars": {"day": _bars()}})

    failing = httpx.MockTransport(lambda request: httpx.Response(503, json={"detail": "down"}))
    ranges = day_range.DayRanges(transport=httpx.MockTransport(recorded))
    book = strategies.StrategyBook(repo, clock=_Clock())
    body = wb.Workbench(book, wb.KiteReads(transport=failing), day_range=ranges).read()
    [single] = body["single_legs"]
    rec = single["math"]["recovery"]
    # the last 4 completed sessions before Mon 16 Nov: ranges 200, 300, 200, 300 -> 250 points
    assert rec["lines"][1]["basis"].startswith("average high - low of the last 4 completed sessions (only 4")
    assert (rec["lines"][1]["spot"], rec["lines"][2]["spot"]) == (25150.0, 24650.0)
    assert seen[0]["symbol"] == "NIFTY" and rec["finish_odds"]["state"] == "MODELLED"
    wb.Workbench(book, wb.KiteReads(transport=failing), day_range=ranges).read()
    assert len(seen) == 1                                                     # one read per underlying per day

    with repo.connect() as conn:
        pos = _pos("a", ltp=None)
        conn.execute("UPDATE personal_positions SET payload = ? WHERE id = 'a'", (json.dumps(pos),))
    unpriced = wb.Workbench(book, wb.KiteReads(transport=failing)).read()["single_legs"][0]["math"]["recovery"]
    assert unpriced["finish_odds"]["value"] is None and "no implied volatility" in unpriced["finish_odds"]["reason"]
    assert unpriced["lines"][1]["reason"] == "the average day range is not read here"


def test_a_failed_day_bar_read_is_said_and_not_kept():
    calls = []

    def down(request):
        calls.append(1)
        return httpx.Response(503)

    ranges = day_range.DayRanges(transport=httpx.MockTransport(down))
    first = ranges("NIFTY", date(2026, 11, 16))
    assert first["points"] is None and first["reason"] == "market-data's recorded day bars could not be read"
    ranges("NIFTY", date(2026, 11, 16))
    assert len(calls) == 2


def test_t3792_market_data_with_no_instrument_list_yet_is_said_and_not_kept():
    """T-3792 (live 17 Nov 03:45): after a market-data restart the recorded read had no instrument list and answered
    empty lists; the card said the bars "could not be read". Old code: that reason."""
    calls = []

    def not_loaded(request):
        calls.append(1)
        return httpx.Response(200, json={"bars": {"minute": [], "5minute": [], "day": []}, "state": "NOT_LOADED"})

    ranges = day_range.DayRanges(transport=httpx.MockTransport(not_loaded))
    first = ranges("NIFTY", date(2026, 11, 16))
    assert first["points"] is None and first["reason"] == day_range.NOT_LOADED_REASON
    ranges("NIFTY", date(2026, 11, 16))
    assert len(calls) == 2                                     # asked again: not an answer of the day


def test_t3792_recorded_with_no_day_bars_is_not_a_failed_read():
    ranges = day_range.DayRanges(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"bars": {"day": []}, "state": "RECORDED"})))
    got = ranges("NIFTY", date(2026, 11, 16))
    assert got["points"] is None and got["reason"] == "no recorded day bars of the underlying"
