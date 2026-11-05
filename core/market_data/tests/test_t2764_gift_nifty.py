"""T-2764: GIFT NIFTY contract resolution and refusal, basis and gap maths, the scorer and the RESEARCH label.
Fixed data, a fixed clock (IST instants passed in) and a fake Kite client: no network, no Kite login."""
from __future__ import annotations

import asyncio
from datetime import date, datetime

import pytest

from market_data import gift_nifty as g

IST = g.IST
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
    # owner 5 Nov: the latest read before the OPEN counts (the 09:05 pre-open read included)
    assert g.estimate_cutoff(date(2026, 11, 5)) == at(5, 9, 15)
    assert g.preopen_start(date(2026, 11, 5)) == at(5, 9, 0)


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
    def __init__(self, rows=None):
        self.quotes: dict = {}
        self.calls: list = []
        self.rows = ROWS if rows is None else rows
        self.error = None

    async def instruments(self, exchange):
        assert exchange == "NSEIX"
        if self.error is not None:
            raise self.error
        return self.rows

    async def quote(self, names):
        self.calls.append(list(names))
        return self.quotes


def _quote(kite, gift, nifty, nifty_open=None, token=1001, stamp="2026-11-04 15:29:58",
           name="NSEIX:GIFTNIFTY26NOVFUT", close=None):
    kite.quotes = {name: {"instrument_token": token, "last_price": gift, "last_trade_time": stamp,
                          "ohlc": {"close": close}},
                   NIFTY: {"last_price": nifty, "ohlc": {"open": nifty_open}}}


# ── owner 5 Nov 2026: the index row Kite shows first, the future only when no index row exists ──────────────────────
def index_row(symbol="GIFT NIFTY", name="GIFT NIFTY", token=291849, segment="INDICES"):
    """The dump's GIFT NIFTY index row (Kite forum 14294: NSEIX, EQ, segment INDICES, no expiry)."""
    return {"exchange": "NSEIX", "tradingsymbol": symbol, "name": name, "expiry": "", "instrument_token": str(token),
            "segment": segment, "instrument_type": "EQ", "lot_size": "0"}


def test_the_index_row_is_preferred_over_the_future():
    c = g.resolve_contract([*ROWS, index_row()], date(2026, 11, 4), CFG)
    assert (c["kind"], c["tradingsymbol"], c["instrument_token"], c["expiry"]) == ("INDEX", "GIFT NIFTY", 291849, "")
    assert c["instrument"] == "NSEIX:GIFT NIFTY"
    # no index row in the dump: the near-month future (fallback)
    assert g.resolve_contract(ROWS, date(2026, 11, 4), CFG)["kind"] == "FUT"


def test_an_index_row_that_fails_the_checks_is_refused_not_swapped_for_the_future():
    with pytest.raises(g.GiftMismatch, match="index row.*symbol 'MCXSILVDEX'"):
        g.resolve_contract([*ROWS, index_row(symbol="MCXSILVDEX")], date(2026, 11, 4), CFG)
    with pytest.raises(g.GiftMismatch, match="ambiguous"):
        g.resolve_contract([index_row(), index_row(token=291850)], date(2026, 11, 4), CFG)
    with pytest.raises(g.GiftMismatch, match="no instrument token"):
        g.resolve_contract([index_row(token=0)], date(2026, 11, 4), CFG)
    # another market's index row (another name or segment) is not GIFT NIFTY: the future answers
    assert g.resolve_contract([*ROWS, index_row(name="GIFT BANKNIFTY")], date(2026, 11, 4), CFG)["kind"] == "FUT"
    with pytest.raises(g.GiftMismatch, match="no NSEIX INDICES row"):
        g.resolve_contract([index_row(segment="MCX")], date(2026, 11, 4), CFG)


def test_a_stale_quote_is_refused():
    c = g.resolve_contract([index_row()], date(2026, 11, 5), CFG)
    q = {"instrument_token": 291849, "last_price": 25100.0, "last_trade_time": "2026-11-05 08:29:58"}
    assert g.validate_quote(c, q, 25000.0, CFG, at(5, 8, 30))[0] == 25100.0
    with pytest.raises(g.GiftMismatch, match="stale"):     # yesterday's last trade read at 08:30
        g.validate_quote(c, {**q, "last_trade_time": "2026-11-04 23:40:00"}, 25000.0, CFG, at(5, 8, 30))


