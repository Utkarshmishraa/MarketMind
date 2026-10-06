# W5 — Personal analytics: data sources verification (D-010 / T-353)

Date: 6 Oct 2026, ~18:00 IST. Author: design/verification agent (Claude, read-only on code). Scope: Kite MCP vs
Kite Connect REST vs Console reports for the Personal trades analytics page. No Kite calls, logins, `.env` reads or
production DB reads were made. Every web fact below carries its source and the date it was opened (6 Oct 2026).

## 1. Kite MCP — verified facts

| Fact | Finding | Source (opened 6 Oct 2026) |
|---|---|---|
| What it is | Zerodha's Model Context Protocol server exposing Kite Connect to AI assistants (Claude Desktop, Cursor, VS Code, Windsurf). Announced 20 May 2025; free. | https://zerodha.com/z-connect/featured/connect-your-zerodha-account-to-ai-assistants-with-kite-mcp ; https://zerodha.com/products/mcp/ (search hit, not opened: UNVERIFIED) |
| Hosting | Hosted at `https://mcp.kite.trade/mcp` (streamable HTTP, recommended) and `/sse` (SSE). Open source, self-hostable (Go ≥ 1.21) with your own Kite Connect API key + secret. | https://github.com/zerodha/kite-mcp-server (README) |
| Auth | Per-session login: a `login` tool returns a Kite authorisation link; user completes Kite login + 2FA in the browser; "credentials never pass through Claude". Self-hosted: `KITE_API_KEY`/`KITE_API_SECRET`. Session lifetime = Kite access-token lifetime (daily expiry per Kite Connect; token-expiry detail not re-opened today: UNVERIFIED). | z-connect post above; README |
| Tool list (README) | `login`; market data `get_quotes`, `get_ltp`, `get_ohlc`, `get_historical_data`, `search_instruments`; account `get_profile`, `get_margins`, `get_holdings`, `get_positions`, `get_mf_holdings`; orders `get_orders`, `get_trades`, `get_order_history`, `get_order_trades`, **`place_order`, `modify_order`, `cancel_order`**; GTT `get_gtts`, **`place_gtt_order`, `modify_gtt_order`, `delete_gtt_order`** | README |
| Read-only vs order-placing | Order-placing/mutating (must be impossible for MIA): `place_order`, `modify_order`, `cancel_order`, `place_gtt_order`, `modify_gtt_order`, `delete_gtt_order`, and `login` (session-initiating, not data). Read-only: every `get_*` and `search_instruments`. The tool list may grow in newer releases (e.g. MF orders, alerts): the README fetch may not be exhaustive, so code must deny by default. | README |
| Hosted restrictions | README: hosted version "excludes potentially destructive trading operations"; self-host can set `EXCLUDED_TOOLS`. The May 2025 post says operations are read-only "except for GTT orders". These two statements differ on GTT: treat GTT writes as possibly reachable. | README; z-connect post |
| Coverage gap stated by Zerodha | The May 2025 post lists "historical trade data, portfolio data" among features "currently unavailable". | z-connect post |
| History limit | Kite Connect orders/trades are current-day only: "the order book is transient as it only lives for a day in the system". MCP wraps the same API, so MCP has the same limit. Positions: `day` and `net` (net includes carried overnight quantity). Holdings: current snapshot only, no tradebook history. | https://kite.trade/docs/connect/v3/orders/ ; positions/holdings per Kite docs (portfolio page not re-opened: UNVERIFIED wording) |
| Rate limits | Kite Connect: quote 1 req/s; historical 3 req/s; order placement 10 req/s; all other endpoints 10 req/s; 5000 orders/day. MCP publishes no own limits (README silent): assume Kite's apply plus hosted-server limits (UNVERIFIED). | https://kite.trade/docs/connect/v3/exceptions/ |
| Personal-use terms | Kite Connect personal APIs are free (z-connect states MCP has no additional charge "similar to Kite Connect APIs which are now free"). Formal ToS for MCP not opened: UNVERIFIED. | z-connect post |

