"""T-3757: the check before you trade (ideas/pretrade.py, GET /api/ideas/pretrade). Fixed SIMULATED instrument row,
quote, Room, ban list and events, a fixed clock; no Kite, no network. Fails on the old code: neither the module nor the
route existed.
"""
from __future__ import annotations

import re
from datetime import date, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import pretrade
from ideas.clock import IST
from ideas.pretrade_router import build_router, normalise_code

NOW = datetime(2026, 11, 18, 10, 30, tzinfo=IST)
ROW = {"instrument_token": 101, "symbol": "INFY26NOV1500PE", "underlying": "INFY", "exchange": "NFO", "strike": 1500.0,
       "option_type": "PE", "expiry": "2026-11-24", "lot_size": 400, "tick_size": 0.05}
QUOTE = {"bid": 101.00, "ask": 101.20, "as_of": "2026-11-18T10:29:58+05:30"}
JUDGED = {"verdict": "OK", "reasons": [], "as_of": QUOTE["as_of"], "volume_lots": 1520.0, "oi_lots": 8400.0,
          "minutes_since_last_trade": 0.2}
ROOM = {"state": "OK", "left": 20000.0, "limit": 25000.0, "reason": None}
BAN = {"names": ["IEX", "SAIL"], "fetched_at": "2026-11-18T07:45:00+05:30"}
EVENTS = {"state": "EVENT_IN_WINDOW", "events": [{"label": "INFY results", "date": "2026-11-18"},
                                                 {"label": "RBI policy", "date": "2026-11-20"}], "unavailable": []}
ADVICE = re.compile(r"\b(buy|sell|go|enter|exit now|recommend\w*|should|approve\w*|take the trade)\b", re.I)


def check(**over):
    args = dict(code="INFY26NOV1500PE", row=ROW, quote=QUOTE, quote_reason=None, judged=JUDGED, lots=2, stop=81.10,
                room=ROOM, room_as_of=NOW.isoformat(), ban=BAN, ban_reason=None, events=EVENTS, now=NOW, max_age_s=60.0)
    args.update(over)
    return pretrade.build_check(**args)


def lines(body):
    return {line["key"]: line for line in body["lines"]}


def test_every_line_is_present_with_its_as_of_and_source():
    body = check()
    got = lines(body)
    assert list(got) == ["spread", "round_trip", "risk_share", "liquidity", "depth", "iv", "iv_rank", "expected_move",
                         "smile", "expiry", "rules", "ban", "events"]
    new = ("depth", "iv", "iv_rank", "expected_move", "smile", "rules")   # T-4087: with no input held each says why, never a guess
    for key, line in got.items():
        assert line["state"] == ("NOT_READ" if key in new else "READ"), line
        assert line["source"] and (line["as_of"] or key in new), line
    assert body["label"] == "INFY 24 Nov 2026 1500 PE" and body["blocks"] is False and body["information_only"] is True


def test_spread_in_ticks_and_share_of_price():
    spread = lines(check())["spread"]
    assert spread["values"]["spread_ticks"] == 4                      # 101.00 / 101.20 at a 0.05 tick
    assert spread["values"]["spread_pct"] == 0.2
    assert spread["text"].startswith("4 ticks of ₹0.05 (₹0.20), 0.20% of the price")


def test_round_trip_cost_in_rupees_for_the_quantity():
    trip = lines(check())["round_trip"]
    assert trip["values"] == {"rupees": 160.0, "quantity": 800}       # 0.20 x 2 lots x 400
    assert "₹160.00 for 2 lots (800 units)" in trip["text"] and "not counted" in trip["text"]


def test_share_of_room_is_advisory_and_never_blocks():
    risk = lines(check())["risk_share"]
    # middle 101.10, stop 81.10: 20.00 x 800 = 16,000 of the 20,000 room left = 80 %; the spread is 1 % of the distance
    assert risk["values"]["risk_rupees"] == 16000.0 and risk["values"]["share_of_room_pct"] == 80.0
    assert risk["values"]["spread_share_of_stop_pct"] == 1.0
    assert "80% of the ₹20,000.00 room left today (advisory)" in risk["text"]
    over = check(stop=1.0, room={**ROOM, "left": 100.0})
    assert over["blocks"] is False and lines(over)["risk_share"]["state"] == "READ"


def test_unreadable_inputs_say_not_read_with_the_reason():
    body = check(quote=None, quote_reason="Kite returned no quote for this contract", judged=None, stop=None,
                 ban=None, ban_reason=None, events={"state": "UNAVAILABLE", "detail": "event data unavailable: RESULTS"},
                 room={"state": "NO_LIMIT", "left": None, "reason": None})
    got = lines(body)
    assert got["spread"]["text"] == "not read: Kite returned no quote for this contract"
    assert got["round_trip"]["state"] == "NOT_READ" and got["liquidity"]["state"] == "NOT_READ"
    assert got["risk_share"]["text"] == "not read: no stop price was given"
    assert got["ban"]["text"] == "not read: no F&O ban list is stored for 2026-11-18"
    assert got["events"]["text"] == "not read: event data unavailable: RESULTS"
    assert got["expiry"]["state"] == "READ"   # from the instrument list, always there for a found contract
    no_room = lines(check(room={"state": "NO_LIMIT", "left": None, "reason": None}))["risk_share"]
    assert "share of today's room not read: no daily-loss limit is set (System)" in no_room["text"]
    no_tick = lines(check(row={**ROW, "tick_size": None}))["spread"]
    assert "ticks not read: the instrument list gives no tick size" in no_tick["text"]
    assert no_tick["values"]["spread_ticks"] is None