def test_the_index_row_is_read_and_stored(tmp_path):
    store, kite = g.GiftStore(tmp_path / "gift.sqlite3"), FakeKite([*ROWS, index_row()])
    _quote(kite, 25100.0, 25000.0, token=291849, stamp="2026-11-04 21:29:50", name="NSEIX:GIFT NIFTY")
    out = asyncio.run(g.record(kite, store, CFG, NIFTY, at(4, 21, 30), slot="night"))
    assert out.status == "RECORDED" and out.row["tradingsymbol"] == "GIFT NIFTY" and out.row["expiry"] == ""
    assert kite.calls == [["NSEIX:GIFT NIFTY", NIFTY]]


def test_kite_not_logged_in_is_skipped_without_a_kite_call_and_kept(tmp_path):
    from market_data.kite import KiteError
    store, kite = g.GiftStore(tmp_path / "gift.sqlite3"), FakeKite()
    out = asyncio.run(g.record(kite, store, CFG, NIFTY, at(5, 8, 30), slot="morning", logged_in=False))
    assert (out.status, out.detail, kite.calls) == ("SKIPPED", "Kite not logged in", [])
    assert store.last_read()["status"] == "SKIPPED" and store.last_read()["slot"] == "morning"
    view = g.status_view(store, CFG, at(5, 8, 31), None)            # after a restart: the kept outcome says why
    assert view["last_recording"]["detail"] == "Kite not logged in"
    kite.error = KiteError("Kite session expired", "TOKEN_EXPIRED")   # a token Kite rejects: the same skip
    assert asyncio.run(g.record(kite, store, CFG, NIFTY, at(5, 8, 45), slot="morning_retry")).status == "SKIPPED"


def test_the_startup_read_reads_only_when_no_read_exists_for_the_coming_open(tmp_path):
    store, kite = g.GiftStore(tmp_path / "gift.sqlite3"), FakeKite()
    # the 15:25 basis read (before the official close) is not a read for the coming open's estimate
    store.add_quote({"at": at(4, 15, 25).isoformat(), "target_session": "2026-11-05", "tradingsymbol": "GIFTNIFTY26NOVFUT",
                     "instrument_token": 1001, "expiry": "2026-11-26", "ltp": 25100.0})
    _quote(kite, 25200.0, 25010.0, stamp="2026-11-05 08:49:00")
    first = asyncio.run(g.record(kite, store, CFG, NIFTY, at(5, 8, 50), slot="startup"))
    assert first.status == "RECORDED" and len(kite.calls) == 1
    again = asyncio.run(g.record(kite, store, CFG, NIFTY, at(5, 8, 55), slot="startup"))
    assert again.status == "ALREADY_READ" and len(kite.calls) == 1        # no second Kite call


def test_the_basis_is_taken_at_the_morning_read_when_the_stack_rested_overnight(tmp_path):
    store, kite = g.GiftStore(tmp_path / "gift.sqlite3"), FakeKite()
    _quote(kite, 25100.0, 25000.0, stamp="2026-11-04 15:24:58")
    assert asyncio.run(g.record(kite, store, CFG, NIFTY, at(4, 15, 25), slot="basis")).basis is None   # in session
    _quote(kite, 25200.0, 25010.0, stamp="2026-11-05 08:29:58")      # NIFTY's last value = the 4 Nov close
    morning = asyncio.run(g.record(kite, store, CFG, NIFTY, at(5, 8, 30), slot="morning"))
    assert morning.basis["basis"] == 90.0 and morning.basis["gift_at"].startswith("2026-11-04T15:25")
    est = g.current_estimate(store, CFG, at(5, 9, 0))
    assert (est["status"], est["implied_open"], est["gift_at"][11:16]) == ("OK", 25110.0, "08:30")
    # inside the pre-open NIFTY's value is no longer the close: no basis taken there
    store2 = g.GiftStore(tmp_path / "g2.sqlite3")
    _quote(kite, 25100.0, 25000.0, stamp="2026-11-04 15:24:58")
    asyncio.run(g.record(kite, store2, CFG, NIFTY, at(4, 15, 25)))
    _quote(kite, 25200.0, 25060.0, stamp="2026-11-05 09:04:58")
    assert asyncio.run(g.record(kite, store2, CFG, NIFTY, at(5, 9, 5), slot="preopen")).basis is None


