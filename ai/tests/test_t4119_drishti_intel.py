"""T-4119: the News page's Drishti view (aiad.news.drishti_intel, GET /v1/news/drishti/intelligence): stored data only,
0 credits. Fixed numbers for the statistics, the session owner (shared.session, core/config) for the alignment, a seeded
placebo, recorded prices from a fake market-data read. Fails on the old code: no such module or route.
"""
from __future__ import annotations

import io
import json
import sys
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from aiad.news import collector, drishti, drishti_intel as di, sources, store, universe
from tests.test_news_contract_and_job import api, auth, news_env  # noqa: F401 (fixtures)

IST = timezone(timedelta(hours=5, minutes=30))
CORE = Path(__file__).resolve().parents[2] / "core"
UNIVERSE = ["HDFCBANK", "ICICIBANK", "INFY", "ITC", "SBIN", "TCS"]


@pytest.fixture
def cal(monkeypatch):
    """The real session owner over the repository's schedule and holiday list (NSE 2026: Tue 10 Nov is a holiday)."""
    try:
        import shared.session  # noqa: F401
    except ImportError:
        monkeypatch.syspath_prepend(str(CORE))
        sys.modules.pop("shared", None)
    return di.SessionCalendar.load()


# ---- statistics on fixed numbers ----

def test_summary_counts_the_hits_in_the_labels_direction():
    got = di.summary([0.01, -0.02, 0.03], 1)
    assert got["n"] == 3 and got["mean"] == pytest.approx(0.02 / 3) and got["median"] == 0.01
    assert got["hit_rate"] == pytest.approx(2 / 3) and got["up_share"] == pytest.approx(2 / 3)
    assert di.summary([0.01, -0.02, 0.03], -1)["hit_rate"] == pytest.approx(1 / 3)
    assert di.summary([0.01], None)["hit_rate"] is None
    assert di.summary([], 1) == {"n": 0, "mean": None, "median": None, "hit_rate": None, "up_share": None}


def test_ols_slope_t_and_r_squared_on_fixed_numbers():
    got = di.ols([1, 0, -1, 1, -1], [0.02, 0.0, -0.01, 0.03, -0.02])
    assert got["n"] == 5 and got["slope"] == pytest.approx(0.02) and got["intercept"] == pytest.approx(0.004)
    assert got["r2"] == pytest.approx(1 - 120 / 1720) and got["t"] == pytest.approx(0.02 / 1e-5 ** 0.5)
    assert di.ols([1, 1, 1], [0.1, 0.2, 0.3])["slope"] is None      # every x the same: no slope
    assert di.ols([1, -1], [0.1, 0.2])["t"] is None                  # under 3 points


# ---- session alignment (shared.session) ----

def test_an_item_counts_on_the_session_it_first_trades_into(cal):
    close = cal.schedule.close_time(date(2026, 11, 9), di.SEGMENT)
    monday = datetime.combine(date(2026, 11, 9), close, IST)
    assert cal.event_session(datetime(2026, 11, 9, 11, 0, tzinfo=IST)) == date(2026, 11, 9)     # in session
    assert cal.event_session(datetime(2026, 11, 9, 7, 0, tzinfo=IST)) == date(2026, 11, 9)      # before the open
    assert cal.event_session(monday - timedelta(minutes=1)) == date(2026, 11, 9)
    assert cal.event_session(monday) == date(2026, 11, 11)          # after the close: next session (Tue 10 Nov holiday)
    assert cal.event_session(datetime(2026, 11, 14, 10, 0, tzinfo=IST)) == date(2026, 11, 16)   # Saturday
    assert cal.event_session(datetime(2026, 11, 13, 4, 0, tzinfo=UTC)) == date(2026, 11, 13)    # 09:30 IST
    assert cal.previous(date(2026, 11, 11)) == date(2026, 11, 9) and cal.later(date(2026, 11, 11), 2) == date(2026, 11, 13)


# ---- abnormal returns ----

def prices(target: dict[date, float]) -> di.Closes:
    """Five universe names at 100 / 101 / 102 on 9 / 11 / 13 Nov; INFY moves as given."""
    flat = {date(2026, 11, 9): 100.0, date(2026, 11, 11): 101.0, date(2026, 11, 13): 102.0}
    return {**{s: dict(flat) for s in UNIVERSE if s != "INFY"}, "INFY": target}


