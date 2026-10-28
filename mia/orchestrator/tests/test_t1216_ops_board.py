"""T-1216: GET /api/operations/board: 7-day same-hour baseline, DEGRADING flag, AI down, cache + single flight."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from orchestrator import ops_board
from orchestrator.operations import Operations
from orchestrator.storage import Repository

NOW = datetime(2026, 10, 22, 6, 30, tzinfo=timezone.utc)
STATUS = {"overall": "OK", "market_session": "OPEN", "market_open": True, "sources": {
    "workers": {"status": "OK", "workers": [{"name": "decide", "restarts": 2}]},
    "data": {"status": "OK", "market_trading": True, "latest_decision_age_seconds": 30.0,
             "providers": [{"source": "ZERODHA", "age_seconds": 4.0, "budget_seconds": 60.0, "stale": False}]},
    "watchdog": {"status": "OK", "observed_at": "2026-10-22T06:29:00+00:00", "age_seconds": 60.0},
    "incidents": {"status": "WARN", "count_today": 1, "needs_human_today": 0, "latest": []}}}


def summary_with(metrics):
    return lambda: {"request_metrics": metrics, "market_data_requests": {"families": {"quote": 12}}}


@pytest.fixture
def store(tmp_path):
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    with ops.store.connect() as conn:
        for day in range(1, 8):
            at = NOW - timedelta(days=day, minutes=30)
            for i in range(40):     # 40 requests per baseline hour, 100 ms, no 5xx
                for service in ("ORCHESTRATOR", "TRACKER"):
                    payload = {"data": {"duration_ms": 100, "status": 200}}
                    conn.execute("INSERT INTO operational_events VALUES (?,?,?,?,?)",
                                 (f"{service}-{day}-{i}", (at + timedelta(seconds=i)).isoformat(), service,
                                  "http_request", json.dumps(payload)))
        report = {"captured_at": (NOW - timedelta(minutes=1)).isoformat(), "services": [
            {"service": "ORCHESTRATOR", "status": "UP", "cpu_percent_one_core": 12.5,
             "runtime": {"pid": 2, "working_set_bytes": 1000}}]}
        earlier = {"captured_at": (NOW - timedelta(hours=2)).isoformat(),
                   "services": [{"service": "ORCHESTRATOR", "status": "UP", "runtime": {"pid": 1}}]}
        for r in (earlier, report):
            conn.execute("INSERT INTO operational_reports VALUES (?,?)", (r["captured_at"], json.dumps(r)))
    return ops.store


def make_board(store, metrics, http_get, clock=None, token="aiad_secret_token"):
    clock = clock or [0.0]
    async def status_get():
        return STATUS
    return ops_board.OpsBoard(status_get=status_get, summary=summary_with(metrics), store=store,
                              aiad_cfg=lambda: ("http://ai:8766", token),
                              http_get=http_get, ttl=10.0, monotonic=lambda: clock[0], now=lambda: NOW)


async def ai_down(url, headers, timeout):
    raise httpx.ConnectError("refused")


def card(board, cid):
    return next(c for c in board["cards"] if c["id"] == cid)


def test_baseline_is_the_same_hour_over_seven_days(store):
    with store.connect() as conn:
        base = ops_board.baseline(conn, NOW)
    assert base["ORCHESTRATOR"] == {"sample_size": 280, "p95_ms": 100.0, "rate_5xx": 0.0}


def test_sparkline_has_24_hourly_points_with_the_last_hours_traffic(store):
    with store.connect() as conn:
        for i, ms in enumerate((100, 300)):
            conn.execute("INSERT INTO operational_events VALUES (?,?,?,?,?)",
                         (f"recent-{i}", (NOW - timedelta(minutes=10)).isoformat(), "SERVER", "http_request",
                          json.dumps({"data": {"duration_ms": ms, "status": 500 if i else 200}})))
        points = ops_board.sparklines(conn, NOW)["SERVER"]
    assert len(points) == 24 and points[-1] == {"hour": "2026-10-22T06", "requests": 2, "errors_5xx": 1,
                                                "mean_ms": 200.0}
    assert all(p["requests"] == 0 and p["mean_ms"] is None for p in points[:-1])


@pytest.mark.asyncio
async def test_degrading_flags_only_when_last_hour_exceeds_1_5x_the_baseline(store):
    metrics = {"ORCHESTRATOR": {"sample_size": 40, "errors": 0, "p50_ms": 90, "p95_ms": 160},   # 1.6x -> DEGRADING
               "TRACKER": {"sample_size": 40, "errors": 0, "p50_ms": 90, "p95_ms": 140},        # 1.4x -> fine
               "SERVER": {"sample_size": 5, "errors": 5, "p50_ms": 9000, "p95_ms": 9000}}       # too few to judge
    board = await make_board(store, metrics, ai_down).get()
    orch, tracker, server = card(board, "decisions"), card(board, "trades"), card(board, "server")
    assert orch["degrading"] and orch["degrading_reasons"][0].startswith("slow: p95 0.16 s vs usual 0.")   # T-1533: 2 s.f.
    assert "ms" not in orch["degrading_reasons"][0]
    assert not tracker["degrading"] and tracker["baseline_comparable"]
    assert not server["degrading"] and not server["baseline_comparable"]
    assert board["header"]["degrading"] == ["decisions"]
    assert orch["cpu_percent"] == 12.5 and orch["rss_bytes"] == 1000
    assert orch["restarts_24h"] == 1 + 2          # one pid change + two supervised worker restarts
    assert orch["throughput_per_min"] == round(40 / 60, 2)
    assert len(orch["sparkline"]) == 24 and all(v is None for v in orch["sparkline"])   # no traffic in the last 24 h
    assert [c["id"] for c in board["cards"]] == ["decisions", "live-signals", "market-data", "server", "trades",
                                                 "jobs", "ai", "web"]
    assert board["thresholds"]["degrading_ratio"] == 1.5 and board["header"]["kite_usage"]["families"]["quote"] == 12


@pytest.mark.parametrize("ms,text", [(3990.42, "4.0 s"), (100.868, "0.10 s"), (160, "0.16 s"), (12_345, "12 s"),
                                     (999, "1.0 s"), (99_900, "100 s"), (250_000, "250 s")])
def test_latency_reads_in_seconds_to_two_significant_figures(ms, text):
    from orchestrator.ops_board import _seconds_2sf
    assert _seconds_2sf(ms) == text


@pytest.mark.asyncio
async def test_error_rate_and_freshness_over_budget_also_flag(store, monkeypatch):
    metrics = {"TRACKER": {"sample_size": 40, "errors": 2, "p50_ms": 90, "p95_ms": 100}}   # 5 % vs floor 1 %
    stale = json.loads(json.dumps(STATUS))
    stale["sources"]["data"]["latest_decision_age_seconds"] = 900.0
    b = make_board(store, metrics, ai_down)
    async def status_get():
        return stale
    b.status_get = status_get
    board = await b.get()
    assert card(board, "trades")["degrading"] and "5xx rate" in card(board, "trades")["degrading_reasons"][0]
    assert card(board, "decisions")["degrading"] and card(board, "decisions")["freshness"]["over_budget"]


@pytest.mark.asyncio
async def test_ai_down_is_unavailable_never_an_error_and_never_leaks_the_token(store):
    board = await make_board(store, {}, ai_down).get()
    assert board["ai"]["state"] == "UNAVAILABLE" and board["ai"]["message"] == ops_board.AI_OFF_MESSAGE
    assert "helped" not in board["ai"]   # T-2142: the server's in-memory usage read is retired
    assert card(board, "ai")["health"] == "UNAVAILABLE"
    assert "aiad_secret_token" not in json.dumps(board)


@pytest.mark.asyncio
async def test_a_hanging_ai_does_not_slow_the_board(store, monkeypatch):
    monkeypatch.setattr(ops_board, "AI_TIMEOUT_SECONDS", 0.05)
    async def hang(url, headers, timeout):
        await asyncio.sleep(30)
    started = asyncio.get_running_loop().time()
    board = await make_board(store, {}, hang).get()
    assert asyncio.get_running_loop().time() - started < 2.0
    assert board["ai"]["state"] == "UNAVAILABLE" and "did not answer" in board["ai"]["reason"]


@pytest.mark.asyncio
async def test_a_slow_but_running_ai_is_not_called_off_or_unreachable(store):
    """T-1276, live 22 Oct: a healthy ai container whose summary took longer than 1.5 s read 'AI is off (on demand)
    Reason: AIAD unreachable: ReadTimeout'. A read timeout means AIAD accepted the connection: running, slow."""
    async def slow(url, headers, timeout):
        raise httpx.ReadTimeout("slow", request=httpx.Request("GET", url))
    board = await make_board(store, {}, slow).get()
    assert board["ai"]["state"] == "UNAVAILABLE"
    assert "unreachable" not in board["ai"]["reason"] and "did not answer" in board["ai"]["reason"]
    assert board["ai"]["message"] == ops_board.AI_SLOW_MESSAGE and card(board, "ai")["message"] == ops_board.AI_SLOW_MESSAGE
    assert ops_board.AI_TIMEOUT_SECONDS >= 5.0   # the summary probes CPU, nvidia-smi and Ollama: 1.5 s cut it off


