"""T-2778 (5 Nov 2026 news-impact study: moves after news ran 1.3-1.8x normal size; the direction was not predicted): a
Desk card whose stock had news in the last ``news_in_play.window_hours`` carries an advisory "Stock in play" line,
labelled RESEARCH; never a gate (the Desk verdict is unchanged). T-2779 (a shadow news stance) is not built: the
owner's no-shadow rule supersedes it. The AI service's answer is SIMULATED (a stubbed fetch, fixed times); no network,
no Kite, no orders. Fails on the old code: no ideas.news_in_play, no label, no setting."""
from __future__ import annotations

import asyncio

import pytest

from ideas import news_in_play as nip
from ideas.ideas import desk_action
from ideas.ideas.params import load_params

BODY = {"status": "OK", "window_hours": 24, "as_of": "2026-11-05T05:00:00+00:00",
        "symbols": {"KEI": {"stories": 2, "latest_at": "2026-11-05T04:12:00+00:00"},
                    "NTPC": {"stories": 1, "latest_at": None}}}


def card(symbol: str, **over) -> dict:
    return {"event_id": f"E-{symbol}", "status": "PENDING_APPROVAL",
            "payload": {"idea_id": f"I-{symbol}", "event_type": "ACTIVATED", "kind": "OPTION", "symbol": symbol,
                        "contract": {"underlying": symbol}}, **over}


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(nip, "_cache", {"body": None, "at": None, "hours": None, "tried": None})
    monkeypatch.setattr(nip, "_lock", None)


def test_the_shipped_setting_is_read():
    assert nip.settings(load_params()) == {"window_hours": 24, "refresh_seconds": 300}
    assert nip.settings({"news_in_play": {"window_hours": 0, "refresh_seconds": 300}}) is None   # out of range: no label


def test_a_card_whose_stock_had_news_carries_the_research_line():
    items = [card("KEI"), card("NTPC"), card("RELIANCE"), card("KEI", test=True)]
    assert nip.mark_with(items, BODY, 24) == 2
    kei = items[0][nip.KEY]
    assert kei["label"] == "RESEARCH" and kei["stories"] == 2
    assert kei["text"] == ("Stock in play: 2 news stories on KEI in the last 24 h (newest 09:42) · wider swings likely: "
                           "moves after news ran 1.3-1.8x normal size (RESEARCH, 5 Nov 2026 study of our own data; the "
                           "news did not tell the direction). Information only, never a reason to take or skip a trade.")
    assert items[1][nip.KEY]["text"].startswith("Stock in play: 1 news story on NTPC in the last 24 h · wider")
    assert nip.KEY not in items[2] and nip.KEY not in items[3]           # no story / test data: no label
    stale = [card("KEI")]
    nip.mark_with(stale, {**BODY, "status": "STALE"}, 24)
    assert "the news store was not refreshed lately" in stale[0][nip.KEY]["text"]
    gone = [{**items[0]}]
    nip.mark_with(gone, None, 24)                                          # unreadable answer: the label is cleared
    assert nip.KEY not in gone[0]


def test_the_label_never_changes_the_desk_verdict():
    plain, labelled = card("KEI"), card("KEI")
    nip.mark_with([labelled], BODY, 24)
    assert desk_action.verdict(plain, "items", advisory=True) == desk_action.verdict(labelled, "items", advisory=True)


def test_one_fetch_per_refresh_period_and_a_failure_is_not_retried_at_once(monkeypatch):
    calls = []

    async def ok(hours):
        calls.append(hours)
        return BODY

    async def down(hours):
        calls.append(hours)
        raise OSError("AI service down")
    cfg = {"window_hours": 24, "refresh_seconds": 300}
    monkeypatch.setattr(nip, "fetch_counts", ok)
    assert asyncio.run(nip.counts(cfg, mono=1000.0)) == BODY
    assert asyncio.run(nip.counts(cfg, mono=1200.0)) == BODY and calls == [24]          # cached
    monkeypatch.setattr(nip, "fetch_counts", down)
    assert asyncio.run(nip.counts(cfg, mono=1300.0)) == BODY and calls == [24, 24]      # failed: the last answer held
    assert asyncio.run(nip.counts(cfg, mono=1400.0)) == BODY and calls == [24, 24]      # not retried within the period
    assert asyncio.run(nip.counts(cfg, mono=1700.0)) is None                            # too old to show any more
