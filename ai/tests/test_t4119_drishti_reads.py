"""T-4119 (owner 19 Nov 2026: use the new sources to verify and understand market sentiment): the Drishti sentiment read per
company / per index (aiad.news.drishti_reads), the measured value of the labels (verdict, intervals), the research table by
provider category, the company facts of a saved run (aiad.news.drishti_facts) and the known-before read in an alert's news
context. Stored data only, fixed numbers, a fixed clock, a fake price read: 0 credits. Fails on the old code: none of these
exist there.
"""
from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from aiad.news import context, drishti, drishti_facts as facts, drishti_intel as di, drishti_reads as reads, store, universe
from tests.test_news_contract_and_job import api, auth, news_env  # noqa: F401 (fixtures)
from tests.test_t4119_drishti_intel import IST, UNIVERSE, cal, fake_prices, load, row  # noqa: F401 (fixtures)

NOW = datetime(2026, 11, 20, 4, 0, tzinfo=UTC)   # Fri 20 Nov 09:30 IST


# ---- the numbers behind the words ----

def test_summary_carries_the_interval_of_the_mean_and_the_wilson_interval_of_the_hit_rate():
    got = di.summary([0.01, 0.03, 0.02, 0.04], 1)
    assert got["sd"] == pytest.approx(0.012909944) and got["mean"] == pytest.approx(0.025)
    assert got["ci95"] == pytest.approx([0.025 - 1.96 * 0.012909944 / 2, 0.025 + 1.96 * 0.012909944 / 2])
    lo, hi = got["hit_ci95"]
    assert (lo, hi) == pytest.approx((0.5101, 1.0), abs=1e-3)        # 4 of 4 hits
    assert di.summary([0.01], 1)["ci95"] is None                       # one value: no spread
    assert di.wilson(0, 0) is None and di.wilson(5, 10) == pytest.approx([0.2366, 0.7634], abs=1e-3)


def measured(n=40, mean=0.004, ci=(0.001, 0.007), hit=0.6, hit_ci=(0.52, 0.7), placebo=0.5):
    return {"n": n, "mean": mean, "ci95": list(ci), "hit_rate": hit, "hit_ci95": list(hit_ci),
            "placebo": {"hit_rate": placebo}}


def test_a_label_is_called_an_edge_only_with_enough_sessions_an_interval_off_zero_and_a_hit_rate_above_chance():
    assert di.verdict(measured(), 1, 25)["state"] == di.EDGE
    assert di.verdict(measured(), 1, 25)["word"] == "measured edge"
    assert di.verdict(measured(), 1, 5)["state"] == di.EARLY                     # 5 sessions: n overstates the evidence
    assert di.verdict(measured(n=10), 1, 25)["state"] == di.TOO_FEW
    assert di.verdict(measured(ci=(-0.001, 0.007)), 1, 25)["state"] == di.NO_EDGE     # the interval spans zero
    assert di.verdict(measured(hit_ci=(0.45, 0.7)), 1, 25)["state"] == di.NO_EDGE      # hit rate not clearly above chance
    assert di.verdict(measured(mean=-0.004, ci=(-0.007, -0.001)), -1, 25)["state"] == di.EDGE   # a negative label points down
    assert di.verdict(measured(), -1, 25)["state"] == di.NO_EDGE                 # the same numbers are not an edge for a down label
    assert di.verdict(None, 1, 0)["state"] == di.TOO_FEW


# ---- the research table by provider category ----