# ── owner 5 Nov 2026: the strip's live value ──────────────────────────────────────────────────────────────────────────
def test_the_live_value_rides_the_index_answer_with_its_change_since_the_nse_close(tmp_path):
    store, kite = g.GiftStore(tmp_path / "gift.sqlite3"), FakeKite([*ROWS, index_row()])
    store.add_quote({"at": at(4, 15, 25).isoformat(), "target_session": "2026-11-05", "tradingsymbol": "GIFT NIFTY",
                     "instrument_token": 291849, "expiry": "", "ltp": 23950.0})
    _quote(kite, 24344.0, 23950.0, token=291849, stamp="2026-11-05 00:29:58", name="NSEIX:GIFT NIFTY", close=23900.0)
    live = g.GiftLive(kite, store, NIFTY, clock=lambda: at(5, 0, 30))

    async def two_reads():
        first = await live.read(CFG)          # the first value is waited for (briefly)
        second = await live.read(CFG)         # inside refresh_seconds: no second Kite call
        return first, second
    first, second = asyncio.run(two_reads())
    v = first["live"]
    assert (v["ltp"], v["change"], v["change_pct"], v["reference"], v["state"]) == (24344.0, 394.0, 1.65, "NSE_CLOSE", "LIVE")
    assert second["live"] == v and len(kite.calls) == 1
    out = g.status_view(store, CFG, at(5, 0, 30), None, first)
    assert out["live"]["ltp"] == 24344.0 and out["live_error"] is None


def test_t2912_the_live_value_without_a_close_read_shows_no_change_and_a_refusal_is_reported(tmp_path):
    """T-2912: Kite's GIFT previous close (here 23,950) is never the strip's change reference."""
    store, kite = g.GiftStore(tmp_path / "gift.sqlite3"), FakeKite([index_row()])
    _quote(kite, 24344.0, 23950.0, token=291849, stamp="2026-11-05 00:29:58", name="NSEIX:GIFT NIFTY", close=23950.0)
    v = asyncio.run(g.GiftLive(kite, store, NIFTY, clock=lambda: at(5, 0, 30)).read(CFG))["live"]
    assert (v["ltp"], v["change"], v["change_pct"], v["reference"]) == (24344.0, None, None, None)
    assert v["reference_reason"] == g.NO_CLOSE_READ and "kite_previous_close" not in v
    # the forum oddity: another contract's price for "NSEIX:GIFT NIFTY": refused, nothing shown, the reason reported
    _quote(kite, 10698.45, 23950.0, token=291849, stamp="2026-11-05 00:29:58", name="NSEIX:GIFT NIFTY")
    out = asyncio.run(g.GiftLive(kite, store, NIFTY, clock=lambda: at(5, 0, 30)).read(CFG))
    assert out["live"] is None and "not GIFT NIFTY" in out["live_error"]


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
    _quote(kite, 25200.0, 25010.0, stamp="2026-11-05 08:29:58")
    run(at(5, 8, 30))
    est = g.current_estimate(store, CFG, at(5, 8, 31))
    assert (est["status"], est["implied_open"], est["implied_gap_pct"], est["label"]) == ("OK", 25110.0, 0.4, "RESEARCH")
    assert est["line"] == "GIFT NIFTY implies open ~+0.4% (not scored yet) · RESEARCH"
    assert "range_pct" not in est                                           # no range before scored sessions
    _quote(kite, 25210.0, 25180.0, nifty_open=25150.0, stamp="2026-11-05 15:59:58")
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


