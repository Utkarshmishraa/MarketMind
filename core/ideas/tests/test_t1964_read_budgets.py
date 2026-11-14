"""T-1964 / T-2032 / T-1893 / T-1936 / T-2025 (live 28 Oct in session: /inbox 3.4 s against 500 ms, the Desk monitor
1.8 s against 1 s, the monitor alerts view 1.5 s): the slow Desk reads on a realistic SIMULATED desk (60 pending option
cards, 200 history rows), reads spaced as live (the Desk polls each list every 60 s and the monitor is rebuilt on change
hints, so every per-read window of 5-15 s has passed between two reads), on a fixed clock.

Root cause 1 (card facts): every list read (each /monitor build, each /inbox read) re-read each underlying's signal-engine
indicators over loopback and waited for them (review B: annotate.row.card_facts 0.64 s mean in session, max 11.9 s), and
re-read its stored daily bars. The simulated indicator read here takes SLOW_INDICATORS_S, the live mean.

T-3601 (14 Nov: the inbox p95 wall-clock bound failed on a clean develop under machine load; that commit and the one
before the 13-14 Nov merges both answered in 200-235 ms against 500 ms on a quiet machine, so the read had not slowed):
the budget is counted, not timed. A list read waits for NO indicator read (a kept value past its fresh window is served
and refreshed by one background read), and the identity view runs no annotation; the old slow path (every list read
waits for the indicators) fails these counts on any machine. Every row and quote is SIMULATED; no Kite, no network, no
orders."""
from __future__ import annotations

import asyncio

import pytest

from ideas.ideas import card_risk
from ideas.ideas.router import card_annotation
from ideas.ideas.router import shared as router_shared
from ideas.ideas import read_views
from ideas.tests.test_monitor_links import at
from ideas.tests.test_t566_inbox_diet import seed
from ideas.tests.test_t602_monitor_diet import realistic  # noqa: F401  (pytest fixture)

API = "/api/ideas"
INBOX = f"{API}/inbox?mode=live&limit=200"
MONITOR_DESK = f"{API}/monitor?mode=live&view=desk"
MONITOR_ALERTS = f"{API}/monitor?mode=live&view=alerts"
SLOW_INDICATORS_S = 0.64     # review B / deep-scan-decisions.md: card_facts mean per row in session
READ_GAP_S = 20.0            # past every 5-15 s per-read window, inside a 60 s Desk poll
ROUNDS = 6
PENDING, HISTORY = 60, 200


@pytest.fixture
def windows_passed(monkeypatch):
    """Reads READ_GAP_S apart: the router's 15 s card-facts window has passed (set before the app is built)."""
    monkeypatch.setattr(card_annotation, "FACTS_CACHE_SECONDS", 0.0)


@pytest.fixture
def live_like(windows_passed, realistic, monkeypatch):
    c, store = realistic
    seed(store, lapsed=HISTORY, pending=PENDING)
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)   # the 5 s shared-annotation window passed too
    # T-2422: these tests measure the card-facts (indicator) layer under list reads; the kept list body (read_flights.
    # KeptAnswers, its own tests in test_t1963_kept_lists) is aged past its windows on every read so each list read
    # builds - the indicator layer's rules (fresh 15 s, served-stale 120 s, a failed read never kept) are what is checked
    ages = iter(range(10**6, 10**12, 10**6))
    monkeypatch.setattr(router_shared, "kept_clock", lambda: next(ages))
    clock = {"t": 1000.0}
    monkeypatch.setattr(card_risk, "monotonic", lambda: clock["t"], raising=False)
    monkeypatch.setattr(card_risk, "_REUSED", {}, raising=False)
    monkeypatch.setattr(card_risk, "_REFRESHING", {}, raising=False)
    calls: list[str] = []
    c.waited = []   # T-3601: indicator reads a request waited for (any read that is not a kept value's background refresh)

    async def slow_indicators(symbol, timeout=3.0):
        calls.append(symbol)
        if asyncio.current_task() not in set(card_risk._REFRESHING.values()):
            c.waited.append(symbol)
        await asyncio.sleep(SLOW_INDICATORS_S)
        return {"ltp": 101.5, "as_of": at("10:04").isoformat(), "atr": {"5minute": 0.8, "15minute": 1.4}}
    monkeypatch.setattr(card_risk, "indicators", slow_indicators)
    yield c, store, clock, calls


def _change(store, n: int) -> None:
    """A committed store change (a new inbox row): the next /monitor read rebuilds, as after a live change hint."""
    store.inbox.accept(event_id=f"bump{n:03d}", source="IDEAS", category="TRADE", title="SIMULATED", message="SIMULATED",
                       payload={}, symbol="X", event_at=at("10:01").isoformat())


def _gap(c, clock: dict) -> None:
    """READ_GAP_S pass between two reads: the fixed clock moves on, and what the app started in the background in that
    time (a kept value's refresh, SLOW_INDICATORS_S << READ_GAP_S) has finished, as it has live."""
    clock["t"] += READ_GAP_S

    async def landed():
        await asyncio.gather(*list(getattr(card_risk, "_REFRESHING", {}).values()), return_exceptions=True)
    c.portal.call(landed)


