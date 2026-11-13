"""T-3020: the broker's start-up warm reads (the runner is shared/startup_warm.py, the same one ideas and trades use).

Live 5 Nov 2026 (11 broker restarts): reads in the 5 minutes after a restart p95 0.81 s against 0.15 s the rest of the
day. Every broker handler imports its service module on its first call, and the first page reads after a start built
their answers cold: the NSE index catalogue and the NIFTY 50 member list (dashboard_market's kept answers), the ticker
universe, the session checks, the stored trade journal and the news list (news_reader's kept answer of the AI news
library). Perf probe 5-6 Nov, the probe right after a restart: dashboard indices / members 359-363 ms (18-19 ms p50),
tickers/universe 713 ms (32 ms p50), news 336-472 ms.

Each read is exactly what a page asks for (same query, so the same kept answer; core/web/lib/api-client.js and the
Dashboard / News pages), through the front door's broker prefix removed (the broker's routes are domain-rooted,
core/web/lib/front-door-routes.json). Only reads that make no Kite account call: holdings, positions, live prices,
quotes and candles are left to the first page read (a GET never writes; Kite is read-only either way)."""
from __future__ import annotations

NEWS = "window_hours={hours}&region=ALL&large_only=false&include_us_macro=true&min_sources=1&offset=0&limit={limit}&refresh=false"
BROKER_READS: tuple[tuple[str, str], ...] = (
    ("session_today", "/session/today"),                       # every page's header
    ("tickers", "/tickers/universe"),                          # Chart and Market insight
    ("indices", "/kite/dashboard/indices"),                    # Dashboard
    ("members", "/kite/dashboard/members?symbol=NIFTY%2050"),  # Dashboard (its default index)
    ("trade_journal", "/kite/trade-journal"),                  # Chart (stored fills; never calls Kite, T-1770)
    ("news_dashboard", "/news?" + NEWS.format(hours=24, limit=20)),
    ("news_page", "/news?" + NEWS.format(hours=72, limit=60)),
    # T-3292: the News page's first read, its India tab (core/web/components/ai/news, lib/api-client.js getMarketNews:
    # region IN, no US macro, two pages in one read, T-3268); the probe timed it 0.6-0.9 s right after a restart
    ("news_india", "/news?window_hours=72&region=IN&large_only=false&include_us_macro=false&min_sources=1&offset=0"
                   "&limit=120&refresh=false"),
)
# T-3508: readiness needs the header's session checks and the stored journal (the broker's own files) to SUCCEED; the
# catalogue, NSE index and AI news reads lean on outside sources, so one that fails is reported degraded, never a hold.
OPTIONAL_READS: frozenset[str] = frozenset({"tickers", "indices", "members", "news_dashboard", "news_page",
                                            "news_india"})