def test_t2910_the_index_rows_roll_check_compares_the_instrument_not_only_the_symbol(tmp_path):
    """T-2910: the INDEX row's tradingsymbol is always 'GIFT NIFTY', so the old symbol-only check never fired for it.
    Another instrument token under the same symbol (Kite re-mapped the row) is not like-for-like: ROLLED."""
    store = g.GiftStore(tmp_path / "gift.sqlite3")
    store.add_quote({"at": at(4, 15, 25).isoformat(), "target_session": "2026-11-05", "tradingsymbol": "GIFT NIFTY",
                     "instrument_token": 291849, "expiry": "", "ltp": 23990.0})
    store.set_basis({"session": "2026-11-04", "tradingsymbol": "GIFT NIFTY", "gift_at": at(4, 15, 25).isoformat(),
                     "gift_ltp": 23990.0, "nifty_close": 23900.0, "basis": 90.0, "recorded_at": at(4, 15, 40).isoformat()})
    store.add_quote({"at": at(5, 8, 0).isoformat(), "target_session": "2026-11-05", "tradingsymbol": "GIFT NIFTY",
                     "instrument_token": 291849, "expiry": "", "ltp": 24100.0})
    assert g.current_estimate(store, CFG, at(5, 8, 1))["status"] == "OK"          # the same instrument: an estimate
    store.add_quote({"at": at(5, 8, 30).isoformat(), "target_session": "2026-11-05", "tradingsymbol": "GIFT NIFTY",
                     "instrument_token": 777001, "expiry": "", "ltp": 24120.0})
    est = g.current_estimate(store, CFG, at(5, 8, 31))
    assert est["status"] == "ROLLED" and "token 291849 -> 777001" in est["reason"]
    # the near-close basis (no basis row) carries the instrument of the quote it came from
    store2 = g.GiftStore(tmp_path / "g2.sqlite3")
    store2.add_quote({"at": at(4, 15, 25).isoformat(), "target_session": "2026-11-05", "tradingsymbol": "GIFT NIFTY",
                      "instrument_token": 291849, "expiry": "", "ltp": 23990.0})
    store2.add_quote({"at": at(5, 8, 30).isoformat(), "target_session": "2026-11-05", "tradingsymbol": "GIFT NIFTY",
                      "instrument_token": 777001, "expiry": "", "ltp": 24120.0})
    assert g.current_estimate(store2, CFG, at(5, 8, 31), nifty_last=NIFTY_LAST)["status"] == "ROLLED"


def test_gift_rides_the_indices_answer_live(tmp_path, monkeypatch):
    """The strip's ONE index poll (/api/market/indices) carries GIFT NIFTY's live value from the index row, off-market
    too (00:30 IST here is outside NSE hours; GIFT trades), next to the NIFTY rows."""
    from fastapi.testclient import TestClient

    from market_data.api import create_app
    from market_data.chain import InsightData
    from market_data.providers import KITE
    from market_data.snapshots import SnapshotStore

    monkeypatch.setenv("INSIGHT_DATA_CACHE", str(tmp_path))
    kite = FakeKite([*ROWS, index_row()])
    _quote(kite, 24344.0, 23950.0, token=291849, stamp="2026-11-05 00:29:58", name="NSEIX:GIFT NIFTY", close=23950.0)

    class Sources:
        async def indices(self):
            return {"source": "KITE_CLOSED", "provider": "OTHER",
                    "indices": [{"symbol": "NIFTY", "last": 23950.0, "change": 0.0, "percent_change": 0.0}]}

    app = create_app(data=InsightData(kite), store=SnapshotStore(tmp_path / "s.db"), record=False, sources=Sources())
    app.state.gift_live.clock = lambda: at(5, 0, 30)
    body = TestClient(app).get("/api/market/indices").json()
    live = body["gift_nifty"]["live"]
    # no GIFT read at the last NSE close in this store: no change (T-2912: never Kite's previous close)
    assert (live["ltp"], live["tradingsymbol"], live["change"], live["state"]) == (24344.0, "GIFT NIFTY", None, "LIVE")
    assert body["indices"][0]["symbol"] == "NIFTY" and KITE == "KITE"
    assert kite.calls[-1] == ["NSEIX:GIFT NIFTY", NIFTY]


# ── T-2912 (5 Nov 2026): Kite's GIFT previous close is never a basis ────────────────────────────────────────────────
NIFTY_LAST = {"date": "2026-11-04", "close": 23900.0}


