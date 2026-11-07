"""T-2790: two /monitor build steps named by the 4 Nov live steps_ms (monitor_build_slow lines).

``annotate.row.backtest`` (mean 0.49 s, max 5.9 s; 1.1 s mean on the builds that re-read the 30 s annotation config):
each full row looked its backtest evidence up in its own worker thread (up to ANNOTATE_CONCURRENCY at once) and the
shared inputs' evidence fingerprint (three YAML reads) was resolved lazily on first use, so the rows of a build that
made a new shared dict all missed it and recomputed it in parallel. Replayed on the 4 Nov after-close copy (60 rows,
one CPU-bound thread beside it): summed step 2.0-2.5 s, 4-5 fingerprint computes per call -> 13-15 ms, one compute.
Now the fingerprint is part of lookup.shared_inputs and every row's lookup runs in ONE worker-thread step.

``build.finish.alert_stats`` (mean 0.39 s): the statistics count today's alerts only, but every build read the newest
stats_scan_limit rows of every day per source (3,877 rows on the copy, 541 of them today's). The reads now start at
held_floor(today). On the copy (54 instants over 3-4 Nov): 245-290 ms -> 73-89 ms idle, 550-580 -> 330-365 ms with a
busy thread, the same policy and statistics at every instant.

Counting, not timing. Every row is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import json
import threading
from datetime import datetime, timedelta, timezone

from ideas import alert_budget
from ideas.clock import IST
from ideas.ideas import monitor
from ideas.ideas.read_views import _ANNOT_CONFIG
from ideas.tests.test_monitor_links import DAY, at, env  # noqa: F401  (pytest fixture)
from ideas.tests.test_t566_monitor_desk_diet import seed_desk
from ideas.tests.test_t602_monitor_diet import realistic  # noqa: F401  (pytest fixture)
from ideas.tests.test_t927_monitor_per_build_reads import MONITOR, Counter, _rows


def test_the_shared_backtest_inputs_carry_the_fingerprint_before_any_row_runs(tmp_path, monkeypatch):
    """Old code: shared_inputs left the fingerprint for the first row, so parallel rows each computed it."""
    from backtest.core import lookup, stats as stats_module
    path = tmp_path / "stats.json"
    path.write_text(json.dumps({"generated_at": "2026-10-16T10:00:00+00:00", "symbols": {}, "universe": {
        "STAGED_BREAKOUT|CE": {"MODELLED|5minute": {"development": {"n": 5, "t1_rate": 0.4}}}}}), encoding="utf-8")
    lookup.reset_cache()
    prints = Counter(monkeypatch, stats_module, "current_fingerprint")
    monkeypatch.setattr(lookup, "_stats_path", lambda config: path)
    shared = lookup.shared_inputs({"lookup": {}})
    assert prints.n == 1 and isinstance(shared.get("fingerprint"), str), (prints.n, shared)
    threads = [threading.Thread(target=lambda s=s: lookup.backtest_for(s, "STAGED_BREAKOUT", "CE", "OPTION",
                                                                       shared=shared)) for s in "ABCDEFGH"]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert prints.n == 1, prints.n                      # the rows only read it
    lookup.reset_cache()


def test_a_rebuild_looks_every_rows_backtest_up_in_one_worker_step(realistic, monkeypatch):  # noqa: F811
    """Old code: one asyncio.to_thread per row (each waited for its own thread-pool turn)."""
    from backtest.core import lookup
    from ideas.tests.test_t1380_monitor_snapshot import every_read_rebuilds
    c, store = realistic
    entry_ids, watch_ids = seed_desk(store, entry=12, watch=4)
    every_read_rebuilds(monkeypatch)
    _ANNOT_CONFIG.clear()                               # a build that resolves the shared inputs afresh
    step = threading.local()
    turns = iter(range(1, 10 ** 6))
    real_to_thread = asyncio.to_thread

    async def to_thread(func, /, *args, **kwargs):
        turn = next(turns)

        def run():
            step.turn = turn
            try:
                return func(*args, **kwargs)
            finally:
                step.turn = None
        return await real_to_thread(run)
    monkeypatch.setattr(asyncio, "to_thread", to_thread)
    seen: list = []
    real_lookup = lookup.backtest_for

    def backtest_for(*args, **kwargs):
        seen.append(getattr(step, "turn", None))
        return real_lookup(*args, **kwargs)
    monkeypatch.setattr(lookup, "backtest_for", backtest_for)
    rows = _rows(c.get(MONITOR).json())
    assert set(entry_ids) <= set(rows)
    full = [r for r in rows.values() if isinstance(r.get("backtest"), dict) and r["backtest"].get("status")]
    assert len(seen) >= len(entry_ids) and len(full) >= len(entry_ids), (len(seen), len(full))
    assert None not in seen and len(set(seen)) == 1, sorted(set(seen))   # one worker step for every row


def _accept(store, event_id: str, when: datetime, event_type: str = "STOP_HIT", **payload) -> None:
    store.inbox.accept(event_id=event_id, source="TRACKER", category="PERSONAL_TRADE", title=event_type,
                       message="SIMULATED", symbol="X", event_at=when.isoformat(),
                       payload={"event_type": event_type, "position_id": f"p-{event_id}", **payload},
                       status="ALERT_ONLY")


def test_alert_statistics_read_only_todays_rows_and_count_the_same(env, monkeypatch):  # noqa: F811
    """Old code: the three statistics reads returned the newest stats_scan_limit rows of every day."""
    store, _tracker = env
    for back in (1, 2, 3):                              # earlier sessions, stored in IST like event_at
        for i in range(15):
            _accept(store, f"old{back}-{i}", at("10:00", DAY - timedelta(days=back)) + timedelta(minutes=i))
    _accept(store, "late-yesterday", at("23:55", DAY - timedelta(days=1)))   # IST 23:55 the day before: not today
    # today's first minutes stored as UTC (received_at style): 18:35Z the day before = 00:05 IST today
    _accept(store, "utc-midnight", at("00:05").astimezone(timezone.utc))
    for i in range(6):
        _accept(store, f"today-{i}", at("11:00") + timedelta(minutes=i), "TARGET_1_HIT" if i % 2 else "STOP_HIT")
    read: list[dict] = []
    real_select = store.inbox.select

    def select(**kwargs):
        rows = real_select(**kwargs)
        read.extend(rows)
        return rows
    monkeypatch.setattr(store.inbox, "select", select)
    cfg = monitor.load_monitoring()
    now = at("11:10")
    policy, stats = monitor._alert_load(store, cfg, [], [], now, None)
    assert policy["enabled"] is True
    ids = {r["event_id"] for r in read}
    # every row of today, none of the earlier sessions; an IST time after 18:30 the day before sorts at or after the
    # floor (held_floor's documented bound) and is read, but compute_stats does not count it
    assert ids == {"late-yesterday", "utc-midnight", *(f"today-{i}" for i in range(6))}, sorted(ids)
    # the same statistics as over every stored row (the old, unbounded read)
    acfg = alert_budget.load_config()
    everything = [monitor._alert(r) for r in real_select(statuses=["ALERT_ONLY"], oldest_first=False, limit=10 ** 6)]
    # my_signals is the Desk's own fact on top (My strategy signals by side, read from the ideas table), not an alert count
    assert stats.pop("my_signals") == {"long": 0, "short": 0}
    assert stats == alert_budget.compute_stats(everything, now, acfg)
    assert stats["total"] == 7 and stats["by_tier"]["critical"] == 4, stats
    assert now.astimezone(IST).date() == DAY
