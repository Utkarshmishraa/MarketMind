"""T-1316 (from the T-1305 profile, live 22 Oct: Desk build p50 4.7 s / p95 12.7 s; build.read 0.37 s, build.finish 1.03 s
under load, 0.11 s / 0.78 s at low load). The SQL is cheap; the cost is CPU contention in the 2-CPU decisions container:
the /monitor views and /inbox each ran the same per-card annotation at the same time, and every /monitor build re-read
the alerts feed and alert statistics rows from the inbox.

Pinned here: (1) two concurrent reads annotate each card ONCE (single flight, reuse for MONITOR_REUSE_SECONDS), with the
same verdicts as a fresh annotation; a change hint naming a row recomputes that row; (2) the alerts feed / statistics
rows are reused until a change hint, then read fresh, with an identical body; (3) build.read / build.finish carry
sub-stage timings. Every row and quote is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from ideas import stage_timing
from ideas.inbox import Inbox
from ideas.ideas import monitor_build, monitor_cards
from ideas.ideas import monitor_settings
from ideas.ideas.router import shared as router_shared
from ideas.ideas.store import IdeaStore
from ideas.tests.test_t566_monitor_desk_diet import seed_desk
from ideas.tests.test_t602_monitor_diet import realistic  # noqa: F401  (pytest fixture)

MONITOR = "/api/ideas/monitor"
INBOX = "/api/ideas/inbox"
COMPARED = ("risk_gate", "approval", "sizing", "backtest", "blocked_by", "reward_risk", "rr_used", "rr_basis",
            "levels_issue", "liquidity", "time_facts", "stop_check", "exposure", "risk_day", "guardrails")


class SlowBacktest:
    """Counts the full annotations per row (each full row builds its gate subject once, risk_gate.subject_from_item)
    and holds each for `delay` s in its worker thread, so a second read arrives while the first is still annotating."""

    def __init__(self, monkeypatch, delay: float = 0.0):
        from ideas.ideas import risk_gate
        self.calls: dict[str, int] = {}
        self.started = threading.Event()
        self.delay = delay
        real = risk_gate.subject_from_item

        def counted(item, *a, **k):
            if "event_id" in item:   # an inbox row (the annotation), not a stored idea
                self.calls[item["event_id"]] = self.calls.get(item["event_id"], 0) + 1
                self.started.set()
                if self.delay:
                    time.sleep(self.delay)
            return real(item, *a, **k)
        monkeypatch.setattr(risk_gate, "subject_from_item", counted)


def _monitor_rows(body: dict) -> dict[str, dict]:
    q = body["queue"]
    return {r["event_id"]: r for r in q["items"] + q["blocked"] + q["held"]}


def _same(a: dict, b: dict) -> None:
    for key in COMPARED:
        assert json.dumps(a.get(key), sort_keys=True, default=str) == \
            json.dumps(b.get(key), sort_keys=True, default=str), (a["event_id"], key)


def test_two_concurrent_reads_annotate_each_card_once_with_the_same_verdicts(realistic, monkeypatch):  # noqa: F811
    """Old code: /inbox and the /monitor build each annotated every card (two backtest lookups, two gate runs per
    card, at the same time)."""
    c, store = realistic
    entry_ids, _ = seed_desk(store, entry=4, watch=0)
    slow = SlowBacktest(monkeypatch, delay=0.4)
    with ThreadPoolExecutor(2) as pool:
        inbox = pool.submit(c.get, INBOX)
        assert slow.started.wait(5)            # the /inbox annotation is running ...
        desk = pool.submit(c.get, MONITOR, params={"view": "desk"})   # ... when the Desk build asks for the same cards
        inbox, desk = inbox.result(10), desk.result(10)
    assert inbox.status_code == 200 and desk.status_code == 200, (inbox.text, desk.text)
    assert {e: slow.calls.get(e) for e in entry_ids} == dict.fromkeys(entry_ids, 1), slow.calls
    rows = _monitor_rows(desk.json())
    listed = {r["event_id"]: r for r in inbox.json()["items"]}
    assert sorted(rows) == sorted(entry_ids)
    for event_id in entry_ids:
        assert rows[event_id]["risk_gate"]["verdict"] == listed[event_id]["risk_gate"]["verdict"]
        assert rows[event_id]["approval"]["state"] == listed[event_id]["approval"]["state"]
        assert not rows[event_id]["risk_gate"].get("gate_error")

    # the same verdicts as a fresh annotation (no reuse: each read computes for itself, the pre-T-1316 path)
    shared = {r["event_id"]: r for r in c.get(INBOX).json()["items"]}   # within the window: reused, no new lookup
    assert {e: slow.calls[e] for e in entry_ids} == dict.fromkeys(entry_ids, 1), slow.calls
    slow.delay = 0.0
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)
    monkeypatch.setattr(router_shared, "kept_clock", lambda: float("inf"))   # past the kept-list window (perf sweep)
    fresh = {r["event_id"]: r for r in c.get(INBOX).json()["items"]}
    assert {e: slow.calls[e] for e in entry_ids} == dict.fromkeys(entry_ids, 2), slow.calls
    for event_id in entry_ids:
        _same(shared[event_id], fresh[event_id])


def test_a_change_hint_recomputes_the_named_row_only_and_detail_reads_stay_fresh(realistic, monkeypatch):  # noqa: F811
    c, store = realistic
    entry_ids, _ = seed_desk(store, entry=3, watch=0)
    slow = SlowBacktest(monkeypatch)
    c.get(INBOX)
    c.get(INBOX)
    assert {e: slow.calls[e] for e in entry_ids} == dict.fromkeys(entry_ids, 1), slow.calls
    c.app.state.decision_events.change("inbox_changed", [entry_ids[0]])   # T-586 hint: that row changed
    c.get(INBOX)
    assert [slow.calls[e] for e in entry_ids] == [2, 1, 1], slow.calls
    detail = c.get(f"{INBOX}/{entry_ids[1]}", params={"fresh": "true"})   # the case file never reuses (use_cache False)
    assert detail.status_code == 200
    assert slow.calls[entry_ids[1]] == 2, slow.calls


def test_the_inbox_get_reads_card_quotes_without_waiting_and_the_detail_read_still_waits(realistic, monkeypatch):  # noqa: F811
    """T-1316 (live 22 Oct: annotate.quote_prefetch sat at the full 0.80 s GET_QUOTE_WAIT_S on every read). Old code:
    the /inbox GET awaited the option-quote batch outside liquidity.build_read (only /monitor builds read without
    waiting), so a slow Insight batch cost every /inbox read the whole cap."""
    from ideas.ideas import liquidity
    c, store = realistic
    entry_ids, _ = seed_desk(store, entry=2, watch=0)
    reads: list[bool] = []
    real = liquidity.prefetch_contract_quotes

    async def recorded(*a, **k):
        reads.append(liquidity._BUILD_READ.get())
        return await real(*a, **k)
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", recorded)
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)
    assert c.get(INBOX).status_code == 200
    assert reads and all(reads), reads                         # the GET: stream + cache, no REST wait
    reads.clear()
    assert c.get(f"{INBOX}/{entry_ids[0]}", params={"fresh": "true"}).status_code == 200
    assert reads and not any(reads), reads                     # the case file still waits for a fresh quote


def _feed_selects(monkeypatch) -> list:
    calls = []
    real = Inbox.select

    def counted(self, **kwargs):
        if "ALERT_ONLY" in kwargs.get("statuses", ()) or kwargs.get("categories") == ["TRADE"]:
            calls.append(kwargs)
        return real(self, **kwargs)
    monkeypatch.setattr(Inbox, "select", counted)
    return calls


def test_the_alert_feed_and_statistics_rows_are_reused_until_a_change_hint(realistic, monkeypatch):  # noqa: F811
    """Old code: every /monitor build re-ran the feed selects (3 + the held-critical scan) and the statistics selects."""
    c, store = realistic
    seed_desk(store, entry=2, watch=0)
    store.inbox.accept(event_id="alert0001", source="TRACKER", category="PERSONAL_TRADE",
                       title="STOP_HIT · X26OCT100CE (SIMULATED)", message="SIMULATED stop hit",
                       payload={"event_type": "STOP_HIT", "position_id": "p1"}, symbol="X",
                       event_at="2026-10-22T04:30:00+00:00", status="ALERT_ONLY")
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)   # every GET a real rebuild
    calls = _feed_selects(monkeypatch)
    first = c.get(MONITOR).json()
    assert calls, "the first build reads the feed rows"
    n = len(calls)
    second = c.get(MONITOR).json()
    assert len(calls) == n, calls[n:]                       # no change announced: the rows are reused
    for key in ("alerts", "alert_stats", "alerts_policy"):
        assert json.dumps(first[key], sort_keys=True) == json.dumps(second[key], sort_keys=True), key
    assert [a["event_id"] for a in first["alerts"]].count("alert0001") == 1
    store.inbox.accept(event_id="alert0002", source="TRACKER", category="PERSONAL_TRADE",
                       title="TARGET_HIT · X26OCT100CE (SIMULATED)", message="SIMULATED target hit",
                       payload={"event_type": "TARGET_HIT", "position_id": "p1"}, symbol="X",
                       event_at="2026-10-22T04:31:00+00:00", status="ALERT_ONLY")   # announces inbox_changed
    third = c.get(MONITOR).json()
    assert len(calls) > n                                   # read fresh after the hint
    assert "alert0002" in [a["event_id"] for a in third["alerts"]]


def test_the_feed_reads_are_read_fresh_without_a_change_bus_and_after_the_time_bound(tmp_path, monkeypatch):
    store = IdeaStore(tmp_path / "s.sqlite3", "LIVE")
    store.initialize()
    assert monitor_cards._feed_reads(store) is not monitor_cards._feed_reads(store)   # no bus: never shared (tests, replay)

    class Bus:
        def add_listener(self, fn):
            self.fn = fn
    store.change_bus = Bus()
    first = monitor_cards._feed_reads(store)
    assert monitor_cards._feed_reads(store) is first
    store.change_bus.fn({"type": "quote_freshness_changed"})   # cannot change a feed row
    assert monitor_cards._feed_reads(store) is first
    store.change_bus.fn({"type": "idea_state_changed", "ids": ["i1"]})   # a link changed: held marking may change
    second = monitor_cards._feed_reads(store)
    assert second is not first
    monkeypatch.setattr(monitor_settings, "FEED_REUSE_MAX_SECONDS", 0.0)
    assert monitor_cards._feed_reads(store) is not second


def test_build_read_and_finish_record_their_sub_stages(tmp_path):
    store = IdeaStore(tmp_path / "t.sqlite3", "LIVE")
    store.initialize()

    async def annotate(items):
        return None

    async def build():
        stages = stage_timing.start()
        await monitor_build.build_monitor(store, None, (None, None), annotate)
        return stages
    stages = asyncio.run(build())
    for name in ("build.read.links", "build.read.ideas", "build.read.waiting", "build.read.pending",
                 "build.read.lapses", "build.finish.contracts", "build.finish.queue", "build.finish.held",
                 "build.finish.feed_rows", "build.finish.service_feed", "build.finish.alert_stats",
                 "build.finish.silenced", "build.finish.version", "build.finish.feed_reads"):
        assert name in stages, (name, sorted(stages))
    assert stages["build.read"] >= stages["build.read.pending"]
    assert stages["build.finish"] >= stages["build.finish.alert_stats"]