def _night_quote(store, ltp=24341.0, symbol="GIFT NIFTY"):
    store.add_quote({"at": at(5, 1, 10).isoformat(), "target_session": "2026-11-05", "tradingsymbol": symbol,
                     "instrument_token": 291849, "expiry": "", "ltp": ltp})


def test_t2912_without_a_gift_price_at_the_close_there_is_no_estimate_whatever_kite_says(tmp_path):
    """5 Nov: Kite's GIFT previous close read 23,950 at night, 23,240 after its reset, 24,374 at noon. The old code took a
    plausible one (23,950 vs NIFTY 23,900) as an APPROXIMATE basis; now nothing but a recorded GIFT price at the close."""
    store = g.GiftStore(tmp_path / "gift.sqlite3")
    _night_quote(store)
    est = g.current_estimate(store, CFG, at(5, 1, 14), nifty_last=NIFTY_LAST)
    assert est["status"] == "NO_BASIS" and "line" not in est
    assert not hasattr(g, "approximate_basis") and not hasattr(g, "APPROXIMATE_BASIS")
    assert "approximate_basis" not in CFG["estimate"]
    live = {"live": {"ltp": 24341.0, "tradingsymbol": "GIFT NIFTY", "reference": None, "reference_price": None},
            "live_error": None}
    view = g.status_view(store, CFG, at(5, 1, 14), None, live, NIFTY_LAST)
    assert view["status"] == "NO_BASIS" and view["live"]["ltp"] == 24341.0


def test_a_recorded_basis_is_preferred_over_the_near_close_quote(tmp_path):
    store = g.GiftStore(tmp_path / "gift.sqlite3")
    _night_quote(store)
    store.add_quote({"at": at(4, 15, 25).isoformat(), "target_session": "2026-11-05", "tradingsymbol": "GIFT NIFTY",
                     "instrument_token": 291849, "expiry": "", "ltp": 23970.0})
    store.set_basis({"session": "2026-11-04", "tradingsymbol": "GIFT NIFTY", "gift_at": at(4, 15, 25).isoformat(),
                     "gift_ltp": 23990.0, "nifty_close": 23900.0, "basis": 90.0, "recorded_at": at(4, 15, 40).isoformat()})
    est = g.current_estimate(store, CFG, at(5, 1, 14), nifty_last=NIFTY_LAST)
    assert (est["basis"], est["basis_source"], est["label"]) == (90.0, g.RECORDED_BASIS, "RESEARCH")
    assert "range_pct" not in est


def test_a_near_close_estimate_is_never_scored(tmp_path):
    store = g.GiftStore(tmp_path / "gift.sqlite3")
    _night_quote(store)
    store.add_quote({"at": at(4, 15, 25).isoformat(), "target_session": "2026-11-05", "tradingsymbol": "GIFT NIFTY",
                     "instrument_token": 291849, "expiry": "", "ltp": 23970.0})
    assert g.current_estimate(store, CFG, at(5, 1, 14), nifty_last=NIFTY_LAST)["basis_source"] == g.NEAR_CLOSE_BASIS
    assert g.take_score(store, date(2026, 11, 5), at(5, 16, 0), 24300.0) is None and store.scores() == []


def test_line_shows_the_range_and_error_once_scored():
    est = {"implied_gap_pct": 0.6, "range_pct": [0.3, 0.9],
           "summary": {"sessions": 12, "mean_abs_error_pct": 0.3, "label": "RESEARCH"}}
    assert g.line_text(est) == "GIFT NIFTY implies open ~+0.6% (range +0.3..+0.9%, error ±0.3% from 12 sessions) · RESEARCH"


def test_a_gift_price_far_from_niftys_close_gives_no_basis():
    assert g.plausible_close(23950.0, 23960.6, CFG) is True
    assert g.plausible_close(23240.0, 23960.6, CFG) is False            # -3%: not GIFT's price at the close


