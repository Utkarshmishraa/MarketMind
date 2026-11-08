"""Desk watch (user 9 Oct 2026): stable NIFTY bias with hysteresis and the config. SIMULATED inputs only (no Kite, no
orders); expected values are worked out by hand in the comments."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import desk_watch as dw

IST = dw.IST
DAY = date(2026, 10, 9)
T0 = datetime(2026, 10, 9, 9, 20, tzinfo=IST)


def ctx(minute: int, bias: str, close: float, atr: float = 10.0, status: str = "PASS", second: int = 30) -> dict:
    at = T0 + timedelta(minutes=minute, seconds=second)
    return {"as_of": at.isoformat(), "summary": {"bias": bias, "close": close}, "levels": {"atr_5m": atr},
            "integrity": {"status": status}}


def readings(*rows) -> list[dw.Reading]:
    return dw.bucket_readings(rows, 5, DAY)


# ── hysteresis ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_one_reading_per_five_minute_bucket_the_newest_wins():
    rs = readings(ctx(0, "BULLISH", 100, second=10), ctx(0, "BEARISH", 99, second=50), ctx(5, "NEUTRAL", 99))
    assert len(rs) == 2 and rs[0].side == dw.PUTS and rs[0].close == 99


def test_noise_never_flips_alternating_or_short_runs():
    # bull, bear, bull, bear ... and runs of 2 (< confirm_bars 3): the shown side stays "no clear side"
    seq = ["BULLISH", "BEARISH", "BULLISH", "BULLISH", "NEUTRAL", "BEARISH", "BEARISH", "BULLISH"]
    rs = readings(*[ctx(i * 5, b, 100 + (i % 2) * 30) for i, b in enumerate(seq)])
    st = dw.stable_bias(rs, 3, 1.0)
    assert st["side"] == dw.NONE and st["changes"] == 0


def test_three_bars_without_the_atr_move_do_not_flip():
    # anchor 100 (first reading); 3 bullish bars closing 105, 106, 109: moved 9 < 1.0 x ATR 10 -> no flip, pending says so
    rs = readings(ctx(0, "NEUTRAL", 100), ctx(5, "BULLISH", 105), ctx(10, "BULLISH", 106), ctx(15, "BULLISH", 109))
    st = dw.stable_bias(rs, 3, 1.0)
    assert st["side"] == dw.NONE
    assert st["pending"] == {"side": dw.CALLS, "bars": 3, "needed": 3, "band_ok": False, "moved_points": 9.0,
                             "needed_points": 10.0, "atr_missing": False}


def test_confirmed_move_flips_and_since_is_the_confirming_bar_end():
    # the 3rd bullish bar closes 111 >= 100 + 10 -> calls side since the end of the 09:35 bucket = 09:40
    rs = readings(ctx(0, "NEUTRAL", 100), ctx(5, "BULLISH", 105), ctx(10, "BULLISH", 106), ctx(15, "BULLISH", 111))
    st = dw.stable_bias(rs, 3, 1.0)
    assert st["side"] == dw.CALLS and st["anchor"] == 111 and st["since"].astimezone(IST).strftime("%H:%M") == "09:40"
    # a single bearish bar afterwards changes nothing; reversing to puts needs 3 bars AND a close <= 111 - 10
    more = rs + readings(ctx(20, "BEARISH", 104), ctx(25, "BEARISH", 103), ctx(30, "BEARISH", 102))
    assert dw.stable_bias(more, 3, 1.0)["side"] == dw.CALLS          # 102 > 101: not far enough
    more += readings(ctx(35, "BEARISH", 100))
    st = dw.stable_bias(more, 3, 1.0)
    assert st["side"] == dw.PUTS and st["changes"] == 2


def test_a_failed_integrity_bar_breaks_the_confirmation_run():
    rs = readings(ctx(0, "NEUTRAL", 100), ctx(5, "BULLISH", 115), ctx(10, "BULLISH", 116, status="FAIL"),
                  ctx(15, "BULLISH", 117), ctx(20, "BULLISH", 118))
    assert dw.stable_bias(rs, 3, 1.0)["side"] == dw.NONE              # only 2 good bars after the failed one
    rs += readings(ctx(25, "BULLISH", 119))
    assert dw.stable_bias(rs, 3, 1.0)["side"] == dw.CALLS


def test_missing_atr_never_confirms_a_side_but_no_clear_side_needs_bars_only():
    rs = readings(ctx(0, "NEUTRAL", 100, atr=None), *[ctx(5 * i, "BULLISH", 150, atr=None) for i in range(1, 5)])
    st = dw.stable_bias(rs, 3, 1.0)
    assert st["side"] == dw.NONE and st["pending"]["atr_missing"] is True


def test_bias_block_states_and_text():
    cfg = {"valid": True, "confirm_bars": 3, "band_atr": 1.0, "bar_minutes": 5, "source": "test"}
    rs = readings(ctx(0, "NEUTRAL", 100), ctx(5, "BULLISH", 105), ctx(10, "BULLISH", 106), ctx(15, "BULLISH", 111))
    now = rs[-1].as_of + timedelta(seconds=20)
    b = dw.bias_block(rs, cfg, now, 60)
    assert b["state"] == "OK" and b["text"] == "NIFTY bias: calls side since 09:40" and "not a signal" in b["why"]
    assert dw.bias_block(rs, cfg, now + timedelta(seconds=120), 60)["state"] == "STALE"
    assert dw.bias_block([], cfg, now, 60)["state"] == dw.UNAVAILABLE
    assert dw.bias_block(rs, {"valid": False, "reason": "x"}, now, 60)["state"] == dw.UNAVAILABLE


def test_repo_config_is_valid_and_uncalibrated():
    cfg = dw.load_config()
    assert cfg["valid"], cfg["reason"]
    assert (cfg["confirm_bars"], cfg["band_atr"], cfg["bar_minutes"]) == (3, 1.0, 5)
    assert "UNCALIBRATED" in cfg["source"]


def test_invalid_config_is_reported_not_guessed(tmp_path):
    p = tmp_path / "alerts.yaml"
    p.write_text(yaml.safe_dump({"desk_watch": {"nifty_bias": {"confirm_bars": 0, "band_atr": -1, "bar_minutes": 5},
                                                "watchlist": {"show_from": "8am", "max_rows": 12}}}), encoding="utf-8")
    cfg = dw.load_config(p)
    assert not cfg["valid"] and "confirm_bars" in cfg["reason"] and "band_atr" in cfg["reason"] and "show_from" in cfg["reason"]
    p.write_text("other: 1\n", encoding="utf-8")
    assert "missing" in dw.load_config(p)["reason"]


# ── the route: read-only, honest when nothing is loaded ──────────────────────────────────────────────────────────────

def test_route_answers_unavailable_without_data():
    from ideas.desk_watch_router import build_router

    class Repo:   # T-2144: the recorded NIFTY contexts (none yet)
        def nifty_contexts_for_date(self, day):
            return []

        def recent_nifty_contexts(self, limit):
            return []

    class Settings:
        freshness_seconds = 60

    app = FastAPI()
    app.include_router(build_router(Repo(), Settings()))
    body = TestClient(app).get("/api/ideas/desk/watch").json()
    assert body["information_only"] is True and body["entry_alerts"] is False
    assert body["bias"]["state"] == dw.UNAVAILABLE
    # the staged rule's contract, the "why no index idea" line and the scanner line went with the staged lane; T-1348:
    # the morning watchlist and "Options to watch" blocks are retired
    assert set(body) == {"as_of", "information_only", "entry_alerts", "note", "bias"}
