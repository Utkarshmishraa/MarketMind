"""T-3099 (owner 6 Nov 2026: "news page feels empty and duplicate and not getting full details"): the read groups reports of
one story by one near-duplicate rule, filters before it cuts the page, and says honestly when only a headline exists."""
import json
from datetime import UTC, datetime, timedelta

import pytest

from aiad.news import contracts, grouping, sources, store
from aiad.news.contracts import dedup_key

NOW = datetime(2026, 11, 6, 11, 20, tzinfo=UTC)


def ago(hours: float) -> str:
    return (NOW - timedelta(hours=hours)).isoformat()


def report(title: str, publisher: str = "Mint Markets", hours: float = 1, summary: str = "", source_id: str = "mint-markets",
           symbols: tuple[str, ...] = (), region: str = "IN", published: str | None = "", url: str | None = "") -> dict:
    link = url if url != "" else f"https://x.test/{abs(hash((title, publisher, hours)))}"
    key = dedup_key(link, title, publisher)
    return contracts.NewsEvidence(
        dedup_key=key, source_id=source_id, url=link, title=title, publisher=publisher,
        published_at=ago(hours) if published == "" else published, ingested_at=ago(hours - 0.25), last_seen_at=ago(hours - 0.25),
        region=region, symbols=list(symbols), summary=summary,
        symbol_evidence=[{"symbol": s, "name": s.lower(), "where": "headline", "confidence": "high"} for s in symbols],
        provenance={"feed_ids": [source_id], "sources": [publisher], "display_sources": [publisher], "source_count": 1},
    ).model_dump(mode="json")


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_NEWS_DB", str(tmp_path / "news.sqlite3"))
    monkeypatch.setattr(sources, "_universe", lambda: (list(sources.STATIC_KEYWORD_MAP), [], []))
    store._WINDOWS.clear()
    db = store.connect()
    yield db
    db.close()
    store._WINDOWS.clear()


def put(conn, stories: list[dict]) -> None:
    with conn:
        conn.executemany(
            "INSERT INTO news_items (dedup_key, published_at, ingested_at, last_seen_at, region, source_count, "
            "market_cap_bucket, payload_json) VALUES (?, ?, ?, ?, ?, 1, 'LARGE', ?)",
            [(s["dedup_key"], s["published_at"], s["ingested_at"], s["last_seen_at"], s["region"], json.dumps(s)) for s in stories])


def titles(body: dict) -> list[str]:
    return [s["title"] for s in body["items"]]


def test_the_same_story_from_other_outlets_in_later_runs_is_one_story_with_every_report(conn):
    put(conn, [report("Videocon's Dhoot declared bankrupt by NCLT over SBI's Rs 12,668 crore dues", "Moneycontrol.com", 2, source_id="google-in-001", symbols=("SBIN",)),
               report("Former Videocon promoter Dhoot declared bankrupt in Rs 12,668 crore SBI case", "BW Businessworld", 3, source_id="google-in-002", symbols=("SBIN",)),
               report("Videocon's Dhoot declared bankrupt by NCLT over SBI's Rs 12,668 crore dues", "Mint Companies", 5, "NCLT order on dues.", "mint-companies", ("SBIN",)),
               report("RBI keeps repo rate unchanged", "Business Standard", 1, "The policy.", "bs-markets")])
    body = store.page(conn, region="IN", now=NOW)
    assert body["total"] == 2 and body["reports_total"] == 4
    story = next(s for s in body["items"] if s["report_count"] == 3)
    assert {r["publisher"] for r in story["reports"]} == {"Moneycontrol.com", "BW Businessworld", "Mint Companies"}
    assert all(r["url"] for r in story["reports"])
    assert story["provenance"]["source_count"] == 3
    # the one report with text gives the story its text; the time is the newest report's
    assert story["summary"] == "NCLT order on dues." and story["detail"] == "SOURCE_TEXT"
    assert story["published_at"] == ago(2) and story["first_reported_at"] == ago(5)
    contracts.NewsPage.model_validate({**body, "market_mood": body["market_mood"]})   # the contract carries it all