### Does MCP give anything beyond REST?
No data beyond Kite Connect REST. It is a wrapper designed for an LLM client: JSON-RPC over SSE/HTTP, per-session browser
login, text content blocks. Every analytics input (trades, orders, positions, holdings, historical candles) is already
reachable through Athena's held Kite session at the same depth (current day only for orders/trades).

## 2. MCP inventory in the repo (step 1, read-only; `grep -ri mcp` over mia/ and docs/, node_modules/.next excluded)

295 hits in 30 files. Everything MCP-related, with the tool names actually called:

| File | What it does | MCP tool names called | Read / order |
|---|---|---|---|
| `mia/athena/app/ai/src/services/mcp_sse_client.py` | Hand-written MCP client, **SSE transport, protocol 2024-11-05**, one tool call per connection. R-004 hardening: host allowlist check before connect and on the server-sent message endpoint, `follow_redirects=False`, `_TRANSPORT` test seam. Sends `Authorization: token <ZERODHA_API_KEY>:<ZERODHA_ACCESS_TOKEN>` + `X-Kite-Version: 3` on the SSE GET. | any (generic `call_tool(url, tool_name, args)`) | **no tool-name check** |
| `.../services/broker_config_service.py` | Per-account `mcpServer`; defaults `zerodha → https://mcp.kite.trade/sse`, `groww → groww-mcp-server`; `_ALLOWED_MCP_HOSTS={"mcp.kite.trade"}` + env `MIA_MCP_ALLOWED_HOSTS`; `mcp_url_problem` (https only, no userinfo, no IP literal, host allowlist), `validate_mcp_server`, `mark_config_invalid`, `get_active_mcp_server` | — | — |
| `.../controllers/broker_controller.py` (:83, :122) + `dto/broker_dto.py` | Account add/update with `mcpServer` (422 on invalid); a fallback account literal `mcpServer: "kite-mcp-server"` | — | — |
| `.../services/holdings_sync_service.py` | `sync_holdings`: Kite REST `/portfolio/holdings` **first**; MCP `get_holdings` only if REST fails; `_call_mcp` = SSE client for URLs, else `subprocess.run(["mcp","call",server,tool,args])` (legacy local CLI). `import_holdings` = manual paste (Settings "Manual Holdings Import"), `mcpServer: "manual-import"` | `get_holdings` | read |
| `.../services/candle_sync.py` (:186-235, :350) | Daily candles: REST first, then SSE MCP, then local CLI (`KITE_MCP_SERVER`, default `kite-mcp-server`) | `get_historical_data` | read |
| `.../services/market_state_service.py:5`, `live_prices_service.py:248` | Comments only ("REST/WebSocket/MCP") | — | — |
| `mia/orchestrator/engine.py:105` | Treats upstream label `"MCP"` as a Kite source for provenance | — | — |
| `mia/athena/app/client/lib/api-client.js:636` `syncHoldingsFromMcp` (→ `POST /zerodha/holdings/sync`, i.e. REST-first, not MCP-only) | UI sync button | — | — |
| `mia/athena/app/client/app/settings/page.jsx` (66 hits) | Broker Connections: per-account MCP address editor (default hint `https://mcp.kite.trade/sse`, Groww `groww-mcp-server`), "How to connect MCP" help, "via MCP" source label, Manual Holdings Import | — | — |
| `mia/athena/app/client/app/api/broker/active/route.js:9` | Placeholder account `mcpServer: 'kite-mcp-server'` | — | — |
| Tests: `tests/test_mcp_credential_allowlist.py` (R-004: off-list host refused, no credentials sent, env extension, redirect not followed), `tests/test_holdings_sync_kite_only.py` (asserts MCP not called when REST works) | — | `get_holdings` | read |
| Deps: `requirements.txt` `mcp>=1.27,<2`; `runtime.lock.txt` `mcp==1.30.0` | **No `import mcp` / `from mcp` anywhere**: dead dependency (the client is hand-written) | — | — |
| Docs: `athena/README.md:277` `KITE_MCP_SERVER`; `Dependency_Architecture.md:24`; `docs/audit/2026-10/W3-R-security.md` R-004 (CRITICAL, fixed by the host allowlist) + alternative "drop the legacy local-CLI fallback"; `docs/reviews/2026-10/07-product-pmo.md:190` item 49 (`mcp_sse_client` listed among AI-era services to audit/remove); `tools/R/repro_kite_token_exfil.py` | — | — |

