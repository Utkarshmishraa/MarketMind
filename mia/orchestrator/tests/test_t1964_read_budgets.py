"""T-1964 / T-2032 / T-1893 / T-1936 / T-2025 (live 28 Oct in session: /inbox 3.4 s against 500 ms, the Desk monitor
1.8 s against 1 s, the monitor alerts view 1.5 s): the slow Desk reads on a realistic SIMULATED desk (60 pending option
cards, 200 history rows), reads spaced as live (the Desk polls each list every 60 s and the monitor is rebuilt on change
hints, so every per-read window of 5-15 s has passed between two reads), on a fixed clock.

Root cause 1 (card facts): every list read (each /monitor build, each /inbox read) re-read each underlying's signal-engine
indicators over loopback and waited for them (review B: annotate.row.card_facts 0.64 s mean in session, max 11.9 s), and
re-read its stored daily bars. The simulated indicator read here takes SLOW_INDICATORS_S, the live mean. Budgets come
from mia/config/ui/perf-budget.json (one config, no literal). Every row, quote and budget is SIMULATED; no Kite, no
network, no orders."""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from market_observability.step_timing import parse_server_timing
from orchestrator.ideas import card_risk
from orchestrator.ideas.router import card_annotation
from orchestrator.ideas.router import shared as router_shared
from orchestrator.ideas import read_views
from orchestrator.tests.test_monitor_links import at
from orchestrator.tests.test_t566_inbox_diet import seed
from orchestrator.tests.test_t602_monitor_diet import realistic  # noqa: F401  (pytest fixture)

pytestmark = pytest.mark.timing   # asserts wall-clock time; the release gate runs it in the serial phase

BUDGET = json.loads((Path(__file__).resolve().parents[2] / "config" / "ui" / "perf-budget.json").read_text("utf-8"))
API_MS = BUDGET["apiP95Ms"]["decisions"]
ROUTE_MS = {r["route"]: r.get("budgetMs", API_MS) for r in BUDGET["apiReads"] if r["service"] == "decisions"}
API = "/api/orchestrator"
INBOX = f"{API}/inbox?mode=live&limit=200"
HISTORY_READ = f"{API}/inbox?mode=live&limit=200&view=history"   # the Desk / Charts history read (desk-model, query-core)
MONITOR_DESK = f"{API}/monitor?mode=live&view=desk"
MONITOR_ALERTS = f"{API}/monitor?mode=live&view=alerts"
SLOW_INDICATORS_S = 0.64     # review B / deep-scan-decisions.md: card_facts mean per row in session
READ_GAP_S = 20.0            # past every 5-15 s per-read window, inside a 60 s Desk poll
ROUNDS = 6
PENDING, HISTORY = 60, 200


def _p95(samples: list[float]) -> float:
    return sorted(samples)[max(0, round(0.95 * len(samples)) - 1)]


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

    async def slow_indicators(symbol, timeout=3.0):
        calls.append(symbol)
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


def _timed(c, url: str) -> tuple[float, dict]:
    t = time.perf_counter()
    r = c.get(url)
    assert r.status_code == 200, (url, r.text[:300])
    return (time.perf_counter() - t) * 1000, parse_server_timing(r.headers.get("server-timing"))


def test_card_facts_inputs_are_kept_across_list_reads_so_no_read_waits_for_them(live_like):
    """Old code: every read waited SLOW_INDICATORS_S for the indicators (inbox ~0.8 s, monitor ~0.8 s per read)."""
    c, store, clock, calls = live_like
    for url in (INBOX, HISTORY_READ, MONITOR_DESK, MONITOR_ALERTS):   # the first read: no kept value yet, it waits
        c.get(url)
    timings: dict[str, list[float]] = {INBOX: [], HISTORY_READ: [], MONITOR_DESK: [], MONITOR_ALERTS: []}
    annotate = []
    n = 0
    for _ in range(ROUNDS):
        for url in timings:
            _gap(c, clock)
            n += 1
            _change(store, n)
            ms, steps = _timed(c, url)
            timings[url].append(ms)
            if url == INBOX:
                annotate.append(steps.get("annotate", 0.0))
    report = "\n".join(f"  {u}: p95 {_p95(s):.0f} ms, max {max(s):.0f} ms" for u, s in timings.items())
    report += f"\n  inbox annotate step p95 {_p95(annotate):.0f} ms; indicator reads {len(calls)}"
    print(f"T-1964 list reads, reads {READ_GAP_S:.0f} s apart, indicators {SLOW_INDICATORS_S} s:\n{report}")
    assert _p95(timings[INBOX]) <= ROUTE_MS[f"{API}/inbox"], report
    assert _p95(timings[HISTORY_READ]) <= ROUTE_MS[f"{API}/inbox"], report
    assert _p95(timings[MONITOR_DESK]) <= ROUTE_MS[f"{API}/monitor"], report
    assert _p95(timings[MONITOR_ALERTS]) <= ROUTE_MS[f"{API}/monitor"], report
    assert _p95(annotate) < SLOW_INDICATORS_S * 1000, report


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


def test_the_recorders_identity_view_annotates_nothing_and_answers_inside_the_budget(live_like, monkeypatch):
    """Root cause 2 (live 28 Oct: 461 of 857 daily /inbox reads from a Python service, p95 1.17 s): the jobs loop's
    session recorder read the default list once a minute, annotating every pending card to log row identities. Old
    code: no view=events (422), and the default read it made ran the whole annotation."""
    from orchestrator.ideas import risk_gate
    c, store, clock, calls = live_like
    gate_runs = []
    real = risk_gate.evaluate
    monkeypatch.setattr(risk_gate, "evaluate", lambda *a, **k: gate_runs.append(1) or real(*a, **k))
    samples = []
    for n in range(ROUNDS):
        _gap(c, clock)
        _change(store, 500 + n)
        t = time.perf_counter()
        r = c.get(EVENTS)
        samples.append((time.perf_counter() - t) * 1000)
        assert r.status_code == 200, r.text[:300]
    body = r.json()
    print(f"T-1964 inbox view=events: p95 {_p95(samples):.0f} ms, {len(r.content)} B, {len(body['items'])} rows")
    assert body["view"] == "events" and len(body["items"]) == 100
    logged = {"event_id", "category", "symbol", "title", "event_at", "source"}   # what the recorder logs
    assert all(logged <= set(i) for i in body["items"])
    assert all(set(i) <= set(read_views.EVENTS_VIEW) for i in body["items"])
    assert gate_runs == [] and calls == [], "the identity view ran the card annotation"
    assert body["counts"]["PENDING_APPROVAL"] == PENDING + ROUNDS   # the counts are the list's (each change is a row)
    assert _p95(samples) <= ROUTE_MS[f"{API}/inbox"]


def test_the_session_recorder_reads_the_identity_view_with_its_caller_tag(tmp_path):
    import httpx

    from replay_lab.tools import live_session_recorder as rec
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"items": [{"event_id": "e1", "event_at": at("10:00").isoformat(),
                                                    "category": "OPTION_IDEA", "symbol": "X", "title": "SIMULATED",
                                                    "source": "IDEAS"}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await rec.poll_once(client, "http://decisions:8001", set(), tmp_path / "log.jsonl")
    assert asyncio.run(run()) == (1, 1)
    assert seen[0].url.params["view"] == "events"
    assert seen[0].headers["x-marketmind-caller"] == "session-recorder"