@pytest.mark.parametrize("a, b", [
    (report("Sensex jumps 593 points, Nifty near 24,500", "A", 1), report("Sensex jumps 1,718 points, Nifty above 25,000", "B", 2)),   # other figures
    (report("Reliance shares rise after quarterly results beat", "A", 1, symbols=("RELIANCE",)),
     report("Infosys shares rise after quarterly results beat", "B", 2, symbols=("INFY",))),                                         # other stocks
    (report("Ventive Hospitality Ltd (NSE:VENTIVE) Q2 2027 Earnings Call Highlights", "A", 1),
     report("Studds Accessories Ltd (NSE:STUDDS) Q2 2027 Earnings Call Highlights", "A", 2)),                                         # a template
    (report("Stock markets rally in early trade on foreign fund inflows", "A", 1),
     report("Stock markets rally in early trade on fresh foreign fund inflows", "B", 30)),                                           # another day
    (report("Gold firms on softer oil prices", "A", 1), report("Gold firms on softer oil prices", "B", 60)),                          # repeated days later
])
def test_different_stories_stay_apart(a, b):
    assert not grouping.same_story(a, b)
    assert len(grouping.group_stories([a, b])) == 2


def test_same_headline_with_the_outlet_name_at_the_end_and_undated_reports():
    plain = report("Oil prices face 12% weekly drop", "Reuters", 1)
    named = report("Oil prices face 12% weekly drop - FXStreet", "FXStreet", 3)
    assert grouping.same_story(plain, named)
    undated = report("Oil prices face 12% weekly drop", "Yahoo", published=None)
    assert grouping.same_story(plain, undated)   # the same headline
    reworded = report("Weekly drop of 12% faced by oil prices this week", "Yahoo", published=None)
    assert not grouping.same_story(plain, reworded)   # its age is unknown, so a rewording does not join


def test_a_chain_of_look_alikes_does_not_grow_into_one_story():
    first = report("Alpha Beta Gamma Delta Epsilon Zeta merger talks", "A", 1)
    close = report("Alpha Beta Gamma Delta Epsilon Theta merger talks", "B", 2)
    far = report("Alpha Beta Theta merger talks Omega Sigma Lambda", "C", 3)   # like the second, not like the first
    assert grouping.same_story(first, close) and grouping.same_story(close, far) and not grouping.same_story(first, far)
    assert len(grouping.group_stories([first, close, far])) == 2


def test_a_google_item_or_an_echo_of_the_headline_is_headline_only(conn):
    google = report("Brent crude falls below $105", "Anadolu", 1, "Brent crude falls below $105 Anadolu", "google-global-001")
    echo = report("Tata Steel opens new unit", "Mint", 2, "Tata Steel opens new unit")
    lede = report("RBI forms a panel", "Mint", 3, "The panel will look at financial markets and how they work.")
    assert grouping.own_text(google) == "" and grouping.own_text(echo) == ""
    assert grouping.own_text(lede) == lede["summary"]
    put(conn, [google, echo, lede])
    body = {s["title"]: s for s in store.page(conn, region="ALL", now=NOW)["items"]}
    assert body[google["title"]]["detail"] == "HEADLINE_ONLY" and body[google["title"]]["summary"] == ""
    assert body[lede["title"]]["detail"] == "SOURCE_TEXT"
    # one story's own read says the same
    assert store.get(conn, google["dedup_key"])["detail"] == "HEADLINE_ONLY"


