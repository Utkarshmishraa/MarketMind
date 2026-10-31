"""T-2227: a news summary is checked by the one output guard before it is shown (aiad.news.store.with_summaries).

Live 29 Oct: the News page showed qwen3:8b's summary "APL Apollo Tubes may rise if it breaks above Rs 2,260. Traders
might buy if the stock stays above Rs 2,020." Old code stored and showed the model's text as it came. MOCKED model
answers and a fixed clock; no real model is called."""
from datetime import UTC, datetime

import pytest

from aiad.intelligence.market import word_rule
from aiad.intelligence.safety import WITHHELD_TRADE_WORDS, forbidden_content
from aiad.news import store, summaries
from aiad.news.contracts import NewsPage, dedup_key

NOW = datetime(2026, 10, 29, 1, 30, tzinfo=UTC)
LIVE = "APL Apollo Tubes may rise if it breaks above ₹2,260. Traders might buy if the stock stays above ₹2,020."

TRADE_WORDED = [
    LIVE,
    "Traders might buy if the stock stays above Rs 2,020.",
    "Traders might buy if the stock stays above ₹2,020.",
    "Investors may want to sell below Rs 1,900 after the results.",
    "Buy above ₹2,020 with a stop-loss at ₹1,980.",
    "Entry near 2,020; target ₹2,260 and stop loss 1,980.",
    "Analysts set a target of Rs 2,500 for the stock.",
    "The shares may rally if Reliance stays above its recent high.",
    "Accumulate the stock on dips, the brokerage said.",
    "T r a d e r s might b u y the stock.",
]
NEUTRAL = [
    "APL Apollo Tubes reported a 12% rise in quarterly profit; its shares rose 3% on Tuesday.",
    "Sellers pushed the Nifty lower as oil prices climbed.",
    "The company targets 20 lakh units of annual capacity by 2028.",
    "Tata Motors' bid for Iveco cleared the 80% acceptance threshold, the company said.",
]


def story(n: int) -> dict:
    title = f"Story {n} about APL Apollo Tubes"
    key = dedup_key(f"https://example.invalid/{n}", title)
    return {"dedup_key": key, "source_id": "et-markets", "url": f"https://example.invalid/{n}", "title": title,
            "publisher": "Economic Times", "published_at": NOW.isoformat(), "ingested_at": NOW.isoformat(),
            "last_seen_at": NOW.isoformat(), "region": "IN", "summary": f"Source text of story {n}.",
            "provenance": {"sources": ["Economic Times"], "display_sources": ["Economic Times"], "source_count": 1}}


@pytest.fixture
def news(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    conn = store.connect()
    keys = store.upsert(conn, [(s, [s["dedup_key"]]) for s in (story(n) for n in range(1, 4))], NOW)
    yield conn, keys
    conn.close()


@pytest.mark.parametrize("text", TRADE_WORDED)
def test_a_summary_with_trade_words_is_withheld_when_read(news, text):
    conn, keys = news
    store.save_summary(conn, keys[0], text, provider="local", model="qwen3:8b", now=NOW)
    got = store.get(conn, keys[0])["ai_summary"]
    assert got["text"] == WITHHELD_TRADE_WORDS and got["withheld"] is True
    assert got["provider"] == "local" and got["model"] == "qwen3:8b"     # still labelled with who wrote it


@pytest.mark.parametrize("text", NEUTRAL)
def test_a_plain_summary_is_shown_as_written(news, text):
    conn, keys = news
    store.save_summary(conn, keys[0], text, provider="local", model="qwen3:8b", now=NOW)
    got = store.get(conn, keys[0])["ai_summary"]
    assert got["text"] == text and "withheld" not in got


def test_the_news_page_never_carries_the_live_sentence(news):
    conn, keys = news
    store.save_summary(conn, keys[0], LIVE, provider="local", model="qwen3:8b", now=NOW)
    store.save_summary(conn, keys[1], NEUTRAL[0], provider="local", model="qwen3:8b", now=NOW)
    page = NewsPage.model_validate({**store.page(conn, now=NOW), "writer": "aiad"}).model_dump(mode="json")
    by_key = {i["dedup_key"]: i["ai_summary"] for i in page["items"]}
    assert by_key[keys[0]]["text"] == WITHHELD_TRADE_WORDS and by_key[keys[0]]["withheld"] is True
    assert by_key[keys[1]]["text"] == NEUTRAL[0] and by_key[keys[1]]["withheld"] is False
    assert "buy" not in str(page).lower()


def test_a_run_counts_withheld_summaries_and_the_prompt_carries_the_word_rule(news):
    conn, keys = news
    prompts: list[str] = []
    answers = iter([LIVE, NEUTRAL[0], "Investors could sell below Rs 1,900."])

    def runner(prompt):
        prompts.append(prompt)
        return "qwen3:8b", next(answers), None
    out = summaries.run_once(conn, runner, now=NOW)
    assert out["summarised"] == 3 and out["withheld"] == 2
    assert all(word_rule() in p and "price level" in p for p in prompts)
    shown = [store.get(conn, k)["ai_summary"]["text"] for k in keys]
    assert shown.count(WITHHELD_TRADE_WORDS) == 2 and NEUTRAL[0] in shown


def test_the_level_rules_are_only_for_text_without_trade_evidence():
    # The market explain / Desk path describes MIA's own idea's levels; its guard is unchanged (levels off).
    described = "The idea's entry at 24500 and its stop at 24300 were set by MIA."
    assert forbidden_content(described) == []
    assert forbidden_content(described, levels=True)
    assert word_rule("setup.side") == ("Do not use the words buy, sell or short: describe a side with the words in "
                                       "setup.side, and say buyers, sellers, buying or selling pressure for market "
                                       "activity.")