@pytest.mark.asyncio
async def test_ai_down_on_an_always_host_does_not_say_on_demand(store, monkeypatch):
    monkeypatch.setenv("MARKETMIND_AI_MODE", "always")
    board = await make_board(store, {}, ai_down).get()
    assert board["ai"]["message"] == ops_board.AI_DOWN_ALWAYS_MESSAGE and "on demand" not in board["ai"]["message"]
    assert board["ai"]["ai_mode"] == "always"


@pytest.mark.asyncio
async def test_an_expired_ai_read_is_served_while_one_background_read_refreshes(store):
    """T-1276: the longer AI limit must not slow later boards: past the AI cache the old value is served at once."""
    clock = [0.0]
    gate = asyncio.Event()
    calls = []
    async def ai(url, headers, timeout):
        calls.append(url)
        if len([u for u in calls if u.endswith("/v1/operations/summary")]) > 1:
            await gate.wait()
        raise httpx.ConnectError("refused")
    board = make_board(store, {}, ai, clock=clock)
    await board.get()
    clock[0] = ops_board.AI_CACHE_SECONDS + 1
    started = asyncio.get_running_loop().time()
    again = await board.get()
    assert asyncio.get_running_loop().time() - started < 1.0 and again["ai"]["state"] == "UNAVAILABLE"
    await board.board._refresh   # T-1678: the expired board itself is rebuilt in the background; let it finish
    await board.get()
    clock[0] += 11
    await board.get()
    await board.board._refresh
    assert len([u for u in calls if u.endswith("/v1/operations/summary")]) == 2   # one refresh in flight, not one per board
    gate.set()
    await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_ai_up_fills_the_section_from_aiads_own_7_day_record(store):
    """T-2142 (owner 29 Oct): 'What it does' came from the server's in-memory usage, empty after every server restart
    (live 29 Oct: by_task [] while AIAD recorded 1,929 requests in 7 days). The board reads only AIAD's summary."""
    seen = []
    async def up(url, headers, timeout):
        seen.append(url)
        return 200, {"runtime": {"state": "READY", "loaded": ["qwen3:8b"], "gpus": []}, "queue": {"queued": 1},
                     "latency": {"p50_seconds": 2.0, "p95_seconds": 8.0},
                     "errors": {"requests": 10, "error_rate": 0.1}, "usefulness": {}, "knowledge": {},
                     "requests": {"window_days": 7, "by_task": [{"task": "market/answer_question", "count": 3,
                                                                 "by_status": {"ok": 2, "error": 1}}]}, "jobs": []}
    board = await make_board(store, {}, up).get()
    assert board["ai"]["state"] == "OK" and board["ai"]["runtime"]["loaded"] == ["qwen3:8b"]
    assert card(board, "ai")["health"] == "OK" and card(board, "ai")["p95_ms"] == 8000.0
    assert board["ai"]["requests"]["by_task"][0]["task"] == "market/answer_question"
    assert "helped" not in board["ai"] and seen == ["http://ai:8766/v1/operations/summary"]
    assert "retrieval" in board["ai"]   # T-2143: the library use AIAD reports reaches the AI page
    assert "aiad_secret_token" not in json.dumps(board)