def test_card_facts_inputs_are_kept_across_list_reads_so_no_read_waits_for_them(live_like):
    """Old code: every read waited SLOW_INDICATORS_S for the indicators (inbox ~0.8 s, monitor ~0.8 s per read), so each
    list read below counted waited indicator reads. Now no list read waits for one; the kept values are refreshed in
    the background."""
    c, store, clock, calls = live_like
    for url in (INBOX, MONITOR_DESK, MONITOR_ALERTS):   # the first read: no kept value yet, it waits
        assert c.get(url).status_code == 200
    first_waited = len(c.waited)
    assert first_waited >= 1, "the first list read waited for no indicator read: the desk has no option card"
    before = len(calls)
    waited: dict[str, list[int]] = {INBOX: [], MONITOR_DESK: [], MONITOR_ALERTS: []}
    n = 0
    for _ in range(ROUNDS):
        for url in waited:
            _gap(c, clock)
            n += 1
            _change(store, n)
            w = len(c.waited)
            r = c.get(url)
            assert r.status_code == 200, (url, r.text[:300])
            waited[url].append(len(c.waited) - w)
    report = "\n".join(f"  {u}: indicator reads waited for, per read {s}" for u, s in waited.items())
    report += f"\n  first reads waited {first_waited}; background refreshes after them {len(calls) - before}"
    print(f"T-1964 list reads, reads {READ_GAP_S:.0f} s apart:\n{report}")
    assert all(x == 0 for s in waited.values() for x in s), report
    assert len(calls) - before >= ROUNDS * len(waited), report   # refreshed every gap (past the fresh window), not frozen


def test_kept_indicators_are_refreshed_and_the_detail_read_always_reads_fresh(live_like):
    c, store, clock, calls = live_like
    c.get(INBOX)
    first = len(calls)
    assert first >= 1
    c.get(INBOX)                                  # inside the fresh window: no new read
    assert len(calls) == first
    clock["t"] += card_risk.INDICATORS_FRESH_SECONDS + 1
    c.get(INBOX)                                  # past it: served the kept value, ONE background refresh
    c.get(INBOX)
    assert len(calls) == first + 1
    clock["t"] += card_risk.INDICATORS_STALE_SECONDS + 1
    before = len(calls)
    c.get(INBOX)                                  # too old to serve: read (and waited for) again
    assert len(calls) > before
    # the case file's read (use_cache False) never uses a kept value
    pending = next(i for i in c.get(INBOX).json()["items"] if i["status"] == "PENDING_APPROVAL")
    before = len(calls)
    assert c.get(f"{API}/inbox/{pending['event_id']}", params={"mode": "live", "fresh": "true"}).status_code == 200
    assert len(calls) == before + 1


def test_a_failed_indicator_read_is_never_kept(live_like, monkeypatch):
    c, store, clock, calls = live_like
    answers = []

    async def down(symbol, timeout=3.0):
        answers.append(symbol)
        return None
    monkeypatch.setattr(card_risk, "indicators", down)
    c.get(INBOX)
    c.get(INBOX)
    assert len(answers) == 2   # unknown is that read's answer only; the next read asks again


EVENTS = f"{API}/inbox?mode=live&view=events&limit=100"


def test_the_recorders_identity_view_annotates_nothing(live_like, monkeypatch):
    """Root cause 2 (live 28 Oct: 461 of 857 daily /inbox reads from a Python service, p95 1.17 s): the jobs loop's
    session recorder read the default list once a minute, annotating every pending card to log row identities. Old
    code: no view=events (422), and the default read it made ran the whole annotation."""
    from ideas.ideas import risk_gate
    c, store, clock, calls = live_like
    gate_runs = []
    real = risk_gate.evaluate
    monkeypatch.setattr(risk_gate, "evaluate", lambda *a, **k: gate_runs.append(1) or real(*a, **k))
    for n in range(ROUNDS):
        _gap(c, clock)
        _change(store, 500 + n)
        r = c.get(EVENTS)
        assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body["view"] == "events" and len(body["items"]) == 100
    logged = {"event_id", "category", "symbol", "title", "event_at", "source"}   # what the recorder logs
    assert all(logged <= set(i) for i in body["items"])
    assert all(set(i) <= set(read_views.EVENTS_VIEW) for i in body["items"])
    assert gate_runs == [] and calls == [], "the identity view ran the card annotation"
    assert body["counts"]["PENDING_APPROVAL"] == PENDING + ROUNDS   # the counts are the list's (each change is a row)


def test_the_session_recorder_reads_the_identity_view_with_its_caller_tag(tmp_path):
    import httpx

    from backtest.tools import live_session_recorder as rec
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"items": [{"event_id": "e1", "event_at": at("10:00").isoformat(),
                                                    "category": "OPTION_IDEA", "symbol": "X", "title": "SIMULATED",
                                                    "source": "IDEAS"}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await rec.poll_once(client, "http://ideas:8001", set(), tmp_path / "log.jsonl")
    assert asyncio.run(run()) == (1, 1)
    assert seen[0].url.params["view"] == "events"
    assert seen[0].headers["x-marketmind-caller"] == "session-recorder"