def stored_with_categories(news_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(universe, "stock_symbols", lambda: list(UNIVERSE))
    load([row(1, "INFY", "positive", datetime(2026, 11, 9, 16, 0, tzinfo=IST), article_type="Financial Performance"),
          row(2, "SBIN", "negative", datetime(2026, 11, 11, 10, 0, tzinfo=IST), article_type="Financial Performance"),
          row(3, "TCS", "positive", datetime(2026, 11, 11, 10, 5, tzinfo=IST), article_type="Strategic Actions"),
          row(4, "ITC", "neutral", datetime(2026, 11, 11, 10, 7, tzinfo=IST), article_type="Strategic Actions"),
          row(5, "ICICIBANK", "positive", datetime(2026, 11, 11, 10, 9, tzinfo=IST))],
         datetime(2026, 11, 19, 12, 0, tzinfo=UTC))


def test_the_provider_category_is_stored_and_the_view_measures_each_category(news_env, monkeypatch, cal):  # noqa: F811
    stored_with_categories(news_env, monkeypatch)
    conn = store.connect()
    try:
        body = di.view(conn, datetime(2026, 11, 20, 4, 0, tzinfo=UTC), days=30, calendar=cal, read_prices=fake_prices([]))
    finally:
        conn.close()
    cats = {c["category"]: c for c in body["by_category"]}
    assert set(cats) == {"Financial Performance", "Strategic Actions", di.NOT_RECORDED}
    fin = cats["Financial Performance"]
    assert fin["items"] == 2 and fin["counts"] == {"positive": 1, "negative": 1, "neutral": 0}
    assert fin["next_1"]["n"] == 2 and fin["next_1"]["state"] == di.TOO_FEW and fin["next_1"]["word"] == "too few to judge"
    assert cats["Strategic Actions"]["counts"]["neutral"] == 1                    # a neutral story is counted, not measured
    assert cats["Strategic Actions"]["next_1"]["n"] == 1                          # ... only TCS (positive) is measured
    assert cats[di.NOT_RECORDED]["items"] == 1                                    # a story kept without a category
    assert body["sample"]["sessions"] == 1 and set(body["record"])   # every story trades into 11 Nov (Tue 10 Nov is a holiday)
    assert set(body["record"]) == {"positive", "negative"}
    assert body["record"]["positive"]["next_1"]["state"] == di.TOO_FEW and body["min_sessions"] == di.MIN_SESSIONS == 20


def test_loading_a_saved_run_again_adds_the_category_to_a_story_stored_without_it(news_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(universe, "stock_symbols", lambda: list(UNIVERSE))
    at = datetime(2026, 11, 11, 10, 0, tzinfo=IST)
    load([row(1, "INFY", "positive", at)], datetime(2026, 11, 18, 12, 0, tzinfo=UTC))                 # stored before categories
    conn = store.connect()
    assert [i["category"] for i in di.items(conn, datetime(2026, 11, 1, tzinfo=UTC))] == [None]
    conn.close()
    load([row(1, "INFY", "positive", at, article_type="Financial Performance")], datetime(2026, 11, 19, 12, 0, tzinfo=UTC))
    conn = store.connect()
    try:
        got = di.items(conn, datetime(2026, 11, 1, tzinfo=UTC))
    finally:
        conn.close()
    assert [i["category"] for i in got] == ["Financial Performance"] and len(got) == 1


# ---- the read of a company ----

def many(symbol: str, labels: list[str], first_hour: int = 8, day: int = 19) -> list[dict]:
    """Stories of one company on one day, one an hour from ``first_hour`` IST, each with a different link."""
    return [row(day * 100000 + sum(map(ord, symbol)) * 10 + i, symbol, label, datetime(2026, 11, day, first_hour + i, 0, tzinfo=IST))
            for i, label in enumerate(labels)]


@pytest.fixture
def stored(news_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(universe, "stock_symbols", lambda: list(UNIVERSE))
    load(many("INFY", ["negative", "negative", "negative", "negative"]) + many("SBIN", ["negative", "negative", "negative", "positive"])
         + many("TCS", ["positive"]) + many("ITC", ["neutral", "positive"], day=14), datetime(2026, 11, 19, 12, 0, tzinfo=UTC))


def test_a_company_read_counts_the_labels_weighs_the_recent_and_says_lean_and_strong(stored):
    conn = store.connect()
    try:
        body = reads.reads(conn, NOW, ["infy", "SBIN", "TCS", "ITC", "NOSTORY"], days=3, with_facts=False, refresh=False)
    finally:
        conn.close()
    infy, sbin, tcs = body["names"]["INFY"], body["names"]["SBIN"], body["names"]["TCS"]
    assert infy["stories"] == 4 and infy["counts"] == {"positive": 0, "negative": 4, "neutral": 0}
    assert infy["weighted_score"] == -1.0 and infy["lean"] == "negative" and infy["strong"] is True
    assert infy["text"].startswith("4 stories in 3 days: 4 negative, newest ")
    assert infy["articles"][0]["title"].startswith("INFY story number ")
    assert infy["articles"][0]["sentiment"] == "negative" and infy["articles"][0]["age"].endswith("ago")
    assert len(infy["articles"]) == reads.STORY_PREVIEW_LIMIT
    assert sbin["lean"] == "negative" and sbin["strong"] is False                  # 3 of 4 negative: a lean, not strong (-0.5)
    assert -0.6 < sbin["weighted_score"] < -0.4
    assert tcs["stories"] == 1 and tcs["lean"] is None and tcs["text"].startswith("1 story in 3 days: 1 positive")
    assert body["names"]["ITC"]["stories"] == 0 and body["names"]["ITC"]["text"] is None      # 14 Nov is outside 3 days
    assert body["names"]["ITC"]["articles"] == []
    assert body["names"]["NOSTORY"]["lean"] is None and body["credits"] == 0 and body["label"] == di.LABEL


def test_an_old_story_weighs_less_and_a_stale_flow_is_not_strong(news_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(universe, "stock_symbols", lambda: list(UNIVERSE))
    old = [row(900 + i, "INFY", "negative", datetime(2026, 11, 16, 9 + i, 0, tzinfo=IST)) for i in range(4)]
    fresh = [row(950, "INFY", "positive", datetime(2026, 11, 19, 14, 0, tzinfo=IST))]
    load(old + fresh, datetime(2026, 11, 19, 12, 0, tzinfo=UTC))
    conn = store.connect()
    try:
        got = reads.reads(conn, NOW, ["INFY"], days=5, with_facts=False, refresh=False)["names"]["INFY"]
    finally:
        conn.close()
    assert got["counts"] == {"positive": 1, "negative": 4, "neutral": 0}
    assert abs(got["weighted_score"]) < 0.2    # one fresh positive weighs as much as the four old negatives together
    never_old = reads._read_of([{"sentiment": "negative", "published_at": (NOW - timedelta(hours=100)).isoformat()}] * 4, NOW, 5)
    assert never_old["lean"] == "negative" and never_old["strong"] is False      # news this old is not "recent"


def test_an_aggregate_counts_each_story_once_and_a_known_before_read_leaves_out_what_was_not_yet_seen(stored):
    conn = store.connect()
    try:
        both = reads.reads(conn, NOW, ["INFY", "SBIN"], days=3, aggregate=True, with_facts=False, refresh=False)
        none_yet = reads.reads(conn, NOW, ["INFY"], days=3, loaded_by=datetime(2026, 11, 19, 11, 0, tzinfo=UTC),
                               with_facts=False, refresh=False)
    finally:
        conn.close()
    agg = both["aggregate"]
    assert agg["stories"] == 8 and agg["counts"] == {"positive": 1, "negative": 7, "neutral": 0}
    assert agg["names_asked"] == 2 and agg["names_with_news"] == 2
    assert none_yet["names"]["INFY"]["stories"] == 0         # first seen 19 Nov 12:00 UTC: not known at 11:00


# ---- the measured value beside the read ----

def view_body(state_word: dict) -> dict:
    return {"window_days": 90, "sample": {"sessions": 5, "items": 222}, "record": state_word}


def test_the_label_record_is_kept_quoted_and_refreshed_in_the_background(stored):
    conn = store.connect()
    try:
        started: list = []
        first = reads.reads(conn, NOW, ["INFY"], with_facts=False, starter=started.append)
        assert first["record"]["state"] == "NONE" and len(started) == 1       # one background refresh asked for
        assert first["record"]["values"]["positive"]["text"] == "Positive labels so far: no record kept yet"
        again = reads.reads(conn, NOW, ["INFY"], with_facts=False, starter=started.append)
        assert len(started) == 1 and again["record"]["state"] == "NONE"        # a refresh is already running
        reads._refreshing.release()
        rec = {"positive": {"next_1": di.verdict(measured(), 1, 5), "next_3": di.verdict(measured(), 1, 5)},
               "negative": {"next_1": di.verdict(measured(mean=-0.005, ci=(-0.01, -0.001), hit_ci=(0.52, 0.8)), -1, 25),
                            "next_3": di.verdict(measured(), -1, 25)}}
        reads.save_record(conn, view_body(rec), NOW)
        got = reads.reads(conn, NOW + timedelta(hours=1), ["INFY"], with_facts=False, starter=started.append)["record"]
        assert got["state"] == "READY" and len(started) == 1 and got["sessions"] == 5
        assert got["values"]["positive"]["state"] == di.EARLY
        assert got["values"]["positive"]["text"] == ("Positive labels so far: +0.40% next session against the market "
                                                     "(n 40, 5 sessions): too early to judge")
        assert got["values"]["negative"]["state"] == di.EDGE and "measured edge" in got["values"]["negative"]["text"]
        stale = reads.reads(conn, NOW + timedelta(hours=13), ["INFY"], with_facts=False, starter=started.append)["record"]
        assert stale["state"] == "STALE" and len(started) == 2                 # older than 12 h: asked for again
    finally:
        reads._refreshing.release()
        conn.close()


# ---- the company facts of a saved run ----

SIGNED = "https://bucket.example.invalid/EICHERMOT/call.mp3?X-Amz-Signature=secret-value"


def saved_run(folder: Path) -> Path:
    answers = {
        "earnings.g1": ("/v1/earnings", [{"id": "e1", "symbol": "INFY", "quarter": "q2_27", "date": "2026-11-13T11:00:00+00:00",
                                          "summary": "Revenue up 20% YoY; PAT up 15% YoY.", "image": SIGNED}]),
        "concalls.g1": ("/v1/concalls", [{"id": "c1", "symbol": "INFY", "quarter": "q2_27", "date": "2026-11-17T10:00:00+00:00",
                                          "audio_url": SIGNED, "transcript_url": SIGNED,
                                          "sentiment_analysis": {"sentiment": {"key_indicators": {"positive": ["a", "b", "c"],
                                                                                                  "negative": ["x"]}}},
                                          "short_analysis": {"redflags": "A discrepancy was noted."}}]),
        "announcements.g1": ("/v1/announcements", [
            {"id": "a1", "symbol": "INFY", "date": "2026-11-17T08:00:00+00:00", "category": "Credit Rating",
             "summary": "ICRA upgraded the long-term rating."},
            {"id": "a2", "symbol": "INFY", "date": "2026-11-18T08:00:00+00:00", "category": "Buyback", "summary": "Board approved."}]),
        "block_deals.market": ("/v1/block-deals", [{"id": "b1", "symbol": "INFY", "exchange": "NSE", "trade_value_cr": 178.46,
                                                    "shares": 11054203, "price": 161.44, "date": "2026-11-17T09:37:08+00:00"},
                                                   {"id": "b2", "symbol": "TCS", "exchange": "BSE"}]),   # no figures: dropped
        "news.g1.p1": ("/v1/news", []),
    }
    folder.mkdir(parents=True)
    (folder / "report.json").write_text(json.dumps({k: {"route": r} for k, (r, _) in answers.items()}), encoding="utf-8")
    for step, (_, rows) in answers.items():
        (folder / f"{step}.json").write_text(json.dumps({"data": rows, "has_next": False}), encoding="utf-8")
    (folder / "categories.json").write_text(json.dumps({"data": {"important": ["Buyback"], "not_important": ["Credit Rating"]}}),
                                            encoding="utf-8")
    return folder


def test_a_saved_runs_company_facts_are_kept_without_any_signed_link_and_read_back_by_company(news_env, tmp_path):  # noqa: F811
    folder = saved_run(tmp_path / "20261118T191545Z")
    conn = store.connect()
    try:
        first = facts.load_saved(conn, folder, NOW)
        assert first == {"facts": 5, "new": 5, "kinds": {"RESULT": 1, "CONCALL": 1, "ANNOUNCEMENT": 2, "BLOCK_DEAL": 1}}
        assert facts.load_saved(conn, folder, NOW)["new"] == 0                   # idempotent
        stored_text = json.dumps(conn.execute("SELECT * FROM drishti_facts").fetchall())
        assert "X-Amz-Signature" not in stored_text and "bucket.example.invalid" not in stored_text
        got = facts.facts_for(conn, ["infy", "TCS"], NOW)
    finally:
        conn.close()
    assert set(got) == {"INFY"}                                                   # TCS's deal had no figures
    infy = got["INFY"]
    assert infy["result"]["category"] == "Q2 FY27" and infy["result"]["days_ago"] == 6
    assert infy["result"]["text"] == "Revenue up 20% YoY; PAT up 15% YoY."
    assert infy["concall"]["text"] == "Q2 FY27 management call: 3 positive and 1 negative points"
    assert infy["concall"]["red_flags"] == "A discrepancy was noted."
    assert [a["category"] for a in infy["announcements"]] == ["Buyback", "Credit Rating"]          # newest first
    assert [a["important"] for a in infy["announcements"]] == [True, False]
    assert infy["block_deals"][0]["text"] == "11,054,203 shares at Rs 161.44 (Rs 178.46 crore) on NSE"


def test_a_fact_is_known_only_from_its_time_and_stays_recent_for_a_limited_time(news_env, tmp_path):  # noqa: F811
    folder = saved_run(tmp_path / "20261118T191545Z")
    conn = store.connect()
    try:
        facts.load_saved(conn, folder, datetime(2026, 11, 19, 6, 0, tzinfo=UTC))
        before = facts.facts_for(conn, ["INFY"], datetime(2026, 11, 17, 9, 0, tzinfo=UTC))
        early = facts.facts_for(conn, ["INFY"], NOW, loaded_by=datetime(2026, 11, 18, 0, 0, tzinfo=UTC))
        weeks = facts.facts_for(conn, ["INFY"], datetime(2027, 1, 20, tzinfo=UTC))
    finally:
        conn.close()
    assert before["INFY"]["result"]["days_ago"] == 3 and before["INFY"]["block_deals"] == []   # the deal is at 09:37
    assert early == {}                                                            # nothing was stored by 18 Nov 00:00
    assert weeks == {}                                                            # 68 days on: nothing is inside its window
    assert facts.quarter_words("q4_27") == "Q4 FY27" and facts.quarter_words("x") is None


# ---- the alert's news context and the endpoint ----

def test_the_alert_context_carries_the_known_before_read_but_none_for_an_index(stored, tmp_path):
    conn = store.connect()
    try:
        facts.load_saved(conn, saved_run(tmp_path / "20261118T191545Z"), datetime(2026, 11, 19, 6, 0, tzinfo=UTC))
        got = context.read(conn, NOW, "INFY", "BULLISH")
        idx = context.read(conn, NOW, "BANKNIFTY", "BEARISH")
        early = context.read(conn, datetime(2026, 11, 19, 6, 0, tzinfo=UTC), "INFY", "BULLISH")
    finally:
        conn.close()
    assert got["drishti"]["read"]["stories"] == 4 and got["drishti"]["read"]["lean"] == "negative"
    assert got["drishti"]["facts"]["result"]["category"] == "Q2 FY27" and got["drishti"]["record"]["state"] == "NONE"
    assert got["drishti"]["label"] == di.LABEL
    assert idx["drishti"] is None
    assert early["drishti"]["read"]["stories"] == 0           # at 11:30 IST on 19 Nov nothing was stored yet


def test_the_reads_endpoint_needs_news_read_and_validates_its_symbols(api, news_env, monkeypatch):  # noqa: F811 (fixtures)
    monkeypatch.setattr(reads, "_kick_refresh", lambda starter=None: False)
    client, tokens = api
    assert client.get("/v1/news/drishti/reads?symbols=INFY").status_code == 401
    assert client.get("/v1/news/drishti/reads?symbols=INFY", headers=auth(tokens["search_only"])).status_code == 403
    news = auth(tokens["news_only"])
    assert client.get("/v1/news/drishti/reads?symbols=", headers=news).status_code == 422
    assert client.get("/v1/news/drishti/reads?symbols=IN%20FY", headers=news).status_code == 422
    assert client.get("/v1/news/drishti/reads?symbols=INFY&days=31", headers=news).status_code == 422
    body = client.get("/v1/news/drishti/reads?symbols=infy,SBIN&aggregate=true", headers=news).json()
    assert body["store_status"] == "OK" and body["credits"] == 0 and set(body["names"]) == {"INFY", "SBIN"}
    assert body["aggregate"]["stories"] == 0 and body["record"]["state"] == "NONE"
