"""T-3427: the holding review on fixed day bars (no clock, no network, no Kite)."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import holding_review as hr
from ideas.clock import IST
from shared.contracts.bar import Bar
from ideas.paper_ledger import PaperLedger, ledger_path
from shared.contracts.kite_session import KiteAccount

START = datetime(2016, 1, 4, tzinfo=IST)


def bars_of(closes, spread=1.0, volume=1000.0):
    return [Bar(START + timedelta(days=i), c, c + spread, c - spread, c, volume) for i, c in enumerate(closes)]


def saw(n, low=100.0, high=120.0, period=20):
    """A range: down from ``high`` to ``low`` and back, ``period`` bars a leg."""
    out = []
    for i in range(n):
        leg = (i // period) % 2
        x = (i % period) / period
        out.append(high - (high - low) * x if leg == 0 else low + (high - low) * x)
    return out


def test_trend_states_follow_the_averages():
    up = [100 + i for i in range(260)]
    assert hr.trend(up, up[-1])["state"] == "UP"
    down = [400 - i for i in range(260)]
    assert hr.trend(down, down[-1])["state"] == "DOWN"
    assert hr.trend(up[:120], up[119])["state"] == "UNKNOWN"   # no 200-day average yet: not judged
    assert hr.trend_states(down)[-1] == "DOWN" and hr.trend_states(down)[10] == "UNKNOWN"


def test_swings_and_zones_find_the_range_floor_and_ceiling():
    bars = bars_of(saw(300))
    zs = hr.zones(bars, atr_now=2.0, cfg=hr.Settings())
    floor = [z for z in zs if z["low"] < 102]
    ceiling = [z for z in zs if z["high"] > 118]
    assert floor and floor[0]["touches"] >= 5 and floor[0]["kinds"] == ["low"]
    assert ceiling and ceiling[-1]["touches"] >= 5 and ceiling[-1]["kinds"] == ["high"]
    assert all(z["volume_ratio"] == 1.0 for z in floor + ceiling)   # flat volume: every swing day at 1x average


def test_review_stop_under_support_and_break_even_first_target():
    closes = saw(300)
    bars = bars_of(closes)
    holding = {"symbol": "abc", "quantity": 10, "avgPrice": 125.0, "ltp": 110.0, "sector": "Capital Goods"}
    r = hr.review(holding, bars, source="fixed")
    assert r["state"] == "OK" and r["symbol"] == "ABC" and r["label"] == hr.LABEL
    support = r["support"][0]
    assert r["stop"]["price"] == round(support["low"] - 0.5 * r["atr"], 2) and r["stop"]["status"] == "UNCALIBRATED"
    assert r["targets"][0] == {"price": 125.0, "kind": "BREAK_EVEN", "text": "break-even (your average cost) 125.00"}
    assert all(t["kind"] == "RESISTANCE" and t["price"] > 125.0 for t in r["targets"][1:])
    assert r["fundamentals"]["available"] is False and "not available" in r["fundamentals"]["text"]
    assert len(r["reasons"]) == 3 and r["action_text"] == hr.action_text(r["action"], r["stop"]["price"], r["price"],
                                                                         r["quantity"])


def test_review_without_support_uses_an_atr_stop_labelled():
    closes = [300 - i for i in range(300)]   # a steady fall: the price is under every swing
    r = hr.review({"symbol": "X", "avgPrice": 290.0, "ltp": 1.0}, bars_of(closes, spread=0.5))
    assert r["stop"]["basis"].startswith("ATR-based")


def test_recovery_horizon_and_odds_from_fixed_history():
    # every 10 sessions the price jumps 10% and then stays: a +10% rise always takes at most 10 sessions
    closes = []
    price = 100.0
    for i in range(1200):
        if i % 10 == 0:
            price *= 1.10
        closes.append(price)
    bars = [Bar(START + timedelta(days=i), c, c, c, c, 1000.0) for i, c in enumerate(closes)]
    rec = hr.recovery(bars, 0.10, hr.Settings())
    assert rec["state"] == "OK" and rec["p75"] <= 10 and 1 <= rec["median"] <= 10
    # every start reached it within a year; within the 75th percentile only the starts that took that long or less
    assert rec["odds_year"] == 1.0 and rec["starts"] == rec["all_starts"] == rec["reached_any"]
    assert rec["odds"] == round(rec["reached"] / rec["starts"], 3) and 0.7 <= rec["odds"] < 1.0
    never = hr.recovery(bars, 5.0, hr.Settings(max_horizon_sessions=50))
    assert never["state"] == "NOT_SEEN" and never["odds"] == 0.0
    short = hr.recovery(bars[:200], 0.10, hr.Settings())
    assert short["state"] == "NOT_ENOUGH_HISTORY"


def test_recovery_odds_read_only_starts_in_todays_trend_state():
    closes = [100 + i for i in range(700)] + [800 - i for i in range(700)]   # a rise, then a fall
    bars = bars_of(closes, spread=0.1)
    cfg = hr.Settings(max_horizon_sessions=300, min_starts=50)
    down = hr.recovery(bars, 0.05, cfg, "DOWN")
    assert down["pool"] == "SAME_TREND" and down["starts"] < down["all_starts"]
    assert down["odds"] == 0.0   # from a falling start a +5% rise never came
    assert hr.recovery(bars, 0.05, cfg, "UNKNOWN")["pool"] == "ALL"


def test_action_word_rule():
    cfg = hr.Settings()
    assert hr.action("UP", 0.1, cfg) == hr.HOLD
    assert hr.action("MIXED", 0.6, cfg) == hr.HOLD
    assert hr.action("DOWN", 0.2, cfg) == hr.EXIT
    assert hr.action("DOWN", None, cfg) == hr.EXIT
    assert hr.action("DOWN", 0.3, cfg) == hr.REDUCE
    assert hr.action("MIXED", 0.1, cfg) == hr.REDUCE


def test_no_history_says_so_and_takes_no_action():
    r = hr.review({"symbol": "NEW", "avgPrice": 10, "ltp": 9}, [])
    assert r["state"] == "NO_HISTORY" and r["action"] is None and "no day bars" in r["reasons"][0]


def test_after_exit_keeps_only_edge_graded_stock_buys_up_to_three():
    def pick(sym, family="BREAKOUT", kind="EQUITY", side="BUY"):
        return {"symbol": sym, "reasons": ["r1"], "types": [
            {"family": family, "side": side, "kind": kind, "level": 100.0, "words": "stock buy", "evidence": {
                "backtest_text": "Backtest: 400 modelled trades", "paper_text": "Paper: 3 ideas"}}]}
    grades = {"BREAKOUT": {"grade": "SMALL EDGE", "basis": "own"}, "PULLBACK": {"grade": "NO EDGE"}}
    levels = {"entry_low": 100.0, "entry_high": 101.0, "stop": 95.0, "target": 103.0, "horizon_sessions": 10}
    picks = [pick("A", "PULLBACK"), pick("B"), pick("C", kind="OPTION"), pick("D"), pick("E"), pick("F")]
    out = hr.after_exit(picks, lambda f, s: grades.get(f), lambda p, t: levels)
    assert [i["symbol"] for i in out["ideas"]] == ["B", "D", "E"]
    assert out["ideas"][0]["grade"] == "SMALL EDGE" and out["ideas"][0]["record"][0].startswith("Backtest")
    assert out["label"] == hr.LABEL and out["skipped_without_edge"] == 1


def test_build_keeps_each_account_apart_and_names_an_unread_one():
    accounts = (KiteAccount("primary", "Account A", "tracked"), KiteAccount("second", "Account B", "book"))
    rows = {"second": ([{"symbol": "ABC", "avgPrice": 125, "ltp": 110, "quantity": 1}], None),
            "primary": (None, "holdings not read (HTTP 503: not logged in)")}
    body = hr.build("2026-11-12", datetime(2026, 11, 12, 16, 30, tzinfo=IST), accounts, rows.__getitem__,
                    lambda s: (bars_of(saw(300)), "fixed"), {"ideas": []})
    a, b = body["accounts"]
    assert a["state"] == "NOT_READ" and "not logged in" in a["reason"] and a["holdings"] == []
    assert b["state"] == "OK" and b["holdings"][0]["symbol"] == "ABC" and body["settings"]["status"] == "UNCALIBRATED"


def test_store_and_route(tmp_path):
    db = tmp_path / "orchestrator.sqlite3"
    ledger = PaperLedger(ledger_path(db))
    app = FastAPI()
    app.include_router(hr.build_router(db))
    client = TestClient(app)
    waiting = client.get(hr.ROUTE).json()
    assert waiting["state"] == "WAITING" and not ledger.exists()   # a GET never creates the file
    body = {"session": "2026-11-12", "computed_at": "2026-11-12T16:30:00+05:30", "label": hr.LABEL,
            "accounts": [{"account": "primary", "holdings": []}, {"account": "second", "holdings": [{"symbol": "X"}]}]}
    hr.write(ledger, body)
    hr.write(ledger, {**body, "session": "2026-11-11"})
    got = client.get(hr.ROUTE, params={"account": "second"}).json()
    assert got["state"] == "OK" and got["session"] == "2026-11-12" and [a["account"] for a in got["accounts"]] == ["second"]
    assert client.get(hr.ROUTE, params={"account": "Bad!"}).status_code == 422
