"""T-2764: GIFT NIFTY contract resolution and refusal, basis and gap maths, the scorer and the RESEARCH label.
Fixed data, a fixed clock (IST instants passed in) and a fake Kite client: no network, no Kite login."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest

from market_data import gift_nifty as g

IST = timezone(timedelta(hours=5, minutes=30))
CFG = g.load_config()
NIFTY = "NSE:NIFTY 50"


def row(symbol="GIFTNIFTY26NOVFUT", name="GIFT NIFTY", expiry="2026-11-26", token=1001, segment="NSEIX", kind="FUT"):
    return {"exchange": "NSEIX", "tradingsymbol": symbol, "name": name, "expiry": expiry, "instrument_token": str(token),
            "segment": segment, "instrument_type": kind, "lot_size": "1"}


ROWS = [row(), row("GIFTNIFTY26DECFUT", expiry="2026-12-31", token=1002),
        row("GIFTNIFTY26OCTFUT", expiry="2026-10-29", token=1000),             # expired: never chosen
        row("GIFTBANKNIFTY26NOVFUT", name="GIFT BANKNIFTY", token=2001)]       # another index: another name


def at(day: int, hh: int, mm: int) -> datetime:
    return datetime(2026, 11, day, hh, mm, tzinfo=IST)


def test_near_month_is_resolved_from_the_dump_by_name_and_type():
    c = g.resolve_contract(ROWS, date(2026, 11, 4), CFG)
    assert (c["tradingsymbol"], c["instrument_token"], c["expiry"]) == ("GIFTNIFTY26NOVFUT", 1001, "2026-11-26")
    assert c["instrument"] == "NSEIX:GIFTNIFTY26NOVFUT"
    # after the November expiry the December contract is the near month
    assert g.resolve_contract(ROWS, date(2026, 11, 27), CFG)["tradingsymbol"] == "GIFTNIFTY26DECFUT"


def test_a_dump_without_the_contract_or_with_an_odd_row_is_refused():
    with pytest.raises(g.GiftMismatch, match="names held"):
        g.resolve_contract([row(name="SILVER")], date(2026, 11, 4), CFG)
    with pytest.raises(g.GiftMismatch, match="segment"):     # the forum oddity: the row is another market's contract
        g.resolve_contract([row(symbol="MCXSILVDEX", segment="MCX")], date(2026, 11, 4), CFG)
    with pytest.raises(g.GiftMismatch, match="symbol"):
        g.resolve_contract([row(symbol="MCXSILVDEX")], date(2026, 11, 4), CFG)
    with pytest.raises(g.GiftMismatch, match="unexpired"):
        g.resolve_contract([row(expiry="2026-10-29")], date(2026, 11, 4), CFG)


def test_a_quote_that_is_not_the_contract_is_refused():
    c = g.resolve_contract(ROWS, date(2026, 11, 4), CFG)
    ok = {"instrument_token": 1001, "last_price": 25100.0, "last_trade_time": "2026-11-04 15:29:58"}
    assert g.validate_quote(c, ok, 25000.0, CFG) == (25100.0, "2026-11-04 15:29:58")
    with pytest.raises(g.GiftMismatch, match="token"):
        g.validate_quote(c, {**ok, "instrument_token": 291849}, 25000.0, CFG)
    # the reported answer: ~10,700 with a 1970 time for a ~25,000 index
    with pytest.raises(g.GiftMismatch, match="not a real trade time"):
        g.validate_quote(c, {**ok, "last_price": 10698.45, "last_trade_time": "1970-01-01 05:30:00"}, 25000.0, CFG)
    with pytest.raises(g.GiftMismatch, match="not GIFT NIFTY"):
        g.validate_quote(c, {**ok, "last_price": 10698.45}, 25000.0, CFG)
    with pytest.raises(g.GiftMismatch, match="no last price"):
        g.validate_quote(c, {**ok, "last_price": 0}, 25000.0, CFG)


def test_target_session_follows_the_session_owner():
    assert g.target_session(at(4, 15, 35)) == date(2026, 11, 5)      # after the close: tomorrow's open
    assert g.target_session(at(5, 7, 0)) == date(2026, 11, 5)        # before the pre-open: today's open
    assert g.target_session(at(5, 9, 5)) == date(2026, 11, 5)        # inside the pre-open: today's open still ahead
    assert g.target_session(at(9, 20, 0)) == date(2026, 11, 11)      # 10 Nov 2026 is an NSE holiday
    assert g.estimate_cutoff(date(2026, 11, 5)) == at(5, 9, 0)       # the CM pre-open start


def test_basis_gap_and_score_maths():
    assert g.implied_open(25200.0, 90.0, 25010.0) == {"implied_open": 25110.0, "implied_gap_pct": 0.4,
                                                       "implied_gap_points": 100.0}
    s = g.score(25110.0, 25010.0, 25150.0)
    assert s == {"error_points": -40.0, "error_pct": -0.16, "actual_gap_pct": 0.56, "direction_hit": 1}
    assert g.score(25110.0, 25010.0, 24990.0)["direction_hit"] == 0


def test_summary_is_research_until_thirty_sessions():
    rows = [{"error_points": e, "error_pct": e / 250, "direction_hit": h} for e, h in ((-40, 1), (20, 1), (60, 0))]
    s = g.summarise(rows, CFG)
    assert (s["sessions"], s["label"], s["mean_abs_error_points"], s["direction_hit_rate"]) == (3, "RESEARCH", 40.0, 0.667)
    assert g.summarise(rows * 10, CFG)["label"] == "MEASURED"
    assert g.summarise([], CFG)["mean_abs_error_points"] is None


class FakeKite:
    def __init__(self):
        self.quotes: dict = {}
        self.calls: list = []

    async def instruments(self, exchange):
        assert exchange == "NSEIX"
        return ROWS

    async def quote(self, names):
        self.calls.append(list(names))
        return self.quotes


def _quote(kite, gift, nifty, nifty_open=None, token=1001):
    kite.quotes = {"NSEIX:GIFTNIFTY26NOVFUT": {"instrument_token": token, "last_price": gift,
                                               "last_trade_time": "2026-11-04 15:29:58"},
                   NIFTY: {"last_price": nifty, "ohlc": {"open": nifty_open}}}


def test_record_basis_estimate_and_score_end_to_end(tmp_path):
    store, kite = g.GiftStore(tmp_path / "gift.sqlite3"), FakeKite()
    run = lambda now: asyncio.run(g.record(kite, store, CFG, NIFTY, now))   # noqa: E731
    _quote(kite, 25100.0, 25000.0)
    first = run(at(4, 15, 15))     # the index close of this era (shared.session: INDEX.close)
    assert first.status == "RECORDED" and first.basis is None             # the close is not official yet
    assert kite.calls == [["NSEIX:GIFTNIFTY26NOVFUT", NIFTY]]             # ONE quote call: GIFT + NIFTY
    _quote(kite, 25080.0, 25010.0)
    closed = run(at(4, 15, 40))    # after the official close (INDEX.official_close)
    assert closed.basis["basis"] == 90.0 and closed.basis["gift_at"].startswith("2026-11-04T15:15")
    _quote(kite, 25200.0, 25010.0)
    run(at(5, 8, 30))
    est = g.current_estimate(store, CFG, at(5, 8, 31))
    assert (est["status"], est["implied_open"], est["implied_gap_pct"], est["label"]) == ("OK", 25110.0, 0.4, "RESEARCH")
    assert est["line"] == "GIFT NIFTY implies open ~+0.4% (not scored yet) · RESEARCH"
    assert "range_pct" not in est                                           # no range before scored sessions
    _quote(kite, 25210.0, 25180.0, nifty_open=25150.0)
    evening = run(at(5, 16, 0))
    assert evening.scored["error_points"] == -40.0 and evening.scored["direction_hit"] == 1
    assert g.summarise(store.scores(), CFG)["sessions"] == 1
    assert g.current_estimate(store, CFG, at(5, 16, 1))["summary"]["sessions"] == 1


def test_a_refused_quote_is_never_stored(tmp_path):
    store, kite = g.GiftStore(tmp_path / "gift.sqlite3"), FakeKite()
    _quote(kite, 10698.45, 25000.0, token=291849)
    out = asyncio.run(g.record(kite, store, CFG, NIFTY, at(4, 15, 30)))
    assert out.status == "REFUSED" and "token" in out.detail and store.latest() is None


def test_no_estimate_without_a_basis_or_after_a_roll(tmp_path):
    store = g.GiftStore(tmp_path / "gift.sqlite3")
    est = g.current_estimate(store, CFG, at(5, 8, 0))
    assert est["status"] == "NO_QUOTE" and est["label"] == "RESEARCH" and "line" not in est
    store.add_quote({"at": at(5, 8, 0).isoformat(), "target_session": "2026-11-05", "tradingsymbol": "GIFTNIFTY26DECFUT",
                     "instrument_token": 1002, "expiry": "2026-12-31", "ltp": 25300.0})
    assert g.current_estimate(store, CFG, at(5, 8, 1))["status"] == "NO_BASIS"
    store.set_basis({"session": "2026-11-04", "tradingsymbol": "GIFTNIFTY26NOVFUT", "gift_at": at(4, 15, 30).isoformat(),
                     "gift_ltp": 25100.0, "nifty_close": 25010.0, "basis": 90.0, "recorded_at": at(4, 15, 55).isoformat()})
    assert g.current_estimate(store, CFG, at(5, 8, 1))["status"] == "ROLLED"


def test_line_shows_the_range_and_error_once_scored():
    est = {"implied_gap_pct": 0.6, "range_pct": [0.3, 0.9],
           "summary": {"sessions": 12, "mean_abs_error_pct": 0.3, "label": "RESEARCH"}}
    assert g.line_text(est) == "GIFT NIFTY implies open ~+0.6% (range +0.3..+0.9%, error ±0.3% from 12 sessions) · RESEARCH"