@pytest.mark.asyncio
async def test_cache_and_single_flight(store):
    clock = [0.0]
    calls = []
    async def counted(url, headers, timeout):
        calls.append(url)
        raise httpx.ConnectError("refused")
    board = make_board(store, {}, counted, clock=clock)
    results = await asyncio.gather(*(board.get() for _ in range(5)))
    assert board.computations == 1 and len({r["computed_at"] for r in results}) == 1
    clock[0] = 5.0
    await board.get()
    assert board.computations == 1                  # inside the 10 s TTL
    clock[0] = 11.0
    stale = await board.get()                       # T-1678: the expired board at once, one refresh behind it
    assert stale["refreshing"] is True and stale["computed_at"] == results[0]["computed_at"]
    await board.board._refresh
    assert board.computations == 2
    assert len(calls) == 1                          # AI result cached for AI_CACHE_SECONDS (30 s): one read


@pytest.mark.asyncio
async def test_t1678_an_expired_board_never_waits_for_its_recompute(store):
    """T-1678 (live 24 Oct: GET /api/operations/board 0.36-2 s). Root cause: the System page polls every 15 s and the
    board cache is 10 s, so every poll found the board expired and waited for a full recompute (status model, summary,
    probe, history, jobs). Old code: the read after the TTL awaited _compute. Now only the very first read waits; an
    expired board is served at once, marked refreshing, while ONE background compute replaces it."""
    clock = [0.0]
    gate = asyncio.Event()
    reads = []

    async def status_get():   # every status read after the first waits: a slow recompute
        reads.append(1)
        if len(reads) > 1:
            await gate.wait()
        return STATUS
    board = ops_board.OpsBoard(status_get=status_get, summary=summary_with({}), store=store,
                               aiad_cfg=lambda: ("http://ai:8766", "t"),
                               http_get=ai_down, ttl=10.0, monotonic=lambda: clock[0], now=lambda: NOW)
    first = await board.get()
    clock[0] = 11.0
    served = await asyncio.wait_for(asyncio.gather(*(board.get() for _ in range(3))), timeout=1.0)
    assert all(b["refreshing"] is True and b["computed_at"] == first["computed_at"] for b in served)
    assert served[0]["cache_age_seconds"] == 11.0
    gate.set()
    await board.board._refresh
    assert board.computations == 2                  # one background compute for the three reads
    fresh = await board.get()
    assert fresh["refreshing"] is False and fresh["cache_age_seconds"] == 0.0


