"""T-4087 (next parts of the check before you trade): five-level depth against the lots, the volatility lines (implied
volatility on the expiry's forward, the at-the-money IV against recorded sessions, the market-implied move over the hold
against the stop and target), the owner's own advisory rules, the record of what each check showed and the slippage of a
later fill against the ask it showed. Fixed clock, fixed numbers, no network. Information only: no advice, no block, no
order. Old behaviour: none of these lines existed and nothing was recorded."""
from __future__ import annotations

import re
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import pretrade, pretrade_record
from ideas.ideas.store import IdeaStore
from ideas.pretrade_router import build_router, quote_block
from shared.contracts import option_facts
from shared.contracts.session_date import IST

NOW = datetime(2026, 11, 18, 10, 30, tzinfo=IST)
ROW = {"instrument_token": 101, "symbol": "INFY26NOV1500PE", "underlying": "INFY", "exchange": "NFO", "strike": 1500.0,
       "option_type": "PE", "expiry": "2026-11-24", "lot_size": 400, "tick_size": 0.05}
NIFTY = {"instrument_token": 7, "symbol": "NIFTY26NOV24000CE", "underlying": "NIFTY", "exchange": "NFO", "strike": 24000.0,
         "option_type": "CE", "expiry": "2026-11-24", "lot_size": 75, "tick_size": 0.05}
DEPTH = {"buy": [{"price": 101.0, "quantity": 400, "orders": 3}, {"price": 100.8, "quantity": 400, "orders": 2},
                 {"price": 100.6, "quantity": 800, "orders": 4}],
         "sell": [{"price": 101.2, "quantity": 400, "orders": 2}, {"price": 101.4, "quantity": 400, "orders": 2},
                  {"price": 101.6, "quantity": 800, "orders": 5}]}
ADVICE = re.compile(r"\b(buy it|sell it|go|enter|recommend\w*|should|approve\w*|take the trade)\b", re.I)


def test_depth_walks_the_asks_to_buy_and_the_bids_to_sell_back_with_hand_worked_prices():
    line = pretrade.depth_line(ROW, DEPTH, 2, as_of="t")                      # 2 lots = 800 units
    assert line["state"] == "READ" and line["as_of"] == "t"
    v = line["values"]
    assert v["buy_avg"] == 101.3 and v["buy_cost_vs_touch_rs"] == 80.0          # (400 x 101.2 + 400 x 101.4) / 800; 0.10 x 800
    assert v["sell_avg"] == 100.9 and v["sell_cost_vs_touch_rs"] == 80.0
    assert "buying 800 units takes 2 of 3 levels" in line["text"] and v["depth_exhausted"] is False


def test_depth_says_when_the_five_levels_hold_less_than_the_order_and_how_many_lots_they_do_hold():
    line = pretrade.depth_line(ROW, DEPTH, 10, as_of="t")                       # 4,000 units against 1,600 asked
    assert line["values"]["depth_exhausted"] is True and line["values"]["ask_lots_in_five_levels"] == 4
    assert "The five ask levels hold 4 lots" in line["text"] and "advisory" in line["text"]
    assert not ADVICE.search(line["text"])


def test_depth_not_read_says_why():
    assert pretrade.depth_line(ROW, None, 2)["text"].startswith("not read: this quote carries no five-level depth")
    assert pretrade.depth_line({**ROW, "lot_size": 0}, DEPTH, 2)["state"] == "NOT_READ"
    assert pretrade.depth_line(ROW, {"buy": [], "sell": []}, 2, "the stream holds the top of the book only")["text"] \
        == "not read: the stream holds the top of the book only"


# ── volatility ────────────────────────────────────────────────────────────────────────────────────────────────────
SPOT, VOL, RATE = 24000.0, 0.13, 0.065


def _vol(history=None, atm=13.0, iv_spot=None):
    return {"spot": SPOT, "iv_spot": iv_spot, "atm_iv_pct": atm, "history": history if history is not None else
            [10.0 + i * 0.2 for i in range(25)], "min_days": 20, "rate": RATE, "as_of": "2026-11-18T10:29:30+05:30"}


def _quote():
    years = option_facts.years_between(NOW, datetime(2026, 11, 24).date(), index=True)
    mid = option_facts.bs_price(SPOT, 24000.0, years, VOL, RATE, "CE")
    return {"bid": round(mid - 0.3, 2), "ask": round(mid + 0.3, 2), "as_of": "2026-11-18T10:29:58+05:30"}, mid