def test_the_abnormal_return_is_the_company_minus_the_equal_weight_universe(cal):
    p = prices({date(2026, 11, 9): 100.0, date(2026, 11, 11): 105.0, date(2026, 11, 13): 103.0})
    open_now = date(2026, 11, 20)
    one = di.abnormal("INFY", date(2026, 11, 11), 1, p, UNIVERSE, cal, open_now)
    three = di.abnormal("INFY", date(2026, 11, 11), 3, p, UNIVERSE, cal, open_now)
    assert one["state"] == "OK" and one["value"] == pytest.approx(0.05 - (5 * 0.01 + 0.05) / 6)
    assert three["value"] == pytest.approx(0.03 - (5 * 0.02 + 0.03) / 6)
    pending = di.abnormal("INFY", date(2026, 11, 11), 3, p, UNIVERSE, cal, date(2026, 11, 12))
    assert pending["state"] == "PENDING" and "not available yet" in pending["reason"]
    missing = di.abnormal("INFY", date(2026, 11, 11), 1, {**p, "INFY": {}}, UNIVERSE, cal, open_now)
    assert missing["state"] == "NO_PRICE" and "no recorded close for INFY" in missing["reason"]
    thin = di.abnormal("INFY", date(2026, 11, 11), 1, {"INFY": p["INFY"]}, UNIVERSE, cal, open_now)
    assert thin["state"] == "NO_PRICE" and "too few universe prices" in thin["reason"]


def test_the_placebo_is_reproducible_and_never_draws_the_items_own_session(cal):
    days = [date(2026, 11, d) for d in (2, 3, 4, 5, 6, 9, 11, 12, 13, 16, 17, 18, 19)]
    p = {s: {d: 100.0 + i * (k + 1) * 0.3 + (d.day % 3) for i, d in enumerate(days)} for k, s in enumerate(UNIVERSE)}
    sessions = days[1:-1]
    obs = [{"key": f"k{i}", "symbol": UNIVERSE[i % 6], "session": d, "sentiment": ("positive", "negative")[i % 2]}
           for i, d in enumerate(sessions)]
    first = di.placebo(obs, sessions, 1, p, UNIVERSE, cal, date(2026, 11, 20), seed=7)
    assert first == di.placebo(obs, sessions, 1, p, UNIVERSE, cal, date(2026, 11, 20), seed=7)
    assert first != di.placebo(obs, sessions, 1, p, UNIVERSE, cal, date(2026, 11, 20), seed=8)
    assert sum(len(v) for v in first.values()) == len(obs)
    lone = [{"key": "k", "symbol": "INFY", "session": date(2026, 11, 11), "sentiment": "positive"}]
    assert di.placebo(lone, [date(2026, 11, 11)], 1, p, UNIVERSE, cal, date(2026, 11, 20)) == {
        "positive": [], "negative": [], "neutral": []}


# ---- the stored items and the whole view ----

def row(n: int, symbol: str, sentiment: str, at: datetime, **over) -> dict:
    return {"id": f"n{n}", "title": f"{symbol} story number {n} about quarterly results and guidance",
            "summary": f"Summary {n}.", "symbol": symbol, "sentiment": sentiment, "source": "Economic Times",
            "link": f"https://example.invalid/story-{n}", "date": at.astimezone(UTC).isoformat(), **over}


def load(rows: list[dict], first_seen: datetime) -> None:
    keyword_map = sources.keyword_ticker_map()
    reports = [r for r in (drishti.to_report(x, set(UNIVERSE), keyword_map) for x in rows) if r]
    conn = store.connect()
    try:
        store.upsert(conn, [(collector.build_story([r]), collector.member_keys([r])) for r in reports], first_seen)
    finally:
        conn.close()


@pytest.fixture
def stored(news_env, monkeypatch):
    monkeypatch.setattr(universe, "stock_symbols", lambda: list(UNIVERSE))
    load([row(1, "INFY", "positive", datetime(2026, 11, 9, 16, 0, tzinfo=IST)),          # after the close: 11 Nov
          row(2, "INFY:SBIN:NOTLISTED", "negative", datetime(2026, 11, 11, 10, 0, tzinfo=IST)),
          row(3, "TCS", "neutral", datetime(2026, 11, 18, 11, 0, tzinfo=IST)),             # next-3 not closed yet
          row(4, "ITC", "positive", datetime(2026, 9, 1, 11, 0, tzinfo=IST))],             # outside the window
         datetime(2026, 11, 19, 12, 0, tzinfo=UTC))


def fake_prices(asked: list):
    days = [date(2026, 11, d) for d in (6, 9, 11, 12, 13, 16, 17, 18, 19)]

    def read(symbols, start, end):
        asked.append((tuple(symbols), start, end))
        out = {s: {d: 100.0 + i for i, d in enumerate(days)} for s in symbols}
        out["INFY"] = {**out["INFY"], date(2026, 11, 11): 110.0}
        return out, None
    return read


