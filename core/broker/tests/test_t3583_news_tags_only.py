"""T-3583 (follow-up of T-3571, seen live 14 Nov 2026): the old store's fallback (AI app down) matched an "about" read by
headline substrings, so the exchange in "Live NSE/BSE Updates" put an ICICI Bank story under BSE Ltd. A stock is matched by
its stored tags only, the one story-symbol rule. SIMULATED rows; fails on the old code."""
from datetime import datetime, timedelta, timezone

from src.services import ai_gateway, market_feed, news_reader
from tests.news_store_fixture import write_rows


def test_t3583_the_old_store_matches_a_stock_by_its_tags_never_a_headline_word(monkeypatch, tmp_path):
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("MARKETMIND_ROLE", "live")
    monkeypatch.setattr(market_feed, "_state", {**market_feed._state, "items": [], "items_by_id": {}, "fetched_at": None})
    monkeypatch.setattr(ai_gateway, "configured", lambda: False)
    news_reader._DOWN.clear()
    news_reader._PAGES.clear()
    published = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()

    def row(i, tickers, title):
        return {"id": f"old-{i}", "title": title, "description": "x", "source": "Mint", "url": None, "publishedAt": published,
                "signal": "INFORMATION", "confidence": None, "tickers": tickers, "region": "IN", "marketCapBucket": "LARGE",
                "sectors": ["Macro"], "macroFactors": [], "rankScore": 1.0, "whyThisCall": "x",
                "verification": {"verified": False, "sources": ["Mint"], "sourceCount": 1, "clusterSize": 1},
                "aiPreview": {"model": "NOT_RUN", "runId": "", "keyTakeaways": []}}

    write_rows(db_path, [row(1, ["ICICIBANK"], "ICICI Bank Stock Price Live NSE/BSE Updates"),
                         row(2, ["BSE"], "BSE shares jump 8% after record Q2 profit")])
    read = lambda about: [i["title"] for i in news_reader.list_news("ALL", False, True, 1, 0, 60, False, about=about)["items"]]
    assert read("BSE") == ["BSE shares jump 8% after record Q2 profit"]
    assert read("ICICIBANK") == ["ICICI Bank Stock Price Live NSE/BSE Updates"]
    assert read("ICICI") == []