def test_an_old_quote_is_labelled_not_live():
    old = lines(check(quote={**QUOTE, "as_of": "2026-11-17T15:29:59+05:30"}))["spread"]
    assert "(last quote, not live)" in old["text"]
    assert "(last quote" not in lines(check())["spread"]["text"]


def test_ban_and_events_lines():
    banned = lines(check(row={**ROW, "underlying": "IEX", "symbol": "IEX26NOV150CE"}))["ban"]
    assert banned["values"]["banned"] is True and "only trades that reduce open positions" in banned["text"]
    assert lines(check())["ban"]["text"] == "INFY is not on today's list"
    events = lines(check())["events"]
    assert events["values"]["today"] == ["INFY results"]
    assert "before expiry: RBI policy on 2026-11-20" in events["text"]


def test_expiry_words_never_invent_a_decay_number():
    expiry = lines(check())["expiry"]
    assert expiry["values"]["days"] == 6 and "Tue 24 Nov 2026, in 6 calendar days" in expiry["text"]
    assert "not measured here" in expiry["text"]
    today = lines(check(row={**ROW, "expiry": "2026-11-18"}))["expiry"]
    assert today["text"].startswith("expires today")


def test_no_advice_words_anywhere():
    for body in (check(), check(quote=None, judged=None), check(row=None, not_found="x"),
                 check(judged={**JUDGED, "verdict": "THIN", "reasons": ["spread 2% above maximum 1%"]})):
        text = " ".join([body["notice"], *(line["text"] for line in body["lines"])])
        assert not ADVICE.search(text), ADVICE.search(text)


class _Ban:
    def __init__(self, load=BAN, fail=False):
        self.load, self.fail = load, fail

    def load_for(self, day):
        if self.fail:
            raise OSError("db locked")
        assert day == date(2026, 11, 18)
        return self.load


async def no_rules(row, now):
    return None, "no trades read in this test"


def _client(rows=None, quote=None, ban=None, room_fail=False):
    async def catalogue():
        return [ROW] if rows is None else rows

    async def quote_fn(row):
        return quote if quote is not None else ({"leg": {"bidprice": 101.0, "askPrice": 101.2,
                                                        "timestamp": QUOTE["as_of"]}}, None)

    async def room_fn():
        if room_fail:
            raise TimeoutError
        return ROOM
    app = FastAPI()
    app.include_router(build_router(catalogue, ban or _Ban(), quote_fn=quote_fn, judge_fn=lambda row, answer: JUDGED,
                                    room_fn=room_fn, events_fn=lambda row, now: EVENTS, max_age_fn=lambda: 60.0,
                                    now_fn=lambda: NOW, vol_fn=lambda row, now: (None, "no chain in this test"),
                                    rules_fn=no_rules))
    return TestClient(app)


def test_route_answers_the_check_for_a_code_in_any_form():
    for form in ("INFY26NOV1500PE", "nfo:infy26nov1500pe", " INFY26NOV1500PE "):
        body = _client().get("/api/ideas/pretrade", params={"contract": form, "lots": 2, "stop": 81.10}).json()
        assert body["found"] is True and body["tradingsymbol"] == "INFY26NOV1500PE"
        assert lines(body)["risk_share"]["values"]["share_of_room_pct"] == 80.0
        assert lines(body)["spread"]["values"]["spread_ticks"] == 4


def test_route_unknown_contract_and_unread_parts_say_so():
    body = _client().get("/api/ideas/pretrade", params={"contract": "NIFTY26NOVFUT"}).json()
    assert body["found"] is False
    assert all(line["state"] == "NOT_READ" and "futures are not covered" in line["text"] for line in body["lines"])
    body = _client(ban=_Ban(fail=True), room_fail=True, quote=(None, "no quote was returned")).get(
        "/api/ideas/pretrade", params={"contract": "INFY26NOV1500PE", "stop": 90}).json()
    got = lines(body)
    assert got["ban"]["text"] == "not read: the stored ban list could not be read (OSError)"
    assert got["spread"]["text"] == "not read: no quote was returned"
    assert got["risk_share"]["state"] == "NOT_READ"


def test_route_refuses_bad_input_and_has_no_write_route():
    client = _client()
    assert client.get("/api/ideas/pretrade", params={"contract": "INFY26NOV1500PE", "lots": 0}).status_code == 422
    assert client.get("/api/ideas/pretrade", params={"contract": "INFY26NOV1500PE", "stop": -1}).status_code == 422
    assert client.post("/api/ideas/pretrade", params={"contract": "INFY26NOV1500PE"}).status_code == 405


def test_default_judge_is_the_app_liquidity_read_and_the_book_keeps_an_old_quote():
    from ideas.pretrade_router import _default_judge, quote_block
    answer = {"source": "KITE_LIVE", "timestamp": "2026-11-17T15:29:59+05:30", "option_type": "PE", "strike": 1500.0,
              "lot_size": 400, "leg": {"bidprice": 101.0, "askPrice": 101.2, "timestamp": "2026-11-17T15:29:59+05:30",
                                       "tradingsymbol": "INFY26NOV1500PE", "openInterest": 400_000,
                                       "totalTradedVolume": 80_000}}
    judged = _default_judge(ROW, answer)   # yesterday's quote: the liquidity read fails closed, never a stale verdict
    assert judged["verdict"] == "NO_QUOTE" and any("stale" in r for r in judged["reasons"])
    assert quote_block(answer) == {"bid": 101.0, "ask": 101.2, "as_of": "2026-11-17T15:29:59+05:30"}
    assert quote_block({"leg": None}) is None


def test_normalise_code():
    assert normalise_code("bfo:sensex26n1982400ce") == "SENSEX26N1982400CE"