def test_t1333_a_docker_restart_is_counted_though_the_pid_stays_1(tmp_path):
    """T-1333 (live 22 Oct): in Docker every service is pid 1, so the old pid-change rule never saw the decisions
    watchdog restart at 14:52 ('Restarts 0'). A restart resets the process's cpu_seconds: that drop is counted."""
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    with ops.store.connect() as conn:
        for minutes, cpu in ((90, 400.0), (60, 950.0), (30, 12.0), (5, 80.0)):   # restarted between -60 and -30
            r = {"captured_at": (NOW - timedelta(minutes=minutes)).isoformat(),
                 "services": [{"service": "ORCHESTRATOR", "status": "UP", "runtime": {"pid": 1, "cpu_seconds": cpu}},
                              {"service": "TRACKER", "status": "UP", "runtime": {"pid": 1, "cpu_seconds": 10.0 + minutes * -0.1}}]}
            conn.execute("INSERT INTO operational_reports VALUES (?,?)", (r["captured_at"], json.dumps(r)))
    with ops.store.connect() as conn:
        counts = ops_board.restarts(conn, NOW)
    assert counts == {"ORCHESTRATOR": 1, "TRACKER": 0}


def test_t1333_history_sorts_in_memory_not_in_temp_files(store, monkeypatch):
    """T-1333 (live 22 Oct): the container's root filesystem is read-only, SQLite's temp files failed ('database or
    disk is full') and the whole history was empty. history() keeps temp b-trees in memory."""
    seen = {}
    real = store.connect

    def connect():
        ctx = real()

        class Wrap:
            def __enter__(self):
                seen["conn"] = ctx.__enter__()
                return seen["conn"]

            def __exit__(self, *a):
                seen["temp_store"] = seen["conn"].execute("PRAGMA temp_store").fetchone()[0]
                return ctx.__exit__(*a)
        return Wrap()
    monkeypatch.setattr(store, "connect", connect)
    out = ops_board.history(store, NOW)
    assert seen["temp_store"] == 2 and "sparklines" in out and "restarts" in out