def test_filters_run_before_the_page_is_cut(conn):
    """The web asked for the newest 60 of everything and filtered those: 21 of 2,786 stories on News > India."""
    world = [report(f"Global story number {i} about things", "W", 0.1 + i / 100, source_id="google-global-001", region="GLOBAL") for i in range(30)]
    india = [report(f"Indian company item {i} wins order", "I", 2 + i / 100, source_id="mint-markets") for i in range(10)]
    linked = report("Infosys wins a large order", "I", 3, symbols=("INFY",))
    put(conn, [*world, *india, linked])
    page = store.page(conn, region="IN", include_us_macro=False, limit=5, now=NOW)
    assert page["total"] == 11 and page["page"]["returned"] == 5 and all(s["region"] == "IN" for s in page["items"])
    away = store.page(conn, region="WORLD", limit=50, now=NOW)
    assert away["total"] == 30 and all(s["region"] != "IN" for s in away["items"])
    assert titles(store.page(conn, region="IN", linked_only=True, now=NOW)) == [linked["title"]]
    assert titles(store.page(conn, region="ALL", about="INFY", now=NOW)) == [linked["title"]]
    assert titles(store.page(conn, region="ALL", about="NOSUCH, COMPANY ITEM 3", now=NOW)) == ["Indian company item 3 wins order"]


def test_a_30_day_window_reaches_past_the_newest_5000(conn):
    recent = [report(f"Recent story {i} code{i}x", "A", 1 + i / 1000) for i in range(5005)]
    old = report("Old company story from three weeks ago", "A", 24 * 21)
    put(conn, [*recent, old])
    assert store.page(conn, region="ALL", window_hours=720, limit=1, now=NOW)["total"] == 5006


def test_pages_that_are_not_market_news_are_left_out_and_counted(conn):
    put(conn, [report("Kalyan Jewellers Share Price, Stock Price - NSE/BSE Live", "NDTV Profit", 1, source_id="ndtv-profit"),
               report("Arsenal vs Slavia Live Streaming: Where To Watch", "NDTV Profit", 2, source_id="google-in-001"),
               report("Sunny Deol visits a farmhouse with his son", "NDTV Profit", 3, source_id="ndtv-profit"),
               report("Cabinet approves a storage scheme", "NDTV Profit", 4, source_id="ndtv-profit"),
               report("ITC visits a farmhouse with his son", "NDTV Profit", 5, source_id="ndtv-profit", symbols=("ITC",)),
               report("A quiet walk in the hills", "Mint Markets", 6)])   # a markets section's own story stays
    body = store.page(conn, region="IN", now=NOW)
    assert body["hidden_not_news"] == 3
    assert set(titles(body)) == {"Cabinet approves a storage scheme", "ITC visits a farmhouse with his son", "A quiet walk in the hills"}


def test_a_new_report_is_seen_at_once_and_a_run_warms_home_and_news_windows(conn, monkeypatch):
    put(conn, [report("First story of the day here", "A", 2)])
    assert store.page(conn, region="ALL", now=NOW)["total"] == 1
    store.page(conn, region="ALL", window_hours=720, now=NOW)
    put(conn, [report("Second story of the day there", "B", 1)])
    assert store.page(conn, region="ALL", now=NOW)["total"] == 2
    store.warm_default_window(conn, NOW)
    assert {k[1] for k in store._WINDOWS} == {store.HOME_WINDOW_HOURS, store.DEFAULT_WINDOW_HOURS}
    monkeypatch.setattr(grouping, "group_stories", lambda stories: pytest.fail("the window was ready"))
    store.page(conn, region="ALL", now=NOW)
    store.page(conn, region="ALL", window_hours=store.HOME_WINDOW_HOURS, now=NOW)


def test_an_old_page_stays_a_valid_contract_and_a_stored_row_never_holds_a_report(conn):
    story = report("Stored story stays as it was", "A", 1)
    put(conn, [story])
    store.page(conn, region="ALL", now=NOW)
    stored = json.loads(conn.execute("SELECT payload_json FROM news_items").fetchone()[0])
    assert stored["reports"] == [] and stored["detail"] is None