def test_owner_5nov_1551_a_recorded_quote_near_the_close_is_the_basis_before_kites_previous_close(tmp_path):
    """Live 5 Nov 15:51: no basis row for the 5 Nov close, Kite's GIFT previous close 24,374 (stale) gave +0.86%, while
    the recorded 15:25 quote 24,584.50 vs NIFTY's close 24,536.60 gives a basis of +47.90 (about +0.06% at 24,599.50)."""
    store = g.GiftStore(tmp_path / "gift.sqlite3")
    store.add_quote({"at": at(5, 15, 25).isoformat(), "target_session": "2026-11-06", "tradingsymbol": "GIFT NIFTY",
                     "instrument_token": 291849, "expiry": "", "ltp": 24584.5})
    store.add_quote({"at": at(5, 15, 49).isoformat(), "target_session": "2026-11-06", "tradingsymbol": "GIFT NIFTY",
                     "instrument_token": 291849, "expiry": "", "ltp": 24599.5})
    est = g.current_estimate(store, CFG, at(5, 15, 51), nifty_last={"date": "2026-11-05", "close": 24536.6})
    assert est["status"] == "OK" and est["basis_source"] == g.NEAR_CLOSE_BASIS
    assert est["basis"] == 47.9 and abs(est["implied_gap_pct"] - 0.06) < 0.01


# ── T-2786 (owner 5 Nov 2026): GIFT NIFTY's own hours, NSE IX circular NSEIFSC/TRADE/2295 (config hours) ─────────────
def test_t2786_gift_hours_from_the_cited_config():
    hours = CFG["hours"]["sessions"]
    assert [(h["open"], h["close"]) for h in hours] == [("06:30", "15:40"), ("16:00", "02:45")]
    h = g.gift_hours(at(5, 3, 10), CFG)                     # Thu 03:10: after session 2 (to 02:45), before 06:30
    assert (h["state"], h["text"], h["last_close"][11:16], h["next_open"][11:16]) == (
        "CLOSED", "GIFT closed until 06:30", "02:45", "06:30")
    assert g.gift_hours(at(5, 10, 0), CFG)["state"] == "OPEN"
    gap = g.gift_hours(at(5, 15, 45), CFG)                  # between the sessions (pre-close)
    assert (gap["state"], gap["text"], gap["settles"][11:16]) == ("CLOSED", "GIFT closed until 16:00", "15:55")
    assert g.gift_hours(at(6, 1, 0), CFG)["state"] == "OPEN"         # Fri 01:00: Thursday's session 2
    assert g.gift_hours(at(7, 10, 0), CFG)["text"] == "GIFT closed until Mon 06:30"   # Saturday
    assert g.gift_hours(at(8, 20, 0), CFG)["text"] == "GIFT closed until 06:30"       # Sunday evening


def test_t2786_between_sessions_the_live_value_says_closed_and_no_kite_call_is_made(tmp_path):
    store, kite = g.GiftStore(tmp_path / "gift.sqlite3"), FakeKite([index_row()])
    _quote(kite, 24344.0, 23950.0, token=291849, stamp="2026-11-05 02:44:58", name="NSEIX:GIFT NIFTY")
    clock = {"now": at(5, 3, 10)}
    live = g.GiftLive(kite, store, NIFTY, clock=lambda: clock["now"])
    cfg = {**CFG, "live": {**CFG["live"], "refresh_seconds": 0}}

    async def reads(n):
        out = None
        for _ in range(n):
            await live.read(cfg)
            if live._task is not None:
                await live._task                            # the background refresh, finished before the next read
            out = await live.read(cfg)
        return out
    v = asyncio.run(reads(3))["live"]
    assert (v["state"], v["closed_text"], v["ltp"]) == ("CLOSED", "GIFT closed until 06:30", 24344.0)
    assert len(kite.calls) == 1                             # the last price is held: GIFT cannot change until 06:30
    clock["now"] = at(5, 6, 31)                             # session 1 open: reads again
    _quote(kite, 24400.0, 23950.0, token=291849, stamp="2026-11-05 06:30:58", name="NSEIX:GIFT NIFTY")
    v = asyncio.run(reads(2))["live"]
    assert (v["state"], v["closed_text"], v["ltp"]) == ("LIVE", None, 24400.0) and len(kite.calls) >= 2
    view = g.status_view(store, CFG, at(5, 3, 10), None)
    assert view["hours"]["text"] == "GIFT closed until 06:30"