def test_live_23_oct_a_stack_restart_is_not_the_service_restarting(tmp_path):
    """Live 23 Oct: System said trades restarted 13 times in 24 h; all 13 were the whole stack restarting together
    (deploys, a rollback, Docker restarts), with RestartCount 0 and no OOM. A restart that the same probe report shows
    for two or more services is a stack restart, counted apart; a service restarting alone is still its own."""
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    cpu = {  # minutes ago -> (ORCHESTRATOR, TRACKER, SERVER) cpu_seconds
        120: (500.0, 90.0, 300.0), 100: (3.0, 2.0, 4.0),        # deploy: all three restart together
        80: (40.0, 20.0, 30.0), 60: (2.0, 25.0, 35.0),          # the decisions worker restarts alone
        40: (10.0, 1.0, 1.5), 20: (20.0, 5.0, 6.0)}              # Docker restarts trades + server together
    with ops.store.connect() as conn:
        for minutes, values in cpu.items():
            r = {"captured_at": (NOW - timedelta(minutes=minutes)).isoformat(),
                 "services": [{"service": name, "status": "UP", "runtime": {"pid": 1, "cpu_seconds": value}}
                              for name, value in zip(("ORCHESTRATOR", "TRACKER", "SERVER"), values)]}
            conn.execute("INSERT INTO operational_reports VALUES (?,?)", (r["captured_at"], json.dumps(r)))
    with ops.store.connect() as conn:
        own, stack = ops_board.restart_history(conn, NOW)
        assert ops_board.restarts(conn, NOW) == own
    assert own == {"ORCHESTRATOR": 1, "TRACKER": 0, "SERVER": 0}
    assert stack == {"ORCHESTRATOR": 1, "TRACKER": 2, "SERVER": 2}
    out = ops_board.history(ops.store, NOW)
    assert out["restarts"]["TRACKER"] == 0 and out["stack_restarts"]["TRACKER"] == 2


def test_live_24_oct_a_service_that_starts_one_report_late_is_still_the_stack_restart(tmp_path):
    """Live 24 Oct (ops board 'trades restarts 9'): 8 of the 9 were deploys. trades starts after decisions is healthy,
    so the probe report that saw decisions and server restart saw trades UNAVAILABLE (no runtime), and the next report
    ~60 s later showed trades' restart alone: it was counted as trades' own. Restart reports less than
    STACK_RESTART_WINDOW_S apart are one event. Fails on the old per-report rule (own TRACKER 2)."""
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    reports = [  # (seconds ago, {service: cpu_seconds, or None = UNAVAILABLE without a runtime})
        (3600, {"ORCHESTRATOR": 500.0, "TRACKER": 90.0, "SERVER": 300.0}),
        (3000, {"ORCHESTRATOR": 2.0, "TRACKER": None, "SERVER": 3.0}),      # deploy: trades not up yet
        (2940, {"ORCHESTRATOR": 4.0, "TRACKER": 1.0, "SERVER": 5.0}),       # 60 s later: trades' restart alone
        (1200, {"ORCHESTRATOR": 40.0, "TRACKER": 0.5, "SERVER": 30.0})]     # trades alone, 29 min later: its own
    with ops.store.connect() as conn:
        for seconds, values in reports:
            r = {"captured_at": (NOW - timedelta(seconds=seconds)).isoformat(),
                 "services": [{"service": name, "status": "UP" if value is not None else "UNAVAILABLE",
                               **({"runtime": {"pid": 1, "cpu_seconds": value}} if value is not None else {})}
                              for name, value in values.items()]}
            conn.execute("INSERT INTO operational_reports VALUES (?,?)", (r["captured_at"], json.dumps(r)))
    with ops.store.connect() as conn:
        own, stack = ops_board.restart_history(conn, NOW)
    assert own == {"ORCHESTRATOR": 0, "TRACKER": 1, "SERVER": 0}
    assert stack == {"ORCHESTRATOR": 1, "TRACKER": 1, "SERVER": 1}