**Order-placing tools called anywhere in the repo: none** (`place_order|modify_order|cancel_order|*_gtt_order` grep:
zero hits in MCP code). Tool names ever called: `get_holdings`, `get_historical_data` (both read-only).

**Was MCP ever used live?** Probably not successfully; legacy. Evidence: (a) both callers try Kite REST first, MCP is only
a fallback; (b) the hosted server authenticates through its own per-session `login` tool + browser 2FA, not a Kite
REST `token key:access_token` header, so the client's auth model does not match hosted Kite MCP; (c) the hosted
server recommends `/mcp` (streamable HTTP), the client speaks the older SSE transport; (d) the `mcp call <server>
<tool>` CLI used by the local fallback is not a command of the Python `mcp` package as far as known (UNVERIFIED); (e)
the holdings error text tells the user MCP needs "an active Kite session in VS Code". No runtime logs were read, so
"never used live" is UNVERIFIED; a grep of Operations logs for `source":"mcp"` would settle it.

Findings:
- F-W5-1 (HIGH, safety): `call_tool` has a **host** allowlist but **no tool-name allowlist**; any tool name,
  including `place_order`, would be forwarded. Add a frozen deny-by-default read-only tool allowlist inside
  `call_tool` (checked before any network I/O) before any new MCP use.
- F-W5-2 (MEDIUM): the client attaches the Kite REST api_key:access_token to the MCP host. Hosted MCP does not use it;
  stop sending it (or send only for an operator-configured self-hosted server).
- F-W5-3 (LOW): local CLI `subprocess` fallback in `holdings_sync_service._call_mcp` and `candle_sync` (:218) is
  unverifiable and was already proposed for removal in R-004 alternatives: delete.
- F-W5-4 (LOW): `mcp` package pinned but never imported: drop or actually use it (see recommendation).

## 2b. Other current repo state (read-only inspection, MarketMind checkout)

- Athena `trade_journal.py`: worker polls `GET https://api.kite.trade/trades` every 60 s and `INSERT OR IGNORE`s
  each fill into `broker_fills(account=sha256(user_id), trade_id, session_date, payload)`; notes in
  `broker_trade_notes`; daily report hash in `broker_trade_reports`. Matching is same-day FIFO
  (`closed_pairs`, `same-day-fifo-v1`); costs not computed (`costs_verified: False`); overnight basis not
  reconstructed. History therefore exists only from the day capture started, and only for days Athena was running
  with a valid token. A day Athena missed is a permanent gap unless imported from Console.
- Trade Tracker `personal_trades.py`: `personal_positions` legs (fills basis, FIFO, `leg_no`, `levels_at_entry`,
  `r_multiple` from the MIA rule stop at entry), `personal_events`; `GET /api/tracker/personal/trades?from&to`
  already returns gross/net (net only for bought options via `config/costs.yaml`), R, hold minutes, outcome.
  No orders, no rejected/cancelled orders, no charges for non-option or sold-option legs.

## 3. Console reports (back-history)

- Tradebook: Console → Reports → Tradebook → segment + date range → Download XLSX or CSV; "can only be downloaded for a
  period of 365 days" per request. https://support.zerodha.com/category/console/reports/articles/where-can-i-see-all-the-trades-i-ve-taken-for-a-particular-period