def test_implied_volatility_is_solved_from_the_middle_of_the_quote_on_the_forward():
    quote, mid = _quote()
    iv, rank, move = pretrade.volatility_lines(NIFTY, quote, _vol(), None, stop=mid - 40, target=mid + 80, hold_days=1, now=NOW)
    assert iv["state"] == "READ" and abs(iv["values"]["iv_pct"] - 13.0) < 0.1 and "market-implied, not a forecast" in iv["text"]
    assert iv["values"]["forward_basis"] == "SPOT_AT_RATE" and "approximate" in iv["text"]     # no parity value held: said so
    parity = pretrade.volatility_lines(NIFTY, quote, _vol(iv_spot=SPOT * 0.9995), None, None, None, 1, NOW)[0]
    assert parity["values"]["forward_basis"] == "PARITY" and parity["values"]["iv_pct"] != iv["values"]["iv_pct"]
    assert rank["state"] == "READ" and rank["values"]["sessions"] == 25 and rank["values"]["percentile"] == 64.0   # 16 of 25 (10.0, 10.2 ... 13.0) at or below 13.0
    sigma = SPOT * iv["values"]["iv_pct"] / 100 * (1 / 365) ** 0.5
    assert abs(move["values"]["one_sd_points"] - sigma) < 1.0 and 0.4 < move["values"]["delta"] < 0.6
    assert abs(move["values"]["stop_over_move"] - 40 / move["values"]["one_sd_premium"]) < 0.05
    assert abs(move["values"]["target_over_move"] - 80 / move["values"]["one_sd_premium"]) < 0.05
    assert "over 1 day" in move["text"] and "your stop is" in move["text"] and not ADVICE.search(move["text"])


def test_a_longer_hold_widens_the_move_by_the_square_root_of_time():
    quote, _ = _quote()
    one = pretrade.volatility_lines(NIFTY, quote, _vol(), None, None, None, 1, NOW)[2]["values"]["one_sd_points"]
    four = pretrade.volatility_lines(NIFTY, quote, _vol(), None, None, None, 4, NOW)[2]["values"]["one_sd_points"]
    assert abs(four / one - 2.0) < 0.01


def test_too_few_recorded_sessions_give_no_percentile_and_no_chain_says_why():
    quote, _ = _quote()
    rank = pretrade.volatility_lines(NIFTY, quote, _vol(history=[12.0] * 5), None, None, None, 1, NOW)[1]
    assert rank["state"] == "NOT_READ" and "only 5 recorded sessions" in rank["text"] and "needs 20" in rank["text"]
    lines = pretrade.volatility_lines(ROW, quote, None, "market-data builds option chains for index underlyings only",
                                      None, None, 1, NOW)
    assert [l["state"] for l in lines] == ["NOT_READ"] * 3 and "index underlyings only" in lines[0]["text"]
    assert pretrade.volatility_lines(NIFTY, {"bid": None, "ask": None}, _vol(), None, None, None, 1, NOW)[0]["state"] == "NOT_READ"
    outside = pretrade.volatility_lines(NIFTY, {"bid": 0.05, "ask": 0.10, "as_of": "x"}, _vol(), None, None, None, 1, NOW)
    assert outside[0]["state"] == "NOT_READ" and outside[2]["state"] == "NOT_READ"      # a price no volatility explains


# ── your own rules ────────────────────────────────────────────────────────────────────────────────────────────────
def test_your_rules_show_their_warnings_or_that_none_fires_and_never_a_clean_day_when_unread():
    warned = pretrade.rules_line({"enabled": True, "warnings": ["Cool-down: a losing close 12 min ago"], "checks": []})
    assert warned["state"] == "READ" and "Cool-down" in warned["text"] and "never a block" in warned["text"]
    clear = pretrade.rules_line({"enabled": True, "warnings": [], "checks": [{"status": "OK"}]})
    assert "none of your own rules" in clear["text"]
    unknown = pretrade.rules_line({"enabled": True, "warnings": [], "checks": [{"status": "UNKNOWN", "text": "unknown: no trades read"}]})
    assert "not read: unknown: no trades read" in unknown["text"]
    assert pretrade.rules_line(None, "trades could not be read")["text"] == "not read: trades could not be read"
    assert pretrade.rules_line({"enabled": False, "note": "off"})["state"] == "NOT_READ"


# ── the record and the slippage ───────────────────────────────────────────────────────────────────────────────────
def _check():
    return pretrade.build_check(code="INFY26NOV1500PE", row=ROW, quote={"bid": 101.0, "ask": 101.2, "as_of": "2026-11-18T10:29:58+05:30"},
                                quote_reason=None, judged=None, lots=2, stop=90.0, room=None, room_as_of=None, ban=None,
                                ban_reason="x", events=None, now=NOW, max_age_s=60.0, depth=DEPTH)


