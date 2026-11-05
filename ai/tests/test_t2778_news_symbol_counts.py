"""T-2778 (5 Nov 2026 news-impact study: a stock moves 1.3-1.8x its normal size after news; the direction is not
predicted): GET /v1/news/symbols counts the stored stories that name each NSE symbol in the last N hours, for the Desk's
advisory "stock in play" label. Read-only, capability news/read; a count, never a direction or a trade input. Feeds are
the test's own RSS (no network). Fails on the old code: no such read."""
from datetime import timedelta

from aiad.news import job, store
from tests.test_news_contract_and_job import api, auth, news_env  # noqa: F401 (fixtures)


def test_symbol_counts_name_the_stocks_with_news_in_the_window(api, news_env):
    assert job.run_once(fetch=news_env["fetch"])["status"] == "OK"
    client, tokens = api
    body = client.get("/v1/news/symbols", params={"window_hours": 24}, headers=auth(tokens["news_only"])).json()
    assert body["status"] == "OK" and body["window_hours"] == 24
    rel = body["symbols"]["RELIANCE"]
    assert rel["stories"] == 1 and rel["latest_at"]                 # two feeds, one story (deduplicated)
    assert "RBI" not in body["symbols"]                             # a policy story names no stock
    conn = store.connect()
    try:
        later = store.symbol_counts(conn, window_hours=1, now=news_env["now"] + timedelta(hours=3))
    finally:
        conn.close()
    assert later["symbols"] == {} and later["window_hours"] == 1    # outside the window: no count


def test_symbol_counts_need_the_news_read_capability(api):
    client, tokens = api
    assert client.get("/v1/news/symbols").status_code == 401
    assert client.get("/v1/news/symbols", headers=auth(tokens["search_only"])).status_code == 403
