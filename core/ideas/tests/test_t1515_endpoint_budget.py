"""T-1515 (owner 23 Oct 2026 22:45: "response time of each page is too slow"): every read the Desk makes on load
answers inside the decisions service's per-endpoint budget (core/config/ui/perf-budget.json apiP95Ms.ideas; the first
Desk snapshot build inside pages.ideas.refreshP95Ms; one config, no literal here) on the 9 Oct-sized SIMULATED desk
fixture.

The budget is a p95 over a few reads per endpoint, so one scheduler hiccup on a loaded machine does not fail it; a
read that does real per-request work (a YAML parse per call, an unbounded store scan) does. Every row, quote and
budget is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import json
import statistics
import time
from pathlib import Path

from ideas.tests.test_t566_inbox_diet import seed
from ideas.tests.test_t602_monitor_diet import PENDING_ROWS, realistic  # noqa: F401  (pytest fixture)
import pytest
from shared.observability.tests.at_rest import at_rest   # T-4049: a wall-clock bound is judged with the machine at rest

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

BUDGET = json.loads((Path(__file__).resolve().parents[2] / "config" / "ui" / "perf-budget.json").read_text("utf-8"))
API_P95_MS = BUDGET["apiP95Ms"]["ideas"]
DESK_REFRESH_MS = BUDGET["pages"]["ideas"]["refreshP95Ms"]
API = "/api/ideas"
# The Desk page's reads (T-3266: its one prepared view) and the shell's beside it, each read once per poll; the Charts
# Ideas list's monitor view and lists ride along as the other heavy ideas reads of a page load.
DESK_READS = [
    f"{API}/desk/view", f"{API}/monitor?mode=live&view=alerts", f"{API}/monitor?mode=live&view=desk",
    f"{API}/premarket-plan", f"{API}/session/mode", f"{API}/risk-budget", f"{API}/risk-day",
    f"{API}/list?mode=live&limit=400&notified_only=true", f"{API}/inbox?mode=live&limit=200", f"{API}/test-mode",
    f"{API}/alerts/history", f"{API}/desk/day-policy", f"{API}/alerts/acks",
]
READS_PER_ENDPOINT = 10


def _p95(samples: list[float]) -> float:
    return sorted(samples)[max(0, round(0.95 * len(samples)) - 1)]


def test_desk_load_reads_answer_inside_the_endpoint_budget(realistic):
    c, store = realistic
    seed(store, lapsed=40, pending=PENDING_ROWS)
    timings, statuses = {}, {}
    with at_rest() as rest:   # 19 Nov 05:41 gate: failed beside the nightly snapshot, passed alone
        for url in DESK_READS:
            samples = []
            for _ in range(READS_PER_ENDPOINT):
                t = time.perf_counter()
                r = c.get(url)
                samples.append((time.perf_counter() - t) * 1000)
                statuses[url] = r.status_code
            timings[url] = samples
    timings = {u: [rest(ms) for ms in s] for u, s in timings.items()}   # every read's milliseconds with the machine at rest
    report = "\n".join(f"  {u}: p95 {_p95(s):.0f} ms, median {statistics.median(s):.0f} ms, first {s[0]:.0f} ms "
                       f"(HTTP {statuses[u]})" for u, s in timings.items())
    print(f"T-1515 Desk load reads (budget p95 {API_P95_MS} ms; the machine {rest.slowdown:.1f}x slower than at rest):\n{report}")
    assert all(code < 500 for code in statuses.values()), report
    # the first /monitor read builds the Desk snapshot: that is the Desk refresh (pages.ideas.refreshP95Ms); every read
    # after it, and every other read, is held to the endpoint budget
    cold = timings[DESK_READS[0]][0]
    assert cold <= DESK_REFRESH_MS, f"first Desk snapshot build {cold:.0f} ms > {DESK_REFRESH_MS} ms:\n{report}"
    warm = {u: (s[1:] if u == DESK_READS[0] else s) for u, s in timings.items()}
    over = {u: round(_p95(s)) for u, s in warm.items() if _p95(s) > API_P95_MS}
    assert not over, f"over the {API_P95_MS} ms endpoint budget:\n{report}"


HEAVY_LIST_READS = [f"{API}/inbox?mode=live&limit=200", f"{API}/list?mode=live&limit=400&notified_only=true"]


def test_heavy_list_reads_encode_their_body_off_the_event_loop(realistic, monkeypatch):
    """Root cause (live 23 Oct 22:30, Desk load): FastAPI encodes a returned dict on the event loop, also for a sync
    handler. inbox / ideas / session outcomes are 0.8-1 MB live and held the loop 0.2-0.7 s each, so the Desk's ~40
    parallel load reads waited behind them (ideas 3.3 s, outcomes 3.0 s, inbox 2.9 s median). Old code: the encode of
    each of these bodies ran with the loop running in that thread."""
    import asyncio

    import fastapi.routing
    from ideas import http_perf
    c, store = realistic
    seed(store, lapsed=40, pending=PENDING_ROWS)
    on_loop: list[str] = []

    def watch(real):
        def encoder(obj, *a, **k):
            try:
                asyncio.get_running_loop()
                if isinstance(obj, dict) and ("items" in obj or "schema" in obj):
                    on_loop.append(",".join(sorted(map(str, obj))[:6]))
            except RuntimeError:
                pass   # a worker thread: no loop here
            return real(obj, *a, **k)
        return encoder
    monkeypatch.setattr(fastapi.routing, "jsonable_encoder", watch(fastapi.routing.jsonable_encoder))
    monkeypatch.setattr(http_perf, "jsonable_encoder", watch(http_perf.jsonable_encoder))
    for url in HEAVY_LIST_READS:
        r = c.get(url)
        assert r.status_code == 200, (url, r.text[:300])
        assert r.headers["content-type"].startswith("application/json") and isinstance(r.json(), dict)
    assert on_loop == [], f"list bodies encoded on the event loop: {on_loop}"


# The config readers still parsed on every call (not on core/config_cache.py): batches.yaml (its anchors resolve against
# today's date), market_events.yaml (its path follows an environment variable), and the readers inside the backtest
# implementation fingerprint (backtest.core.gate_store.IMPLEMENTATION_FILES: ideas.yaml in params.py, costs.yaml,
# backtest.yaml, the gate version itself): an edit there changes the gate cache version and every stored backtest
# figure reads stale until the night recompute, so they move only in a release that plans that recompute.
UNCACHED_READERS = {"jobs/jobs.py", "market_events/repository.py", "shared/contracts/ideas_params.py",
                    "backtest/outcomes.py", "backtest/core/__init__.py", "backtest/core/gate_store.py"}


def test_a_warm_desk_refresh_parses_no_config_yaml_again(realistic, monkeypatch):
    """T-1501 / T-1509: a /monitor rebuild and the Desk's other reads parsed ~50 YAML files per refresh (ideas.yaml in
    load_monitoring per build, risk.yaml, picks, guardrails, alert budget, desk day, gate version...). Warm, with no
    config file changed, none parses again except UNCACHED_READERS (old code: 51 parses on this fixture, all readers)."""
    import traceback

    import yaml
    from ideas.ideas.router import monitor_view
    from ideas.ideas.router import shared as router_shared
    c, store = realistic
    seed(store, lapsed=40, pending=PENDING_ROWS)
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)
    monkeypatch.setattr(monitor_view, "MONITOR_IDLE_REVALIDATE_SECONDS", 0.0)
    for url in DESK_READS + HEAVY_LIST_READS:   # warm: every reader has parsed its file once
        c.get(url)
    parsed: list[str] = []
    real = yaml.safe_load

    def counting(stream):
        frames = [f.filename.split("/core/")[-1] for f in traceback.extract_stack()[:-1]
                  if "/core/" in f.filename and "/tests/" not in f.filename]
        if not frames or frames[-1] not in UNCACHED_READERS:
            parsed.append(" <- ".join(reversed(frames[-3:])))
        return real(stream)
    monkeypatch.setattr(yaml, "safe_load", counting)
    store.inbox.lapse("sim0045", "SIMULATED change")   # a store change: the next /monitor read rebuilds
    for url in DESK_READS + HEAVY_LIST_READS:
        assert c.get(url).status_code == 200, url
    assert parsed == [], "config YAML parsed again on a warm Desk refresh:\n" + "\n".join(parsed)