def test_a_check_is_recorded_with_the_prices_it_showed_and_a_fill_is_set_against_them(tmp_path):
    check = _check()
    row = pretrade.record_row(check, NOW)
    assert row["contract"] == "INFY26NOV1500PE" and (row["bid"], row["ask"], row["quantity"]) == (101.0, 101.2, 800)
    assert pretrade.record_row({"found": False}, NOW) is None
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    pretrade_record.save(store, row)
    pretrade_record.save(store, {**row, "checked_at": "2026-11-18T10:31:00+05:30", "ask": 101.4})
    with store.connect() as conn:
        kept = pretrade_record.checks_of(conn, "INFY26NOV1500PE")
        assert [k["ask"] for k in kept] == [101.2, 101.4] and pretrade_record.checks_of(conn, "NOPE") == []
    buy = pretrade.slippage(kept[0], "BUY", 101.5)
    assert buy["per_unit"] == 0.3 and buy["rupees"] == 240.0                    # 0.30 x 800 worse than the ask shown
    assert pretrade.slippage(kept[0], "SELL", 100.8, 400)["per_unit"] == 0.2 and pretrade.slippage(kept[0], "SELL", 100.8, 400)["rupees"] == 80.0
    assert pretrade.slippage(kept[0], "BUY", 101.0)["per_unit"] == -0.2        # better than shown
    assert pretrade.slippage({"ask": None}, "BUY", 101.0)["state"] == "NOT_READ"


def test_the_route_serves_every_new_line_takes_target_and_hold_days_and_records_only_a_found_check(tmp_path):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()

    async def catalogue():
        return [ROW]

    async def quote_fn(row):
        return {"leg": {"bidprice": 101.0, "askPrice": 101.2, "timestamp": "2026-11-18T10:29:58+05:30"}, "depth": DEPTH}, None

    async def room_fn():
        return {"state": "OK", "left": 20000.0}

    async def rules_fn(row, now):
        return {"enabled": True, "warnings": ["Cool-down: a losing close 12 min ago"], "checks": []}, None

    class Ban:
        def load_for(self, day):
            return {"names": [], "fetched_at": "x"}
    app = FastAPI()
    app.include_router(build_router(catalogue, Ban(), quote_fn=quote_fn, judge_fn=lambda r, a: {"verdict": "OK", "reasons": []},
                                    room_fn=room_fn, events_fn=lambda r, n: {"state": "NO_EVENT_FOUND", "events": []},
                                    max_age_fn=lambda: 60.0, now_fn=lambda: NOW, vol_fn=lambda r, n: (None, "no chain"),
                                    rules_fn=rules_fn, record_store=store))
    client = TestClient(app)
    body = client.get("/api/ideas/pretrade", params={"contract": "INFY26NOV1500PE", "lots": 2, "stop": 90, "target": 120,
                                                     "hold_days": 3}).json()
    got = {line["key"]: line for line in body["lines"]}
    assert got["depth"]["state"] == "READ" and got["depth"]["values"]["buy_avg"] == 101.3
    assert got["rules"]["state"] == "READ" and "Cool-down" in got["rules"]["text"]
    assert got["iv"]["text"] == "not read: no chain" and body["target"] == 120 and body["hold_days"] == 3
    assert client.get("/api/ideas/pretrade", params={"contract": "INFY26NOV1500PE", "hold_days": 0}).status_code == 422
    saved = client.post("/api/ideas/pretrade/record", json={"check": body})
    assert saved.status_code == 200 and saved.json()["contract"] == "INFY26NOV1500PE"
    assert client.post("/api/ideas/pretrade/record", json={"check": {"found": False}}).status_code == 400
    with store.connect() as conn:
        assert len(pretrade_record.checks_of(conn, "INFY26NOV1500PE")) == 1
    assert quote_block({"leg": {"bidprice": 1, "askPrice": 2}, "depth": DEPTH})["depth"] == DEPTH


def test_no_advice_words_in_any_new_line():
    quote, mid = _quote()
    lines = [pretrade.depth_line(ROW, DEPTH, 10), *pretrade.volatility_lines(NIFTY, quote, _vol(), None, mid - 40, mid + 80, 2, NOW),
             pretrade.rules_line({"enabled": True, "warnings": ["Cool-down: a losing close 12 min ago"], "checks": []})]
    assert not [x for x in lines if ADVICE.search(x["text"])]