def test_the_view_holds_every_measure_and_says_what_is_not_known(stored, cal):
    asked: list = []
    conn = store.connect()
    try:
        body = di.view(conn, datetime(2026, 11, 20, 4, 0, tzinfo=UTC), days=30, calendar=cal,
                       read_prices=fake_prices(asked))
    finally:
        conn.close()
    assert body["schema"] == di.SCHEMA and body["credits"] == 0 and body["label"] == di.LABEL
    assert body["sentiment"]["counts"] == {"positive": 1, "negative": 1, "neutral": 1}
    assert body["sentiment"]["share"]["positive"] == pytest.approx(1 / 3)
    assert asked[0][1] == date(2026, 11, 9) and set(asked[0][0]) == set(UNIVERSE)   # the universe, from the base close
    first = next(i for i in body["items"] if i["sentiment"] == "positive")
    assert first["companies"] == ["INFY"] and first["event_session"] == "2026-11-11"   # 16:00 Mon, Tue a holiday
    infy = first["returns"][0]["next_1"]
    assert infy["state"] == "OK" and infy["value"] > 0       # INFY jumped on 11 Nov against the universe
    second = next(i for i in body["items"] if i["sentiment"] == "negative")
    assert second["companies"] == ["INFY", "SBIN"] and "NOTLISTED" in second["mentions"]
    tcs = next(i for i in body["items"] if i["companies"] == ["TCS"])
    assert tcs["returns"][0]["next_1"]["state"] == "OK" and tcs["returns"][0]["next_3"]["state"] == "PENDING"
    assert body["pending"] == 0 and len(body["items"]) == 3   # the September item is outside the window
    assert set(body["by_sentiment"]) == {"positive", "negative", "neutral"}
    assert body["by_sentiment"]["positive"]["next_1"]["n"] == 1 and "placebo" in body["by_sentiment"]["positive"]["next_1"]
    assert body["regression"]["next_1"]["n"] == 4 and body["regression"]["next_3"]["n"] == 3
    assert body["sample"]["small"] and "too few to judge" in body["sample"]["warning"]
    names = {r["symbol"]: r for r in body["per_name"]}
    assert names["INFY"]["items"] == 2 and names["INFY"]["counts"] == {"positive": 1, "negative": 1, "neutral": 0}
    assert body["freshness"]["newest_item_at"].startswith("2026-11-18") and body["freshness"]["last_checked_at"] is None
    assert body["freshness"]["live_switch_on"] is False


def test_without_the_calendar_or_prices_the_rows_say_so(stored, monkeypatch, cal):
    def no_calendar():
        raise di.CalendarUnavailable("the trading calendar (shared.session) is not available to the AI service")
    monkeypatch.setattr(di.SessionCalendar, "load", staticmethod(no_calendar))
    conn = store.connect()
    try:
        body = di.view(conn, datetime(2026, 11, 20, 4, 0, tzinfo=UTC), days=30)
        priced = di.view(conn, datetime(2026, 11, 20, 4, 0, tzinfo=UTC), days=30, calendar=cal,
                         read_prices=lambda s, a, b: ({}, "market-data did not answer the recorded price reads"))
    finally:
        conn.close()
    assert body["status"] == "PARTIAL" and body["items"][0]["returns"][0]["next_1"]["state"] == "NO_CALENDAR"
    assert "market-data did not answer" in priced["reasons"][0]
    assert {r["next_1"]["state"] for i in priced["items"] for r in i["returns"]} == {"NO_PRICE"}


def test_recorded_closes_read_day_bars_only_from_market_data(monkeypatch):
    seen = []

    class Answer(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(url, timeout):
        seen.append(url)
        bars = [["2026-11-11T00:00:00+0530", 1, 1, 1, 101.5, 9], ["bad"]]
        return Answer(json.dumps({"bars": {"day": bars}, "provider": "RECORDED", "kite_calls": 0}).encode())
    monkeypatch.setattr(di.urllib.request, "urlopen", urlopen)
    di._CACHE.clear()
    assert di.recorded_closes(["INFY"], date(2026, 11, 9), date(2026, 11, 13))[1].startswith("market-data's address")
    monkeypatch.setenv("AI_MARKET_DATA_URL", "http://market-data:8004")   # the name compose sets
    closes, problem = di.recorded_closes(["INFY"], date(2026, 11, 9), date(2026, 11, 13))
    assert problem is None and closes == {"INFY": {date(2026, 11, 11): 101.5}}
    assert "/api/market/recorded?" in seen[0] and "interval=day" in seen[0] and "symbol=INFY" in seen[0]
    di.recorded_closes(["INFY"], date(2026, 11, 9), date(2026, 11, 13))
    assert len(seen) == 1   # cached


def test_the_endpoint_needs_news_read_and_answers_the_view(api, news_env, monkeypatch):  # noqa: F811 (fixtures)
    client, tokens = api
    assert client.get("/v1/news/drishti/intelligence").status_code == 401
    assert client.get("/v1/news/drishti/intelligence", headers=auth(tokens["search_only"])).status_code == 403
    assert client.get("/v1/news/drishti/intelligence?days=0", headers=auth(tokens["news_only"])).status_code == 422
    body = client.get("/v1/news/drishti/intelligence?days=7", headers=auth(tokens["news_only"])).json()
    assert body["store_status"] == "OK" and body["status"] == "EMPTY" and body["window_days"] == 7
    assert body["credits"] == 0 and body["items"] == [] and "no Drishti news is stored" in body["reasons"][-1]
