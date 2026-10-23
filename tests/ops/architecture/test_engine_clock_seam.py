"""T-1388 (Test a day 3/8): the decisions engine path reads time only through ``orchestrator.clock``.

The engine path is every module the engine entry points load (ENTRY_POINTS: the ideas service passes, the monitor /
stop watch, the alert service, the inbox, early exit, picks, the paper ledger, alert review and session outcomes),
followed through their imports inside ``orchestrator``, minus NOT_ENGINE (reasoned: HTTP routes, network clients,
measurement). In it, a direct wall-clock read (``datetime.now``, ``datetime.utcnow``, ``date.today``, ``time.time``,
``time.monotonic``, ``time.perf_counter``, ``time.sleep``, ``asyncio.sleep`` with a non-zero wait, and a shared
helper that reads the clock when called without a time, e.g. ``ist_today()``; aliases resolved by the architecture
index) fails this guard: a Test-a-day sandbox run installs a simulated clock, and a direct read
would let the engine decide on the time it is replayed at instead of the recorded instant.

ALLOWED lists the few reads that must stay on real time, each with its reason; it only shrinks (an entry that no longer
matches a read fails too). Never weaken this guard to pass: route the read through ``orchestrator.clock`` or add a
reasoned entry for the owner to review."""
from __future__ import annotations

import fnmatch

from .index import index, module_name

ENTRY_POINTS = ("orchestrator.ideas.service", "orchestrator.ideas.monitor", "orchestrator.alerts.service",
                "orchestrator.inbox", "orchestrator.ideas.early_exit", "orchestrator.ideas.picks",
                "orchestrator.ideas.staged", "orchestrator.ideas.risk_gate", "orchestrator.ideas.liquidity",
                "orchestrator.ideas.store", "orchestrator.paper_ledger", "orchestrator.alert_review",
                "orchestrator.session_outcomes")
CLOCK_MODULE = "mia/orchestrator/clock.py"

# loaded by the engine but not part of what it decides (the sandbox never runs them: routes are HTTP, network clients
# are fenced off by replay_lab.sandbox.guard and replaced by the T-1389 data ports)
NOT_ENGINE = {
    "mia/orchestrator/*router*.py": "HTTP route modules (browser API, loopback calls to the tracker); the sandbox drives "
                                    "the services, never a route",
    "mia/orchestrator/ideas/desk_snapshot.py": "the Desk's HTTP view cache: build ages and viewer leases are serving time",
    "mia/orchestrator/adapters/*.py": "network market-data adapters (receipt stamps of HTTP answers); data reaches the "
                                      "sandbox through the T-1389 ports",
    "mia/orchestrator/providers.py": "network providers of the NIFTY pipeline (request latency, attempt stamps)",
    "mia/orchestrator/aiad_validation.py": "the AIAD side check over the network (deadline, latency); never in the sandbox",
    "mia/orchestrator/aiad_text.py": "AIAD text client over the network",
    "mia/orchestrator/side_stores.py": "side-store maintenance (migration chunk pacing and duration)",
    "mia/orchestrator/stage_timing.py": "per-request stage timers: measurement only, nothing is decided from them",
    "mia/orchestrator/supervisor.py": "T-1002: worker supervision (restart back-off, heartbeats, failure-streak timers "
                                      "for one Operations incident): process health only, nothing is decided from it; "
                                      "liquidity reports its quote batch through report_process, a no-op where no "
                                      "supervisor runs (a sandbox run)",
}

# (file, enclosing function, read) -> reason. Real time on purpose; nothing is decided from these.
ALLOWED = {
    ("mia/orchestrator/events.py", "_emit", "time.monotonic"):
        "telemetry throttle of the change bus (how often a market_observability event is emitted)",
}


def _excluded(rel: str) -> bool:
    return any(fnmatch.fnmatchcase(rel, pattern) for pattern in NOT_ENGINE)


