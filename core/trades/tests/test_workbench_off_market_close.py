"""Owner 16 Nov 2026: after the close the strategy workbench (GET /api/trades/personal/strategy-workbench) answered
math.mark and math.recovery "no underlying price" because the tracker's underlying quote is empty once the collector
rests ("collector resting" / stale), and nothing else priced the underlying. Off-market (shared.session: the cash
market not in its continuous session) the marks now use the underlying's last close from market-data's recorded
bars (trades.day_range.LastCloses), labelled "as of close <day> <time>". Fails on the old code: Workbench took no
last-close reader and mark.quality was MISSING. SIMULATED rows, fixed clock, the committed session schedule; no Kite."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

import httpx

import shared.session
from shared.session import IST
from trades import day_range, strategies, strategy_workbench as wb
from trades.storage import TradeRepository

EXPIRY = date(2026, 11, 24)
EVENING = datetime(2026, 11, 16, 19, 30, tzinfo=IST)   # Monday after the close


def _pos(underlying_quote: dict) -> dict:
    return {"id": "a", "position_key": "NFO|a|NRML", "status": "OPEN", "kind": "OPTION", "underlying": "NIFTY",
            "tradingsymbol": "NIFTY26N2425000CE", "exchange": "NFO", "side": "BUY", "quantity": 75, "lot_size": 75,
            "expiry": EXPIRY.isoformat(), "product": "NRML", "strike": 25000, "option_type": "CE",
            "opened_at": "2026-11-13T04:00:00+00:00", "first_seen": "2026-11-13T04:00:00+00:00", "closed_at": None,
            "realised": 0.0, "unrealised": 0.0, "avg_price": 150.0, "ltp": 120.0,
            "price_at": "2026-11-16T09:59:50+00:00", "price_source": "KITE_TICK",
            "underlying_quote": underlying_quote, "account_id": "primary"}


def _book(tmp_path, pos: dict, now: datetime):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    with repo.connect() as conn:
        conn.execute("INSERT INTO personal_positions (id, position_key, status, opened_at, first_seen, closed_at, "
                     "updated_at, payload, account_id) VALUES (?,?,?,?,?,?,?,?,?)",
                     (pos["id"], pos["position_key"], "OPEN", pos["opened_at"], pos["first_seen"], None,
                      pos["opened_at"], json.dumps(pos), "primary"))

    class Clock:
        @staticmethod
        def now():
            return now

    return strategies.StrategyBook(repo, clock=Clock())


def _recorded(seen: list):
    def answer(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"bars": {
            "day": [["2026-11-16T00:00:00+05:30", 24800, 25010, 24790, 24950.5, 0]],
            "minute": [["2026-11-16T15:29:00+05:30", 24940, 24952, 24938, 24948.0, 0]]}})
    return answer


FAILING = httpx.MockTransport(lambda request: httpx.Response(503, json={"detail": "down"}))


def test_after_the_close_marks_and_recovery_use_the_last_close_labelled(tmp_path):
    book = _book(tmp_path, _pos({"ltp": None, "reason": "collector resting"}), EVENING)
    seen: list = []
    closes = day_range.LastCloses(transport=httpx.MockTransport(_recorded(seen)))
    math = wb.Workbench(book, wb.KiteReads(transport=FAILING), last_close=closes).read()["single_legs"][0]["math"]
    assert math["mark"]["state"] == "ok" and math["mark"]["quality"] != "MISSING"   # old code: MISSING
    under = math["mark"]["underlying"]
    assert under["price"] == 24950.5 and under["quality"] == "OFF_MARKET"            # the day bar's close
    assert under["label"] == "as of close Mon 16 Nov 15:35"   # the index's official close (session_schedule.yaml)
    assert math["underlying_basis"]["source"] == "LAST_CLOSE"
    assert math["recovery"].get("state") != "unavailable"
    assert seen[0]["symbol"] == "NIFTY" and seen[0]["from"].startswith("2026-11-16")
    wb.Workbench(book, wb.KiteReads(transport=FAILING), last_close=closes).read()
    assert len(seen) == 1                                                             # one read per closed session


def test_in_session_the_trackers_quote_stays_and_no_close_is_read(tmp_path):
    now = datetime(2026, 11, 16, 5, 30, tzinfo=timezone.utc)                          # 11:00 IST
    at = "2026-11-16T05:29:55+00:00"
    book = _book(tmp_path, {**_pos({"ltp": 24900.0, "price_at": at}), "price_at": at}, now)
    seen: list = []
    closes = day_range.LastCloses(transport=httpx.MockTransport(_recorded(seen)))
    math = wb.Workbench(book, wb.KiteReads(transport=FAILING), last_close=closes).read()["single_legs"][0]["math"]
    assert math["mark"]["underlying"]["price"] == 24900.0 and seen == []
    assert math["underlying_basis"]["source"] == "TRACKER_QUOTE"


def test_the_last_session_follows_the_session_calendar():
    sched = shared.session.load()
    saturday = datetime(2026, 11, 14, 11, 0, tzinfo=IST)
    assert day_range.last_session(saturday, sched) == (date(2026, 11, 13), None)     # Friday's close
    before_close = datetime(2026, 11, 16, 8, 0, tzinfo=IST)
    assert day_range.last_session(before_close, sched) == (date(2026, 11, 13), None)


def test_no_recorded_close_keeps_the_mark_unknown_with_the_reason(tmp_path):
    book = _book(tmp_path, _pos({"ltp": None, "reason": "collector resting"}), EVENING)
    empty = httpx.MockTransport(lambda request: httpx.Response(200, json={"bars": {"day": [], "minute": []}}))
    math = wb.Workbench(book, wb.KiteReads(transport=FAILING),
                        last_close=day_range.LastCloses(transport=empty)).read()["single_legs"][0]["math"]
    assert math["mark"]["quality"] == "MISSING"
    assert "no recorded close of NIFTY" in math["underlying_basis"]["reason"]
