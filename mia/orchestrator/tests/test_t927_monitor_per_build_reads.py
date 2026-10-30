"""T-927 (17 Oct): the desk list rebuild reads what every row shares once per build, not once per row.

Root cause: on a copy of the busy 16 Oct live day (61 entry + 39 watch rows pending) a forced /monitor rebuild took
p50 ~0.72 s, ~0.5 s of it in the per-row annotation. Profiled single-threaded, each entry card parsed costs.yaml for its
sizing block (one YAML parse per card, on the event loop), each risk-gate evaluation re-read the session schedule file
two or three times (market_schedule.load reads the file on every call; the opening-window, last-entry and session
checks each load it) and each backtest lookup stat-ed the data roots. annotate_gate now reads them once per call
(ideas/router.py per_call_inputs) and hands them to the rows. On the copy: p50 0.72 s -> 0.33 s, same body.

Counting, not timing: the test counts the reads per build, and checks every row's verdict, checks, approval, sizing
and backtest are the same as with each row reading for itself (per_call_inputs returning None values = the old path).
Every row and quote is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import json
from pathlib import Path

import market_schedule
from orchestrator import risk_budget
from orchestrator.ideas.router import card_annotation
from orchestrator.tests.test_t566_monitor_desk_diet import ENTRY_ROWS, WATCH_ROWS, seed_desk
from orchestrator.tests.test_t602_monitor_diet import realistic  # noqa: F401  (pytest fixture)

MONITOR = "/api/orchestrator/monitor"
COMPARED = ("risk_gate", "approval", "sizing", "backtest", "blocked_by", "reward_risk", "rr_used", "rr_basis",
            "levels_issue", "liquidity", "time_facts", "stop_check", "exposure", "risk_day", "guardrails")


class Counter:
    def __init__(self, monkeypatch, owner, name):
        self.n = 0
        real = getattr(owner, name)

        def counted(*a, **k):
            self.n += 1
            return real(*a, **k)
        monkeypatch.setattr(owner, name, counted)


def _rows(body: dict) -> dict[str, dict]:
    q = body["queue"]
    return {r["event_id"]: r for r in q["items"] + q["blocked"] + q["held"] + q["watch"]}


def _reads_per_build(c, monkeypatch) -> tuple[dict[str, int], dict]:
    """One forced /monitor rebuild with the shared reads counted (wrappers removed afterwards, so a second call
    counts from zero; the fixture's own patches stay)."""
    import yaml
    from orchestrator.ideas import event_check
    from orchestrator.tests.test_t1380_monitor_snapshot import every_read_rebuilds
    every_read_rebuilds(monkeypatch)   # a real rebuild every call
    targets = {"schedule": (market_schedule, "load"), "costs": (risk_budget, "load_costs"),
               "yaml": (yaml, "safe_load"), "event_files": (event_check, "_read_json")}
    counts = dict.fromkeys(targets, 0)
    originals = {key: getattr(owner, name) for key, (owner, name) in targets.items()}

    def counting(key):
        def wrapper(*a, **k):
            counts[key] += 1
            return originals[key](*a, **k)
        return wrapper
    for key, (owner, name) in targets.items():
        setattr(owner, name, counting(key))
    try:
        body = c.get(MONITOR).json()
    finally:
        for key, (owner, name) in targets.items():
            setattr(owner, name, originals[key])
    return {"rows": len(_rows(body)), **counts}, body


def test_a_busy_rebuild_reads_shared_inputs_once_per_build_not_per_row(realistic, monkeypatch):  # noqa: F811
    c, store = realistic
    seed_desk(store, entry=3, watch=0)
    small, _ = _reads_per_build(c, monkeypatch)
    entry_ids, watch_ids = seed_desk(store)          # the busy 16 Oct shape: 61 entry + 39 watch rows (3 already there)
    busy, body = _reads_per_build(c, monkeypatch)
    rows = _rows(body)
    assert sorted(rows) == sorted(entry_ids + watch_ids) and len(entry_ids) == ENTRY_ROWS and len(watch_ids) == WATCH_ROWS
    assert not any(r["risk_gate"].get("gate_error") for r in rows.values())
    assert sum(1 for r in rows.values() if r.get("sizing")) >= 3 and sum(1 for r in rows.values() if r.get("event_check")) >= 3
    print(f"T-927 reads per build: {small} vs {busy}")
    # old code: each gate evaluation loaded the schedule 2-3 times, each entry card parsed costs.yaml and read the
    # event files and three YAML configs, so 95 more rows meant hundreds more reads. Now they do not grow with rows
    # (the second build may read less: the day's sizing budget is cached between builds).
    for key in ("schedule", "costs", "yaml", "event_files"):
        assert busy[key] <= small[key], (key, small, busy)
    assert busy["costs"] <= 2 and busy["event_files"] <= 3, busy


def test_the_once_per_build_reads_give_the_same_rows_as_per_row_reads(realistic, monkeypatch):  # noqa: F811
    c, store = realistic
    seed_desk(store, entry=12, watch=6)
    new = _rows(c.get(MONITOR).json())
    # the old path: every row reads the schedule, costs.yaml and the backtest inputs itself
    monkeypatch.setattr(card_annotation, "per_call_inputs",
                        lambda: {"schedule": None, "backtest": None, "costs": None, "events": None})
    costs = Counter(monkeypatch, risk_budget, "load_costs")
    from orchestrator.tests.test_t1380_monitor_snapshot import every_read_rebuilds
    every_read_rebuilds(monkeypatch)   # a real rebuild, not the reused first body
    old = _rows(c.get(MONITOR).json())
    assert costs.n == 12, costs.n                                          # one parse per entry card, as before T-927
    assert sorted(new) == sorted(old)
    for event_id, row in new.items():
        for key in COMPARED:
            assert json.dumps(row.get(key), sort_keys=True, default=str) == \
                json.dumps(old[event_id].get(key), sort_keys=True, default=str), (event_id, key)


def test_backtest_lookup_resolves_its_shared_inputs_once_for_many_rows(tmp_path, monkeypatch):
    from replay_lab.backtest import lookup, stats as stats_module
    path = tmp_path / "stats.json"
    path.write_text(json.dumps({"generated_at": "2026-10-16T10:00:00+00:00", "symbols": {}, "universe": {
        "STAGED_BREAKOUT|CE": {"MODELLED|5minute": {"development": {"n": 5, "t1_rate": 0.4}}}}}), encoding="utf-8")
    lookup.reset_cache()
    roots = Counter(monkeypatch, lookup, "_stats_path")
    prints = Counter(monkeypatch, stats_module, "current_fingerprint")
    monkeypatch.setattr(lookup, "_stats_path", _fixed(lookup._stats_path, path))
    shared = lookup.shared_inputs({"lookup": {}})
    with_shared = [lookup.backtest_for(s, "STAGED_BREAKOUT", "CE", "OPTION", shared=shared) for s in ("A", "B", "C", "D")]
    assert roots.n == 1 and prints.n == 1, (roots.n, prints.n)
    lookup.reset_cache()
    alone = [lookup.backtest_for(s, "STAGED_BREAKOUT", "CE", "OPTION", config={"lookup": {}}) for s in ("A", "B", "C", "D")]
    assert roots.n == 5 and prints.n == 5                                   # per row without it (the old path)
    assert with_shared == alone and with_shared[0]["status"] in {"OK", "STALE"}
    lookup.reset_cache()


def _fixed(counted, path: Path):
    def stats_path(config):
        counted(config)
        return path
    return stats_path