- Columns: community-reported current order `symbol, isin, trade_date, exchange, segment, series, trade_type,
  auction, quantity, price, trade_id, order_id, order_execution_time` (older files: `trade_date, tradingsymbol,
  exchange, segment, trade_type, quantity, price, order_id, trade_id, order_execution_time`; F&O files also carry
  `expiry_date`). Source: search snippet of tradingqna/third-party notes — **UNVERIFIED** against a real export; the
  importer must detect header variants and refuse unknown headers.
- P&L report (Console → Reports → P&L, with charges breakdown): support page returned 404; column names
  **UNVERIFIED**. Use only for reconciliation of totals and charges, not as the trade source.

## 4. Charges (cost model input)

https://zerodha.com/charges/ (opened 6 Oct 2026; no effective date on page). F&O options: brokerage ₹20/executed order;
STT 0.15% on sell-side premium and 0.15% of intrinsic value on bought options exercised; NSE txn 0.03553% of premium;
GST 18% on (brokerage+SEBI+txn); SEBI ₹10/crore; stamp 0.003% buy side. Equity intraday: brokerage min(0.03%, ₹20);
STT 0.025% sell; NSE txn 0.00307%. `config/costs.yaml` must carry these with `config_version` + source date and be
re-verified before each release (charges change; the page has no effective date).

## 5. Recommendation

**Both, through ONE reused adapter: the existing REST-first / MCP-fallback pattern of `holdings_sync_service`, extended
to the analytics reads.** MCP adds no data beyond REST and has the same current-day limit, so it cannot replace the
nightly capture + Console import; its value is (a) a second read path when the held REST token is missing/expired and
the user has an MCP session, (b) parity with what the user sees in Claude/Kite MCP. No new client is written.

Keep / fix / delete:

| Item | Action |
|---|---|
| `mcp_sse_client.call_tool` | **KEEP + FIX**: add `READ_ONLY_TOOLS = frozenset({"get_profile","get_margins","get_holdings","get_positions","get_mf_holdings","get_orders","get_trades","get_order_history","get_order_trades","get_quotes","get_ltp","get_ohlc","get_historical_data","search_instruments","get_gtts"})`; any other name (incl. `place_order`, `modify_order`, `cancel_order`, `place_gtt_order`, `modify_gtt_order`, `delete_gtt_order`, `login`, unknown future tools) raises `McpToolRefused` **before** the SSE GET. Also refuse a `tools/call` echo for a different name. New for analytics: `get_trades`, `get_orders`, `get_positions`, `get_order_trades`, `get_margins` (all already in the set). |
| `_build_auth_headers` | **FIX** (F-W5-2): no Kite REST token to the hosted MCP host |
| Host allowlist (`mcp_url_problem`, `MIA_MCP_ALLOWED_HOSTS`, no-redirect) | **KEEP** (R-004) |
| SSE transport | KEEP for now; ticket to add streamable HTTP `/mcp` later (UNVERIFIED whether `/sse` stays supported) |
| Local CLI `subprocess ["mcp","call",...]` in holdings + candle sync | **DELETE** (F-W5-3) |
| `mcp` pip dependency | DELETE unless the transport ticket adopts the SDK (F-W5-4) |
| `groww-mcp-server` default / per-account `mcpServer` UI, Manual Holdings Import | KEEP (Codex lane; no change needed for analytics) |
| Analytics reads (`trades`, `orders`, `positions`) | New thin functions in the same pattern: REST via held session first, `call_tool(..., "get_trades")` fallback, source label `kite_api`/`mcp` stored on every captured row |

Tests: each order/GTT/login/unknown name refused with zero requests sent (MockTransport counts requests); every name in
`READ_ONLY_TOOLS` allowed; an allowlist-drift test fails if the set gains any name matching
`place|modify|cancel|delete|order$` except `get_*`. Self-hosting (if ever): also set `EXCLUDED_TOOLS`.
