"""T-2760 (4 Nov read-performance review, request timings of 3-4 Nov): two list-read steps still slow.

* /api/ideas/inbox 'annotate' up to 630-720 ms in session. Root cause: the card-facts cache (FACTS_CACHE_SECONDS) was
  keyed on the WHOLE sizing block, which carries the margin snapshot time and live-cash figures that change between
  reads, so a repeat read inside the window missed and recomputed every pending card's facts. The key is now what the
  facts read (planned risk per lot, 1R, the day's open legs, your open positions).
* /api/ideas/list 'links' 497 ms once (p50 8 ms): every list read opened the store for the idea-position links. It now
  uses the /monitor feed's link memo, kept while no change hint is announced (a link write announces one).

Counts calls, never elapsed time. Every row, quote and budget is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import pytest

from ideas.ideas import card_risk
from ideas.ideas import monitor, monitor_cards
from ideas.ideas.router import shared as router_shared
from ideas.ideas.store import IdeaStore
from ideas.tests.test_monitor_links import at
from ideas.tests.test_t566_inbox_diet import seed
from ideas.tests.test_t602_monitor_diet import realistic  # noqa: F401  (pytest fixture)

INBOX = "/api/ideas/inbox?mode=live&limit=200"
LIST = "/api/ideas/list?mode=live"


@pytest.fixture
def reads(realistic, monkeypatch):  # noqa: F811
    c, store = realistic
    seed(store, lapsed=5, pending=6)
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)
    ages = iter(range(10**6, 10**12, 10**6))   # every kept list body has aged out: each read builds (as t1964)
    monkeypatch.setattr(router_shared, "kept_clock", lambda: next(ages))
    return c, store


def _bump(store: IdeaStore, n: int) -> None:
    store.inbox.accept(event_id=f"t2760bump{n}", source="IDEAS", category="TRADE", title="SIMULATED",
                       message="SIMULATED", payload={}, symbol="X", event_at=at("10:01").isoformat())


def test_a_repeat_inbox_read_reuses_card_facts_when_only_the_margin_snapshot_moved(reads, monkeypatch):
    c, store = reads
    from ideas import risk_budget
    real_sizing, stamp = risk_budget.item_sizing, {"n": 0}

    def sizing(*a, **k):   # the live margin snapshot time moves on every read; the planned risk does not
        stamp["n"] += 1
        return {**real_sizing(*a, **k), "margin_as_of": f"2026-11-04T10:0{stamp['n'] % 10}:00+05:30"}
    monkeypatch.setattr(risk_budget, "item_sizing", sizing)
    real_facts, computed = card_risk.card_facts, []

    async def counted(*a, **k):
        computed.append(k.get("subject", {}).get("entry"))
        return await real_facts(*a, **k)
    monkeypatch.setattr(card_risk, "card_facts", counted)
    first = c.get(INBOX)
    assert first.status_code == 200
    cards = len(computed)
    assert cards >= 1
    _bump(store, 1)
    again = c.get(INBOX)
    assert again.status_code == 200 and stamp["n"] > cards   # sizing was recomputed (the snapshot moved) ...
    assert len(computed) == cards                            # ... the facts were not (old: one more set per read)
    assert any(i["status"] == "PENDING_APPROVAL" and i["category"] == "OPTION_IDEA" for i in again.json()["items"])


def test_a_repeat_list_read_reads_the_links_once_until_a_change_hint(reads, monkeypatch):
    c, _store = reads
    monitor_cards.drop_feed_reads()
    calls = []
    real = IdeaStore.links

    def links(self, *a, **k):
        calls.append(k.get("idea_ids"))
        return real(self, *a, **k)
    monkeypatch.setattr(IdeaStore, "links", links)
    assert c.get(LIST).status_code == 200
    first = len(calls)
    assert c.get(LIST).status_code == 200
    assert len(calls) == first                               # old: one store read per list read
    monitor_cards.drop_feed_reads()                                # a change hint (e.g. a link write) drops the memo
    assert c.get(LIST).status_code == 200
    assert len(calls) == first + (1 if first else 0)
