"""T-2198: build the Desk's reads once at start-up, off the request path, before /health/ready says ready.

Live 29 Oct 2026 (after the 09:14, 09:32 and 09:49 decisions restarts): the first minutes after every restart were slow
(Observed signals 1.5 s, Premarket plan 1.6 s, Acks 1.2 s, Inbox 1.4 s, the Desk page 4.0 s with Watch 2.9 s), then it
decayed. The first page loads built every list cold: imports inside the handlers, config loads, the kept-contract
memory, the instrument catalogue, and the list caches themselves were empty. T-1963 (ReadFlights) shares one build
between identical concurrent reads, but that first build still ran while a browser waited.

Now the service, once its loops are spawned, sends itself ONE GET of each read a Desk / Dashboard page load makes
(DESK_READS: the Desk's own source list, core/web/lib/desk-logic/desk-sources.js SOURCES; a test keeps the two agreed)
and of the slow first read of another page (PAGE_READS, T-2361 / T-3273: the Backtest page's prepared Families and Research rules tabs),
in process through its own ASGI app (no network, no port, the same handlers, caches and ReadFlights as a browser read).
A browser read that arrives meanwhile joins the build in flight (ReadFlights); one that arrives after it is served
from what the warm build left: the kept Ideas and Inbox list bodies (read_flights.KeptAnswers in ideas/router.py; the
request log names a warm read by its x-request-id startup-warm-<name>).

/health/ready reports `warm` false until every warm read has answered, or until the bound (Settings
startup_warm_seconds, ORCHESTRATOR_STARTUP_WARM_SECONDS, default 20 s) has passed since the warm started: a slow or
failing source never holds start-up. A failed read is recorded and never retried here (the next browser read builds
it as before). The reads are GETs (a GET never writes, T-442) and run at any hour: off-market each read serves its
last good data as it would for a browser (shared.session rules inside the reads themselves), so the warm needs no
clock rule of its own. STARTUP_WARM_ENABLED=false switches it off (unit tests: ideas/tests/conftest.py).
T-3020: the warm pass itself (StartupWarm, the in-process getter, the bound, the log line) is the one shared runner
shared/startup_warm.py, used by broker and trades too; this module names the ideas reads only, and /health/live answers
503 while the pass runs inside its bound, so Docker reports ideas healthy (and starts trades and web) after it."""
from __future__ import annotations

# (name, path): the Desk / Dashboard page load's reads, exactly as the Desk asks for them (same query, so the same
# cache key). T-2985 (ideas restart p95 4.7 s; slow list 5 Nov: alerts/history p95 1.5 s, risk-budget 0.6 s): the alert
# history is warmed too. Its loader adds today's IST date (?date=); without one the route answers today's IST day
# (alert_history.parse_day), the same day, so the warm makes the day's first sync from the alert service.
DESK_READS: tuple[tuple[str, str], ...] = (
    ("monitor", "/api/ideas/monitor?mode=live&view=desk"),
    ("ideas", "/api/ideas/list?mode=live&limit=400&session=latest&carry=true"),
    ("history", "/api/ideas/inbox?mode=live&limit=200&view=history"),
    ("watch", "/api/ideas/desk/watch"),
    ("observed", "/api/ideas/observed-signals"),
    ("plan", "/api/ideas/premarket-plan"),
    ("acks", "/api/ideas/alerts/acks"),
    ("outcomes", "/api/ideas/session-outcomes"),
    ("picks", "/api/ideas/picks"),
    # slow list 31 Oct (browser p95 1.4 s, 11-58 ms warm): the Desk's config read was the one Desk source left cold,
    # its first read after a start loading the params, risk and guardrail config and the risk budget on the request path
    ("config", "/api/ideas/list/config"),
    ("alert_history", "/api/ideas/alerts/history"),
    ("budget", "/api/ideas/risk-budget"),
)
# T-2361 (perf probe 30 Oct 06:01: /backtesting settled 4.1 s; backtest/families 3.5-8.3 s on the first read after a
# start, 23 ms kept): other pages' slow first reads, exactly as their client asks (core/web/lib/api-client.js). The
# night rest stops the stack after the after-close chain, so every morning start, deploy and restart begins cold: the
# warm here is the one place that covers all of them.
PAGE_READS: tuple[tuple[str, str], ...] = (
    # T-3273: the Backtest page's prepared tabs (their first build: the kept backtest answer, the register, the stages)
    ("backtest_families", "/api/ideas/backtest/view/families"),
    ("backtest_research", "/api/ideas/backtest/view/research-rules"),
    # T-2510 (perf probe 31 Oct: /system's batch-health 522-583 ms only in the probes right after a deploy, 74-154 ms
    # warm): its first read after a start paid the cold minute-archive scan (head + tail of ~220 files on the
    # Windows-backed volume, kept by file stat afterwards), the calendar and the jobs imports
    ("batch_health", "/api/ideas/batch-health"),
)
# T-2584 (slow list 31 Oct: /dashboard settled 3.4 s at 09:31:38 UTC, its /api/shell/health read 3.0 s, 8 min after the
# 09:16 restart's start window closed; 20-200 ms on every later read): every page's header strip reads the operations
# board through the web server (core/web/app/api/shell/health/route.js). The board is served stale-while-revalidate
# (ops_board._Timed), so only its first read after a start waits for a full compute (status model, 7-day history,
# AI summary up to OPS_BOARD_AI_TIMEOUT_SECONDS); with no page open in the start window that first read landed on a
# browser outside it. The warm builds it, exactly as the web server asks.
SHELL_READS: tuple[tuple[str, str], ...] = (
    ("ops_board", "/api/ideas/operations/board"),
)
# T-2891 (live 6 Nov 10:00: the first Day review read of 2026-11-05 took 6.23 s): its default read is the last completed
# session, built here and kept on disk (day_review.keep_body), so the owner's first read in session is one row. Last in
# the pass: this build is the slowest, and a read past the bound keeps running without holding the start.
REVIEW_READS: tuple[tuple[str, str], ...] = (
    ("day_review", "/api/ideas/day-review"),
)
WARM_READS: tuple[tuple[str, str], ...] = DESK_READS + PAGE_READS + SHELL_READS + REVIEW_READS