def engine_files() -> list[str]:
    idx = index()
    by_module = {module_name(rel): rel for rel in idx.py if rel.startswith("mia/orchestrator/")}
    stack, seen = list(ENTRY_POINTS), set()
    while stack:
        rel = by_module.get(stack.pop())
        if rel is None or rel in seen:
            continue
        seen.add(rel)
        stack.extend(m for m in idx.py[rel].loads if m.startswith("orchestrator"))
    return sorted(rel for rel in seen if not _excluded(rel) and rel != CLOCK_MODULE)


def test_clock_seam_engine_path_reads_time_only_through_the_clock_module():
    idx = index()
    found = [(rel, func, read, line) for rel in engine_files() for line, read, func in idx.py[rel].clock_reads]
    bad = [f"{rel}:{line} {read} in {func}()" for rel, func, read, line in found if (rel, func, read) not in ALLOWED]
    assert not bad, ("the engine path reads the wall clock directly; use orchestrator.clock (clk.now / clk.today / "
                     "clk.monotonic / clk.epoch / clk.sleep) or add a reasoned ALLOWED entry:\n" + "\n".join(bad))
    used = {(rel, func, read) for rel, func, read, _ in found}
    stale = sorted(set(ALLOWED) - used)
    assert not stale, f"these allowed reads are gone; delete their entries (the list only shrinks): {stale}"


def test_clock_seam_engine_path_is_the_real_one():
    files = engine_files()
    for rel in ("mia/orchestrator/ideas/service.py", "mia/orchestrator/ideas/liquidity.py",
                "mia/orchestrator/ideas/store.py", "mia/orchestrator/ideas/monitor.py",
                "mia/orchestrator/alerts/service.py", "mia/orchestrator/inbox.py", "mia/orchestrator/ideas/staged.py",
                "mia/orchestrator/session.py", "mia/orchestrator/candles.py", "mia/orchestrator/storage.py"):
        assert rel in files, rel
    assert not [f for f in files if "router" in f.rsplit("/", 1)[-1]]
    for pattern in NOT_ENGINE:   # every exclusion still names a file (no dead reasons)
        assert any(fnmatch.fnmatchcase(rel, pattern) for rel in index().py), pattern
    assert index().py[CLOCK_MODULE].clock_reads, "the clock module itself is the one real reader"


def test_clock_seam_checker_catches_each_form():
    from .index import _clock_reads
    import ast
    cases = {
        "from datetime import datetime\ndatetime.now()": "datetime.datetime.now",
        "import datetime as dt\ndt.datetime.now()": "datetime.datetime.now",
        "from datetime import date\ndate.today()": "datetime.date.today",
        "import time\ntime.time()": "time.time",
        "import time as _t\ndef f():\n    return _t.monotonic()": "time.monotonic",
        "from time import monotonic\nx = monotonic()": "time.monotonic",
        "import time\nclock = time.monotonic": "time.monotonic",
        "import asyncio\nasync def f():\n    await asyncio.sleep(5)": "asyncio.sleep",
        "import asyncio\ndef f(sleep=asyncio.sleep):\n    pass": "asyncio.sleep",
        "import time\ntime.perf_counter()": "time.perf_counter",
        "from market_contracts.session_date import ist_today\nist_today()": "market_contracts.session_date.ist_today",
        "from orchestrator import ban_list\nban_list.ist_today()": "orchestrator.ban_list.ist_today",
    }
    for source, read in cases.items():
        assert [r[1] for r in _clock_reads(ast.parse(source))] == [read], source
    for source in ("import asyncio\nasync def f():\n    await asyncio.sleep(0)",
                   "from datetime import time\nx = time(9, 15)", "from orchestrator import clock as clk\nclk.now()",
                   "from datetime import datetime\ndatetime.fromisoformat('2026-10-22')",
                   "from market_contracts.session_date import ist_today\nist_today(now)"):
        assert not _clock_reads(ast.parse(source)), source
