# Athena â€” Local Indian Market Intelligence Platform

Athena is a locally-running, always-on Indian market intelligence platform. It continuously scans NSE and BSE equities, generates deterministic technical signals, fires cross-strategy alerts, and surfaces AI-generated narrative analysis â€” with no cloud dependencies. The user remains the final decision-maker at all times.

---

## Table of Contents

0. [Latest Updates (July 2026)](#0-latest-updates-july-2026)
1. [System Architecture](#1-system-architecture)
2. [Quick Start](#2-quick-start)
3. [Environment Variables](#3-environment-variables)
4. [Technical Analysis Engine](#4-technical-analysis-engine)
5. [Signal Scoring System](#5-signal-scoring-system)
6. [6-Strategy Backtesting & Crossover Detection](#6-6-strategy-backtesting--crossover-detection)
7. [Alert Quality Gates](#7-alert-quality-gates)
8. [Universe Management (NSE + BSE)](#8-universe-management-nse--bse)
9. [Background Scanner](#9-background-scanner)
10. [News Feed System](#10-news-feed-system)
11. [News Signal Inference](#11-news-signal-inference)
12. [AI / LLM Integration](#12-ai--llm-integration)
13. [Database Schema](#13-database-schema)
14. [API Reference](#14-api-reference)
15. [Frontend](#15-frontend)
16. [Known Limitations](#16-known-limitations)

---

## 0. Latest Updates (July 2026)

This release focused on scanner reliability, tracked-symbol workflows, and UI consistency:

- **Scanner persistence and resume:** full scan checkpoints (`ticker_scan_progress`) persist symbol plan + cursor; interrupted runs resume from last processed index.
- **No-overlap scan execution:** single-run execution lock and non-blocking manual trigger guard prevent overlapping scans.
- **0/N and empty-plan self-healing:** universe and scan plan recovery paths now reseed/reactivate symbols if active universe collapses.
- **DB lock hardening:** fixed build-plan lock contention by releasing initial write transaction before nested universe-sync writes.
- **WSL DB-path reliability:** Linux-native DB path is preferred by default under WSL to avoid `/mnt/...` I/O stalls (`ATHENA_USE_MOUNTED_DB=1` to opt in to mounted DB path).
- **Tracked exits only:** SELL/BREAKDOWN/HIGH-RISK/BOOK-PROFIT exits are emitted only for tracked symbols (watchlist + portfolio).
- **Entry safety gate:** BUY/BREAKOUT is blocked on a â‰¥5% adverse day or multiple fresh SELL crossovers, and downgraded to BUY WATCH when momentum confirmation is missing.
- **Technical decision envelope:** live ticker analysis exposes explainable trigger evidence, ATR risk, dynamic supports, conditional entry/stops/targets, and explicit evidence-coverage gaps without inventing uncalibrated probabilities.
- **Evidence readiness and sizing:** alert deep dives separate technical-trigger confidence from evidence-layer readiness, expose normalized score/risk contributions, and calculate whole-share sizing from a user-selected capital and maximum-loss budget.
- **Position decision intelligence:** holding cards and deep dives expose ADD/HOLD/TRIM/EXIT/ROTATE guidance, confidence scope, health scores, action levels, averaging discipline, risk evidence, and recommendation readiness without treating uncalibrated scenarios as probabilities.
- **Exchange-safe Yahoo routing:** numeric security codes and explicit BSE/NSE instruments use only their valid Yahoo suffix, preventing false delisting probes and noisy cross-exchange fallbacks.
- **Bounded stale-data fallback:** cached candles remain usable for brief source outages up to seven days; older caches are withheld from current decisions and reported with their age and last candle date.
- **Alert lifecycle invalidation:** immutable alerts retain their original trigger while the feed ranks and displays the latest ticker signal, preventing stale BREAKOUT/BUY alerts from remaining actionable.
- **Uniform alert composition:** Dashboard and Alerts resolve, rank, and display the same current signal/confidence state; invalidated events retain a clearly labeled historical trigger only for audit context.
- **Portfolio decision intelligence:** Portfolio Run Insights now reuses the Holdings position engine with the page's actual quantity, cost basis, LTP, and portfolio weight, then promotes the fused decision as the authoritative action per holding, including calibrated confidence, regime/timeframe context, contradictions, and historical validation.
- **Watchlist flow:** BUY-side symbols can be added to watchlist via API/UI; tracked state is reflected in ticker payloads.
- **Decision fusion + ranking:** holding/ticker analysis now emits a single fused recommendation (technical + portfolio + liquidity + regime + timeframe), explains what changed versus the prior snapshot, and `/tickers/opportunities` returns ranked BUY candidates with capital allocation, cash reserve, and opportunity-cost guidance through the client proxy layer.
- **Alert volume control:** per-scan alerts are reduced to top ranked symbols (`TICKER_TOP_ALERT_STOCKS_PER_SCAN`, default 30).
- **UI fixes:** numeric code de-emphasis across dashboard/tickers/alerts cards and modals; cleaner alert message labels.
- **Proxy hardening:** scan status/universe proxies now use fail-fast timeouts and stale-data fallback to keep UI responsive during backend stalls.
- **Market desk refresh:** the active dashboard is a deterministic NIFTY 50 buy/sell heatmap; News is an unfiltered, paginated multi-region feed.
- **Liquidity protection:** actionable NIFTY 50 signals require at least ₹20 crore average daily traded value; missing or lower turnover appears in Monitor, not Buy or Sell.
- **Focused navigation:** removed the Holdings, Technical Analysis, Tickers, F&O, Watchlist, Alerts, and Signals pages while retaining shared scanner services and the separate Portfolio workspace.

---

## 1. System Architecture

```
â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
â”‚  Next.js 14  (localhost:3000)                       â”‚
â”‚  Dark UI â€” Dashboard, Tickers, News, Portfolio      â”‚
â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”¬â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜
                   â”‚  HTTP proxy routes
â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â–¼â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
â”‚  FastAPI  (127.0.0.1:8000)                          â”‚
â”‚  Python 3.12 Â· uvicorn Â· venv at app/ai/.venv       â”‚
â”‚                                                     â”‚
â”‚  â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”  â”‚
â”‚  â”‚  Background Scanner (daemon thread)           â”‚  â”‚
â”‚  â”‚  â€¢ yfinance OHLCV fetch  â€¢ Technical analysis â”‚  â”‚
â”‚  â”‚  â€¢ Signal scoring        â€¢ 6-strategy crossov â”‚  â”‚
â”‚  â”‚  â€¢ Alert gating          â€¢ SSE push           â”‚  â”‚
â”‚  â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜  â”‚
â”‚                                                     â”‚
â”‚  â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”  â”‚
â”‚  â”‚  News Feed System (background scheduler)      â”‚  â”‚
â”‚  â”‚  â€¢ 14 Indian RSS feeds   â€¢ Google RSS feeds   â”‚  â”‚
â”‚  â”‚  â€¢ NLP signal inference  â€¢ Clustering/dedup   â”‚  â”‚
â”‚  â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜  â”‚
â”‚                                                     â”‚
â”‚  SQLite  (./data/news.db)   WAL mode                â”‚
â”‚  Ollama  (localhost:11434)  local LLM               â”‚
â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜
```

**Stack summary**

| Component | Tech |
|-----------|------|
| Backend | FastAPI, Python 3.12, uvicorn |
| Frontend | Next.js 14.2.5, JSX, inline dark-theme styles |
| Database | SQLite with WAL mode (`./data/news.db`) |
| Market data | yfinance (Yahoo Finance) |
| AI/LLM | Ollama (local), configurable model |
| Universe | NSE EQUITY_L.csv (2390) + BSE API (4928) = **7318 total** |

---

## 2. Quick Start

### Prerequisites

- Python 3.12+, Node.js 18+, npm
- [Ollama](https://ollama.ai) running locally with a pulled model (e.g. `qwen3:14b`)
- WSL2 recommended on Windows

### Starting the stack

Athena runs as part of the full Market Inteli Assist stack. Use the commands in the
[repository README](../README.md#how-to-run): `bootstrap.ps1` on a new machine, `mia` on an installed
machine, or `start-market-stack.ps1` for the Windows development stack. The old Athena-only
launchers and Docker files were removed (they bound services to `0.0.0.0`).

Important:
- Do not start a second `uvicorn` or `npm run dev` while Athena is already running.
- A second backend start on the same port will fail with WinError 10048 by design.
- `npm run dev` now blocks duplicate frontend starts on port `3000` to prevent stale chunk/404 issues from accidental multi-instance runs.

### Manual start

#### Linux / macOS

```bash
# Backend
cd app/ai
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 -m uvicorn main:app --host 127.0.0.1 --port 8000

# Frontend (separate terminal)
cd app/client
npm install
npm run dev
```

#### Windows PowerShell (recommended)

```powershell
# From repository root
python -m venv app\ai\.venv
.\app\ai\.venv\Scripts\python.exe -m pip install -r app\ai\requirements.txt
.\app\ai\.venv\Scripts\python.exe -m uvicorn --reload main:app --app-dir app\ai --host 127.0.0.1 --port 8000
```

### Windows command matrix (test execution)

Use this order. Stop at the first command that works.

```powershell
# 1) Preferred: venv-local Python (does not depend on global PATH)
.\app\ai\.venv\Scripts\python.exe -m pytest -q app\ai\tests

# 2) If Python launcher exists
py -m pytest -q app\ai\tests

# 3) If python.exe is a real interpreter on PATH
python -m pytest -q app\ai\tests
```

Commands that commonly fail on Windows environments with missing Python setup:

```powershell
# Fails if pytest is not on PATH
pytest -q app\ai\tests

# Fails if python points to WindowsApps stub or Python is not installed
python -m pytest -q app\ai\tests

# Fails if Python launcher is not installed
py -m pytest -q app\ai\tests
```

Quick diagnosis:

```powershell
Get-Command python, py, pytest, pip
```

If `python` resolves to `...\WindowsApps\python.exe`, install Python 3.12 and disable the App Execution Alias for Python in Windows Settings, then recreate the virtual environment.

If your backend virtual environment was created inside WSL, or PowerShell cannot find `npm`, run the validation commands from a WSL shell instead of mixing Windows and Linux toolchains:

```bash
# Backend (from repository root inside WSL)
app/ai/.venv/bin/python -m pytest -q app/ai/tests

# Frontend
cd app/client
npm test
```

### Verify everything is up

```bash
# Backend health
curl http://127.0.0.1:8000/health

# LLM status
curl http://127.0.0.1:8000/ai/llm-status

# Ticker universe loaded
curl "http://127.0.0.1:8000/tickers/universe?limit=5"

# Scanner status
curl http://127.0.0.1:8000/tickers/scan/status

# Alert stream (Server-Sent Events)
curl -N http://127.0.0.1:8000/tickers/alerts/stream
```

---

## 3. Environment Variables

Create `athena-clean/.env` (or `.env.local`). All values have safe defaults.

### Core

| Variable | Default | Description |
|----------|---------|-------------|
| `AI_PORT` | `8000` | FastAPI listen port |
| `CLIENT_PORT` | `3000` | Next.js listen port |
| `DB_PATH` | `./data/news.db` | SQLite database path |
| `ATHENA_USE_MOUNTED_DB` | `0` | In WSL, set `1` to force using mounted `/mnt/...` DB path instead of Linux-native fallback |
| `NEWS_RETENTION_DAYS` | (system default) | How many days of news to retain |
| `STORAGE_MAX_GB` | (system default) | Max DB size before pruning |
| `EVENT_LOG_PATH` | (system default) | Path for event bus logs |

### AI / LLM

| Variable | Default | Description |
|----------|---------|-------------|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server address |
| `OLLAMA_MODEL` | auto-selected | Model name override, if you want to pin one |
| `OLLAMA_TIMEOUT_S` | system default | Request timeout in seconds |
| `OLLAMA_NUM_CTX` | model default | Context window size |
| `OLLAMA_NUM_GPU` | model default | GPU layers to offload |
| `OLLAMA_NUM_BATCH` | model default | Batch size for inference |
| `OLLAMA_KEEP_ALIVE` | `30m` | Keep model loaded in VRAM between requests |
| `ATHENA_NPU_ENABLED` | `false` | Enable NPU backend (experimental) |
| `ATHENA_NPU_BACKEND` | (none) | NPU backend identifier |

### Scanner

| Variable | Default | Description |
|----------|---------|-------------|
| `TICKER_SCAN_INTERVAL_SECONDS` | `120` | Seconds between full scan cycles |
| `TICKER_SCAN_WORKERS` | `8` | Parallel yfinance fetch workers |
| `ENABLE_TICKER_SCANNER` | `true` | Set `false` to disable background scan |
| `TICKER_TOP_ALERT_STOCKS_PER_SCAN` | `30` | Maximum distinct symbols that can emit new alerts per scan cycle |
| `TICKER_ALERTS_FEED_TOP_STOCKS` | `30` | Max distinct symbols retained in alerts feed ranking window |
| `TICKER_SCAN_WRITE_COMMIT_BATCH` | `25` | Symbols processed between scan-progress commits |
| `TICKER_SCAN_FUTURE_STALL_TIMEOUT_SECONDS` | `12` | Per-batch stall timeout before timed-out symbols are skipped |
| `NSE_UNIVERSE_CACHE_TTL_SECONDS` | `86400` | How long to cache universe list (24h) |
| `MARKET_DATA_CACHE_TTL_SECONDS` | `300` | Market data in-memory TTL (5 min) |
| `MARKET_DATA_YF_TIMEOUT_SECONDS` | `6` | Yahoo Finance per-request timeout used during candle fetch fallback |

### News Feed

| Variable | Default | Description |
|----------|---------|-------------|
| `FETCH_INTERVAL_MINUTES` | system default | How often to poll RSS feeds |
| `ACTIVE_FEED_SOURCES` | `14` | Number of active RSS sources per cycle |
| `FEED_FETCH_WORKERS` | `6` | Parallel feed-fetch workers (2â€“32) |
| `FEED_SOURCE_TIMEOUT_SECONDS` | `4` | Per-source HTTP timeout (2â€“20) |

### Broker Integration

| Variable | Default | Description |
|----------|---------|-------------|
| `ZERODHA_API_KEY` | (none) | Kite Connect API key |
| `ZERODHA_ACCESS_TOKEN` | (none) | Kite Connect access token |
| `KITE_MCP_SERVER` | (none) | MCP server URL for Kite |
| `CANDLE_LOOKBACK_DAYS` | `1825` | Calendar-day candle history to sync/backfill (about five years) |

---

## 4. Technical Analysis Engine

Every symbol in the universe is analyzed with a fixed set of indicators computed from up to five years of normalized daily OHLCV data. Athena backfills older caches through its guarded market-data source chain; recently listed or provider-limited symbols may expose less history.

### Indicators

| Indicator | Parameters | Purpose |
|-----------|-----------|---------|
| RSI | Period 14 | Momentum, overbought/oversold |
| MACD | Fast 12, Slow 26, Signal 9 | Trend momentum |
| Bollinger Bands | Period 20, Â±2Ïƒ | Volatility envelope |
| ATR | Period 14 | Volatility measure for stops |
| SMA | 20, 50, 200 periods | Trend direction |
| EMA | 20 period | Responsive trend |
| Volume ratio | Current vol / 20-day avg | Participation confirmation |

### Composite Score Calculation

Each indicator contributes a weighted sub-score to a single composite score. The composite score determines the raw signal label before quality gates are applied.

```
composite_score = Î£(indicator_contribution Ã— indicator_weight)
```

**Indicator contributions:**

| Indicator | Bullish condition | Weight |
|-----------|------------------|--------|
| RSI | 30â€“70 (neutral zone) | 0.20 |
| MACD | MACD line > signal line | 0.25 |
| Bollinger Bands | Price near lower band â†’ mean revert | 0.15 |
| SMA trend | Price > SMA20 > SMA50 > SMA200 | 0.25 |
| Volume | Volume ratio â‰¥ 1.5 (above average) | 0.15 |

---

## 5. Signal Scoring System

### Signal labels and composite score thresholds

| Signal | Composite Score | Meaning |
|--------|----------------|---------|
| `BREAKOUT` | â‰¥ 1.2 | Strong upside with volume |
| `BUY` | â‰¥ 0.75 | Bullish, multiple indicators agree |
| `BUY_WATCH` | â‰¥ 0.40 | Mild bullish lean, worth monitoring |
| `HOLD` | â‰¥ 0.0 | Neutral, no clear direction |
| `SELL_WATCH` | â‰¥ âˆ’0.40 | Mild bearish lean |
| `SELL` | â‰¥ âˆ’0.75 | Bearish, multiple indicators agree |
| `BREAKDOWN` | < âˆ’0.75 | Strong downside with volume |

### Confidence score

After the signal label is assigned, a confidence value `[0.0, 1.0]` is derived from how decisively the composite score falls within its bucket. Higher composite scores within a bucket â†’ higher confidence.

### Relevance score (for UI ranking)

Used to sort alerts and signals in the Signals view.

**Signals view sort order (frontend `ranked` list):**
1. Signal priority (`BUY`/`BREAKOUT` first, then `BUY WATCH`/`SUPPORT REACHED`, then risk/exit classes)
2. `lastConfidence DESC` within each signal-priority bucket

**Alerts list sort order (DB query):**
1. `created_at DESC` â€” newest alerts first
2. `confidence DESC` â€” within alerts created in the same scan, highest confidence ranks first

**Relevance score** (used for sector group ordering):
```
relevance = signal_weight Ã— 10
           + confidence Ã— 100
           + max(0, 40 âˆ’ min(40, age_hours))
```

**Signal weights for relevance:**

| Signal | Weight |
|--------|--------|
| BREAKOUT / BREAKDOWN | 10 |
| BUY / SELL | 8 |
| BUY_WATCH / SELL_WATCH | 5 |
| HOLD | 2 |

**Example:** A BUY signal with 80% confidence from 2 hours ago:
```
relevance = 80 + 80 + max(0, 40 - 2) = 80 + 80 + 38 = 198
```

---

## 6. 6-Strategy Backtesting & Crossover Detection

The crossover engine runs alongside the main signal pass. It independently detects when price action triggers any of 6 named strategy rules within the last `lookback_bars = 3` daily bars.

| # | Strategy | Condition |
|---|----------|-----------|
| 1 | **EMA Crossover** | EMA-9 crosses above EMA-21 (golden) or below (death) |
| 2 | **MACD Signal Cross** | MACD line crosses above/below signal line |
| 3 | **RSI Reversal** | RSI crosses out of oversold (< 30 â†’ above) or overbought (> 70 â†’ below) |
| 4 | **Supertrend** | Supertrend (10, 3) flips from bear to bull or vice versa |
| 5 | **Golden/Death Cross** | SMA-50 crosses SMA-200 |
| 6 | **Bollinger Mean Reversion** | Price crosses from outside lower band back inside (buy) or from upper band back inside (sell) |

### Crossover alert confirmation gate

A crossover alert is only fired if **both** conditions hold:
- The primary signal and crossover direction are **trend-aligned** (e.g., a bullish EMA crossover aligns with a BUY or BREAKOUT signal)
- The crossover confidence `co_conf â‰¥ 0.70`

---

## 7. Alert Quality Gates

Before any alert is written to the database and pushed over SSE, it must pass all three gates:

### Severity classification

Determines the alert card border/color in the UI:

| Signal | Confidence | Severity |
|--------|-----------|----------|
| BREAKOUT / BREAKDOWN | â‰¥ 82% | critical |
| BREAKOUT / BREAKDOWN / HIGH RISK | any | high |
| BUY / SELL | â‰¥ 75% | high |
| any | â‰¥ 85% | high |
| any | â‰¥ 65% | medium |
| any | < 65% | low |

> Note: BUY at 76% confidence is classified **high**, not medium.

### Gate 1 â€” Confidence floor
|------------|-------------------|
| Actionable (BUY/SELL/BREAKOUT/BREAKDOWN/HIGH RISK) | **0.80** |

Only `BUY`, `SELL`, `BREAKOUT`, `BREAKDOWN`, and `HIGH RISK` generate alerts. Informational/watch signals (`BUY WATCH`, `BOOK PROFIT WATCH`, etc.) are tracked in the universe table but do **not** create alerts, keeping the alert list tight and actionable.

### Gate 2 â€” Trend alignment

The signal must agree with the medium-term trend:
- **Bullish signals** require: `close > SMA20` and `SMA20 > SMA50`
- **Bearish signals** require: `close < SMA20` and `SMA20 < SMA50`

### Gate 3 â€” Volume confirmation (BREAKOUT / BREAKDOWN only)

BREAKOUT and BREAKDOWN signals additionally require:
```
volume_ratio â‰¥ 1.5   (current volume â‰¥ 150% of 20-day average)
```

### Gate 4 â€” Signal change

An alert is only created when the **signal has changed** since the previous scan. If a stock was already BUY last scan and is still BUY, no new alert is created. This prevents the same condition from generating repeated daily alerts.

### Gate 5 â€” Deduplication

Each `(symbol, signal, event_at)` triple is unique in the DB â€” duplicate inserts are silently ignored.

### Alert pruning

At the start of each scan cycle, alerts older than **7 days** are deleted from the database. This keeps the DB small and the `/tickers/alerts` endpoint fast.

### Auto-deactivation of dead stocks

The scanner tracks the previous signal for each symbol. If a symbol returns `insufficient_data` from yfinance **twice in a row**, it is automatically deactivated (`active = 0`) in the universe table and excluded from future scans.

- First occurrence: `last_signal = "NO_DATA"` (warning state)
- Second consecutive occurrence: `active = 0` (deactivated)
- NO_DATA stocks are excluded from the universe view (`relevant_only` filter)

---

## 8. Universe Management (NIFTY 50)

The active Market Desk is restricted to the 50 NIFTY 50 constituents, fetched from the official constituent CSV with a checked-in 50-symbol fallback. Signals are actionable only when average daily traded value is at least **₹20 crore/day**; missing or lower turnover fails closed and is shown in Monitor. NIFTY Next 50 and NIFTY 500 are disabled placeholders. This dashboard is read-only and does not place orders.

### Legacy broad-universe integration

The general NSE/BSE universe described below is not used to populate the current dashboard.

Athena maintains a live universe of **7318 equities** across both Indian exchanges.

### Sources

| Exchange | Source | Count | Ticker format |
|----------|--------|-------|---------------|
| NSE | EQUITY_L.csv (NSE official) | ~2390 | `SYMBOL.NS` |
| BSE | BSE ListofScripData API | ~4928 | `SCRIP_CD.BO` (numeric) |

**NSE fetch** (`_fetch_nse_equities`):
- Downloads the NSE EQUITY_L.csv
- Filters series: `EQ`, `BE`, `BZ` only
- Normalizes column keys (strips leading/trailing spaces from `" SERIES"` header)
- Maps to `{symbol, name, exchange: "NSE"}`

**BSE fetch** (`_fetch_bse_equities`):
- Uses a cookie-jar session (visits `bseindia.com` first to get cookies)
- Parses both `[...]` array responses and `{"Table":[...]}` object responses
- Uses `SCRIP_CD` field (numeric scrip code) as the ticker
- Maps to `{symbol: "SCRIP_CD.BO", name, exchange: "BSE"}`

### Cache

- Universe is cached in memory for `NSE_UNIVERSE_CACHE_TTL_SECONDS` (default 24h)
- Stale detection is symbol-only (no re-fetch if list unchanged)
- BSE fetch errors are logged to stderr; NSE data is always the fallback minimum

---

## 9. Background Scanner

The scanner runs as a **daemon thread** started at application startup (unless `ENABLE_TICKER_SCANNER=false`).

### Scan cycle

```
1. Sync/repair universe (NSE + BSE, cached 24h, fallback recovery if needed)
2. Build ordered scan plan from active universe and persisted progress checkpoints
3. ThreadPoolExecutor with `max(1, TICKER_SCAN_WORKERS)` workers
4. Per symbol:
   a. Fetch 6mo daily OHLCV from yfinance (3 retries, exponential backoff: 2s, 4s)
   b. Compute all indicators
   c. Derive signal + confidence
   d. Run 6-strategy crossover detection
   e. Apply all 5 alert quality gates (confidence, trend, volume, signal-change, dedup)
   f. If passes: write alert to DB, push to SSE clients
5. Persist scan progress periodically (commit batch configurable)
6. Keep top alert candidates only (default top 30 symbols per scan)
7. Log scan completion statistics
8. Sleep TICKER_SCAN_INTERVAL_SECONDS (default 120s)
9. Repeat
```

### DB lock safety

- Module-level `_db_initialized` flag + `threading.Lock()` ensure DDL (table creation, index creation) runs **exactly once**, even with concurrent first requests
- WAL mode on SQLite allows concurrent readers during writes
- `sqlite3.connect(timeout=30)` on scan/universe writes; short timeout on status reads
- Build-plan transaction is committed before nested universe-sync writes to avoid self-locking
- Progress commits are batched to avoid one giant write transaction for all 7318 rows

### yfinance noise suppression

```python
logging.getLogger("yfinance").setLevel(logging.CRITICAL)
logging.getLogger("yfinance.utils").setLevel(logging.CRITICAL)
```

Numeric BSE scrip codes (e.g. `500325.BO`) skip the `.NS` fallback â€” numeric strings cannot be valid NSE symbols.

---

## 10. News Feed System

### Direct RSS sources (14 Indian publishers)

1. Economic Times â€” Markets, Stocks, Business
2. Moneycontrol â€” Markets, Business
3. Business Standard â€” Markets, Companies
4. Mint â€” Markets, Companies
5. Financial Express â€” Markets
6. Business Line â€” Markets, Stocks
7. Zee Business â€” Markets
8. NDTV Profit

### Google RSS feeds

- **India feeds**: 20+ dynamic queries from `get_india_feed_queries()` covering sectors, events, results, policy
- **Global macro feeds** (3): US Fed, oil/gold/commodities, China/trade â€” for India-relevant macro context

### Feed operational parameters

| Parameter | Env var | Default |
|-----------|---------|---------|
| Active sources per cycle | `ACTIVE_FEED_SOURCES` | 14 |
| Fetch workers | `FEED_FETCH_WORKERS` | 6 (range: 2â€“32) |
| Per-source timeout | `FEED_SOURCE_TIMEOUT_SECONDS` | 4s (range: 2â€“20) |
| Items per source | â€” | Top 40 entries |
| Source rotation | â€” | Cyclic (distributes load) |

---

## 11. News Signal Inference

### Text analysis pipeline

For each news item, the system runs:
1. **Keyword detection** â€” maps article text to ticker symbols via `KEYWORD_TICKER_MAP`
2. **Factor detection** â€” matches 27 macro factors from `FACTOR_RULES` (Fed rates, oil, gold, USD/INR, etc.)
3. **Region inference** â€” classifies as `IN`, `US`, or `GLOBAL`
4. **Market cap bucket** â€” classifies as `MACRO` or `LARGE`

### Signal confidence formula

```
base_confidence = 0.56

score_modifiers:
  Positive words ["beat", "surge", "growth", ...]:   +0.70 each
  Caution words  ["watch", "uncertain", "volatile"]: -0.50 each
  Negative words ["fall", "cuts", "downgrade", ...]: -1.20 each
  Source count bonus: +min(0.50, source_count Ã— 0.12)

final_confidence = max(0.50, min(0.95, 0.56 + score Ã— 0.08))
```

### Signal label mapping

| Condition | Signal |
|-----------|--------|
| score â‰¥ 2.4 AND source_count â‰¥ 3 | BUY |
| score â‰¤ âˆ’1.0 | SELL |
| \|score\| < 0.55 | WATCH |
| else | HOLD |

### News rank score (for UI ordering)

```
rank = signal_weight
     + confidence Ã— 42
     + min(24, source_count Ã— 6)
     + max(0, 16 âˆ’ min(16, age_hours Ã— 1.2))

Signal weights: BUY=30, WATCH=24, HOLD=18, SELL=10
```

### Clustering and deduplication

- Minimum sources for story verification: **3** (fallback: 2)
- Title similarity threshold: **0.66** (Jaccard)
- Canonical token overlap: â‰¥ 3 tokens AND â‰¥ 60% overlap
- Cluster consolidation merges similar stories from different feeds into one card

---

## 12. AI / LLM Integration

Athena uses a locally-running Ollama instance. All AI calls are optional â€” every deterministic signal and alert fires independently of whether Ollama is available.

### Endpoints that invoke the LLM

| Endpoint | What it does |
|----------|-------------|
| `GET /tickers/{symbol}/analysis` | Full technical + news narrative for one stock |
| `GET /zerodha/holdings/{symbol}/analysis` | Portfolio holding analysis |
| `POST /zerodha/portfolio/insights` | Whole-portfolio AI narrative |
| `GET /stocks/{ticker}/deep-dive` | Deep research summary |

### Ollama configuration

The LLM call is made with these parameters (all configurable via env):

```
model:      OLLAMA_MODEL       (default: auto-selected)
base_url:   OLLAMA_BASE_URL    (default: http://localhost:11434)
timeout:    OLLAMA_TIMEOUT_S
num_ctx:    OLLAMA_NUM_CTX
num_gpu:    OLLAMA_NUM_GPU
num_batch:  OLLAMA_NUM_BATCH
keep_alive: OLLAMA_KEEP_ALIVE
```

### Prompt structure

The analysis prompt includes a curated knowledge snapshot:
- Current signal label and confidence
- All indicator values (RSI, MACD, BB, SMA, ATR, volume ratio)
- Recent crossover events (last 7 days)
- Top relevant news items (clustered, signal-inferred)
- Holdings context (if Zerodha connected)

The LLM is instructed to explain **why** the signal exists, not to generate a trading recommendation.

---

## 13. Database Schema

SQLite at `DB_PATH` (default `./data/news.db`), WAL journal mode.

### `ticker_universe`

```sql
CREATE TABLE ticker_universe (
  symbol        TEXT PRIMARY KEY,
  name          TEXT,
  exchange      TEXT,          -- 'NSE' | 'BSE'
  last_signal   TEXT,          -- most recent signal label
  last_conf     REAL,          -- confidence [0,1]
  last_scanned  TEXT,          -- ISO timestamp
  active        INTEGER DEFAULT 1  -- 0 = auto-deactivated (no data)
);
```

### `ticker_alerts`

```sql
CREATE TABLE ticker_alerts (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol      TEXT,
  strategy_id TEXT,            -- e.g. 'EMA_CROSSOVER', 'MACD_CROSS', etc.
  direction   TEXT,            -- 'BUY' | 'SELL'
  confidence  REAL,
  event_at    TEXT,            -- ISO timestamp
  detail      TEXT             -- JSON blob with indicator snapshot
);

CREATE INDEX idx_ticker_alerts_strategy
  ON ticker_alerts(symbol, strategy_id, event_at);
```

**Retention:** Alerts are pruned to a rolling 7-day window at the start of each scan. At most 50 alerts are returned by the API.

### `ticker_scan_runs`

```sql
CREATE TABLE ticker_scan_runs (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at  TEXT,
  finished_at TEXT,
  total       INTEGER,
  scanned     INTEGER,
  alerts_fired INTEGER
);
```

### `ticker_watchlist`

Stores manually tracked symbols used by the BUY â†’ watchlist â†’ tracked-exit workflow.

### `ticker_scan_progress`

Persists the current scan plan and cursor (`symbols_json`, `next_index`) so interrupted scans can resume instead of restarting from 0.

### News tables

The news system uses additional tables (managed by the news service):
- `news_items` â€” raw deduplicated articles
- `news_clusters` â€” grouped story clusters
- `news_signals` â€” inferred signals per article

---

## 14. API Reference

All routes are served from `http://127.0.0.1:8000`.

### System

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Liveness check |
| GET | `/capabilities` | Registered AI capabilities list |
| GET | `/sources` | Active news feed sources |
| GET | `/settings` | Current system settings |
| GET | `/ai/metrics` | AI request metrics |
| GET | `/ai/llm-status` | Ollama connectivity and model status |
| GET | `/ai/gpu-stats` | GPU memory and utilization |

### Ticker Intelligence

| Method | Path | Description |
|--------|------|-------------|
| GET | `/tickers/universe` | Full ticker universe with signals (`?limit=N&offset=N`) |
| GET | `/tickers/alerts` | Recent alerts enriched with ticker price/level snapshots and tracking state (`?limit=N`) |
| GET | `/tickers/alerts/stream` | SSE stream of live alerts (keep-alive) |
| GET | `/tickers/scan/status` | Current scanner state and progress |
| POST | `/tickers/scan/run` | Manually trigger a scan cycle |
| GET | `/tickers/crossovers` | Recent crossover events |
| GET | `/tickers/watchlist` | List tracked watchlist symbols |
| POST | `/tickers/watchlist` | Add a symbol to watchlist |
| DELETE | `/tickers/watchlist/{symbol}` | Remove symbol from watchlist |
| GET | `/tickers/opportunities` | Ranked opportunities with allocation plan (`?account_value=&max_positions=&min_confidence=`) |
| GET | `/tickers/{symbol}/analysis` | AI + technical analysis for one symbol |

### News

| Method | Path | Description |
|--------|------|-------------|
| GET | `/news` | Paginated news feed |
| GET | `/news/consolidated` | Clustered/deduplicated news cards |
| GET | `/news/{item_id}` | Single news item detail |
| POST | `/dedupe` | Trigger manual deduplication pass |
| GET | `/ledger-maintenance` | DB maintenance status |

### Stocks & Research

| Method | Path | Description |
|--------|------|-------------|
| GET | `/stocks/{ticker}/deep-dive` | AI deep-dive research summary |
| GET | `/research/sources/india` | Curated official India-market data source links |
| POST | `/research/company/{symbol}/profile` | Upsert company profile (business/sector/management metadata) |
| POST | `/research/company/{symbol}/documents` | Ingest filing/report/transcript text into research + RAG index |
| POST | `/research/company/{symbol}/fundamentals` | Upsert one structured fundamental snapshot |
| GET | `/research/company/{symbol}/fundamentals` | Return stored snapshots + deterministic quality score |
| GET | `/research/company/{symbol}` | Company research overview (profile, fundamentals score, coverage, recent events) |
| GET | `/research/company/{symbol}/timeline` | Time-ordered document/event timeline for the company |
| GET | `/research/company/{symbol}/ask?q=...` | Citation-backed research Q&A over local indexed evidence |
| GET | `/audit` | System audit report |
| GET | `/orders` | Orders (placeholder / Zerodha) |
| GET | `/portfolio` | Portfolio snapshot |

### Zerodha Integration

| Method | Path | Description |
|--------|------|-------------|
| GET | `/zerodha/holdings` | Live holdings from Kite API |
| GET | `/zerodha/portfolio-analysis` | Holdings with signal overlay |
| GET | `/zerodha/holdings/{symbol}/analysis` | Per-holding AI analysis |
| POST | `/zerodha/portfolio/insights` | Whole-portfolio AI narrative |
| POST | `/zerodha/candles/sync` | Sync all candle history |
| POST | `/zerodha/candles/sync/{symbol}` | Sync candles for one symbol |
| GET | `/zerodha/candles/report` | Candle sync status |
| POST | `/zerodha/holdings/sync` | Sync holdings snapshot |
| GET | `/zerodha/holdings/sync-status` | Holdings sync status |
| POST | `/zerodha/holdings/import` | Import holdings from file |

### Broker Accounts

| Method | Path | Description |
|--------|------|-------------|
| GET | `/broker/accounts` | List configured broker accounts |
| POST | `/broker/accounts` | Add broker account |
| PUT | `/broker/accounts/{id}/activate` | Set active account |
| DELETE | `/broker/accounts/{id}` | Remove account |
| GET | `/broker/active` | Get active broker details |
| GET | `/broker/kite/status` | Kite connection status |
| POST | `/broker/kite/connect` | Initiate Kite OAuth |
| POST | `/broker/kite/disconnect` | Disconnect Kite session |

### Finance (Personal Ledger)

| Method | Path | Description |
|--------|------|-------------|
| POST | `/finance/accounts` | Add bank/investment account |
| GET | `/finance/accounts` | List all accounts |
| POST | `/finance/transactions` | Record transaction |
| GET | `/finance/transactions` | List transactions |
| POST | `/finance/salary-credit` | Log salary + get allocation suggestion |
| GET | `/finance/forecast` | Cash flow forecast |

---

## 15. Frontend

**Next.js 14.2.5** at `localhost:3000`, dark theme (`#070f0c` background).

### Active navigation

| Route | Description |
|-------|-------------|
| `/` and `/dashboard` | Deterministic NIFTY 50 heatmap with Buy, Sell, and Monitor groups, scan status, and manual scan |
| `/news` | Unfiltered paginated market news across regions and company sizes, with source links and no AI predictions |
| `/portfolio` | Separate portfolio workspace with read-only broker integration |
| `/backtesting` | Strategy backtesting runs and latest results |
| `/chat` | Research search surface over the knowledge index |
| `/data` | Data operations |
| `/ai` | Local AI runtime and diagnostics |
| `/settings` | Athena settings |

The Holdings, Technical Analysis, Tickers, F&O, Watchlist, Alerts, and Signals page surfaces have been removed from the client route tree and navigation. Shared scanner and ticker-analysis services remain where needed by the dashboard or Portfolio.

### Legacy page and proxy notes

| Route | Description |
|-------|-------------|
| `/` | Dashboard â€” news feed, portfolio summary, AI insights |
| `/tickers` | Ticker Intelligence â€” signal list, scan status, alerts |
| `/portfolio` | Holdings analysis, Zerodha integration |
| `/analysis` | Symbol-level technical analysis and decision summary |
| `/watchlist` | Managed watchlist with analysis entry points |
| `/signals` | Signal performance and calibration snapshot |
| `/backtesting` | Strategy backtesting runs and latest results |
| `/chat` | Research search surface over the knowledge index |
| `/ai` | Dedicated local AI runtime, GPU telemetry, model routing, and operating policy |

Route-level loading and error boundaries now exist for the new analysis, watchlist, signals, backtesting, and chat pages, so the client remains usable while data is still streaming or when a proxy fails.

### Alerts proxy (`/api/tickers/alerts`)

This Next.js proxy route uses **Node.js `http.request`** (not the global `fetch`) to avoid undici's body-parser timeout (`UND_ERR_BODY_TIMEOUT`). The default undici body timeout in Node 18+ can fire when the FastAPI response body takes too long to stream, even on fast responses. Using `http.request` with a 90-second `setTimeout` bypasses this entirely.

### Universe view filtering

The `/tickers/universe` endpoint uses a `relevant_only` filter by default. Stocks excluded from the universe view:
- `last_signal = 'NO_DATA'` â€” BSE/NSE stocks with no yfinance data (not yet scanned or delisted)
- `last_signal = ''` â€” never scanned
- `last_confidence < 0.35` AND no named signal AND no event date

This ensures only stocks with real signal data are shown. BSE stocks populate the view **only after** their first successful yfinance fetch.

### Alert limits

| Parameter | Value |
|-----------|-------|
| Max alerts returned per API call | **50** |
| Alert retention window | **7 days** (older alerts pruned each scan) |
| Signals that generate alerts | BUY, SELL, BREAKOUT, BREAKDOWN, HIGH RISK only |

- **Signals view**: Live-sorted list of all symbols with signals; `maxSignals` dropdown (Top 10/15/20/30/50/All) controls how many are shown
- **Scanner status bar**: Polling every 3s during active scan; calls `load()` every 3rd poll (9s) for live list updates; final `load()` on scan completion
- **SSE alert stream**: Persistent connection using `request.signal` (browser disconnect signal) â€” no artificial timeout
- **Signal limit**: API returns up to 2000 symbols per request (was 250)

### Dashboard news features

- News cards start at 9 visible; "Load more" increments by 9
- Shows count of remaining items

---

## 16. Known Limitations

| Area | Limitation |
|------|-----------|
| Market data | Yahoo Finance (`yfinance`) is unofficial and may rate-limit or block. No SLA. |
| BSE universe | BSE API cookies may expire; fetch falls back to NSE-only if BSE is unavailable |
| Scanner scale | 7318 symbols Ã— 6mo daily = significant memory. Reduce `TICKER_SCAN_WORKERS` on low-RAM machines |
| SQLite concurrency | WAL mode helps but SQLite is not designed for high write concurrency. Not suitable for multi-process deployment |
| LLM latency | Local Ollama responses take 5â€“60s depending on model and hardware. All AI calls are best-effort |
| Real-time data | yfinance daily data has a ~15 min delay. Intraday signals are not supported |
| No order execution | Athena is read-only. No buy/sell orders are placed automatically |
| NSE delisted stocks | Stocks delisted after the CSV snapshot was taken remain in the universe until two consecutive NO_DATA scans auto-deactivate them |

---

## Architecture Philosophy

> Deterministic services own facts, calculations, and signals.
> AI owns reasoning, summarization, explanation, and relationship discovery.

Every alert Athena fires is fully explainable without AI. The LLM adds narrative context on top of signals that already exist â€” it does not generate the signals.

- AI orchestrator and capability registry
- News aggregation and consolidation
- Portfolio upload and holdings analysis
- Technical analysis and strategy engine
- Zerodha read-only integration
- Event bus and event schemas
- Dashboard UI
- Local AI support
- SQLite, structured files, and ChromaDB-based local storage
- DTO-driven API layer

The goal is not to rewrite Athena from scratch.
The goal is to preserve the useful parts, refactor the bottlenecks, and evolve the system into a knowledge-driven platform that continuously learns about the market.

---

## What Athena Must Become

Athena is not a trading bot, order manager, or automated execution system.

Athena is a local, always-on market intelligence platform that:

- continuously gathers information
- converts raw inputs into structured market knowledge
- maintains persistent stock objects
- generates deterministic signals before AI reasoning
- explains why a signal exists
- keeps the user as the final decision-maker

The primary domain object is not a news article, a CSV upload, or even a stock object.

It is the **continuously evolving market state**, with each stock object acting as a long-lived projection of that state. Every scanner, normalizer, and signal generator exists to keep those projections accurate and current.

---

## The Market Knowledge Loop

This loop is the heart of Athena. Everything else serves it.

```mermaid
graph TD
  A[Observe] --> B[Collect]
  B --> C[Normalize]
  C --> D[Correlate]
  D --> E[Update Knowledge]
  E --> F[Generate Signals]
  F --> G[Re-evaluate Portfolio]
  G --> H[Generate Intelligence]
  H --> I[Sleep]
  I --> A
```

Each cycle:

1. **Observe** â€” background workers detect new events: news, results, policy announcements, market breadth changes
2. **Collect** â€” raw inputs are fetched and deduplicated
3. **Normalize** â€” raw inputs become typed events with symbols, sectors, event categories, and provenance
4. **Correlate** â€” entities are resolved across events; relationships between companies, sectors, and macro factors are traversed
5. **Update Knowledge** â€” stock objects and market events are updated in the Knowledge Repository
6. **Generate Signals** â€” deterministic signal rules run against updated state; new signals are created with full scoring
7. **Re-evaluate Portfolio** â€” portfolio-specific signals are prioritized for the dashboard
8. **Generate Intelligence** â€” AI explanation layer produces narrative summaries from curated knowledge snapshots
9. **Sleep** â€” workers wait for the next cycle interval
10. **Repeat**

---

## Current Architecture Analysis

### What is already strong

- The backend is already split into controllers, services, DTOs, and infrastructure layers.
- The AI orchestrator already uses a capability registry instead of hardcoded branching.
- Technical analysis, finance math, and market-data canonicalization are already deterministic in several places.
- The frontend already consumes backend APIs through thin proxy routes.
- Local-only storage is already the default operating model.

### What is currently constraining the platform

- Route ownership is too centralized in a single controller surface.
- Some services combine ingestion, enrichment, persistence, and AI explanation in one place.
- Raw market inputs are still too close to the UI layer.
- The system is still more request-driven than knowledge-driven.
- Background processing and restart-safe workers are not yet first-class.
- Persistent stock identity is not yet modeled as a core domain object.

---

## Problems

1. The current flow starts from user requests and ad hoc analysis instead of an always-on market knowledge loop.
2. News and market inputs are not consistently normalized into durable knowledge objects.
3. Deterministic market logic and AI explanation logic are still too intertwined in a few services.
4. The controller layer is too large to scale cleanly.
5. Storage is local-first, but the repository model is not yet explicit enough for long-lived intelligence.
6. Scheduling, worker coordination, and idempotent refresh semantics need to become architectural primitives.

---

## Target Architecture

### Core principle

Deterministic services own facts, calculations, and signals.
AI owns reasoning, summarization, explanation, and relationship discovery.

### Target flow

```mermaid
graph TD
  A[Background workers] --> B[Typed market events]
  B --> C[Knowledge Repository]
  C --> D[Deterministic Signal Engine]
  D --> E[Portfolio Filter]
  E --> F[Dashboard Â· Alerts]
  C --> G[AI Knowledge Snapshot]
  G --> H[AI Intelligence Engine]
  H --> F
```

### Domain layers

1. **Ingestion** â€” collects news, holdings, corporate actions, market breadth, results, and technical inputs
2. **Normalization** â€” converts raw inputs into typed events and resolved entities
3. **Correlation** â€” traverses the knowledge graph to link events to companies, sectors, and macro factors
4. **Knowledge** â€” stores persistent stock objects, market events, relationships, and history
5. **Signal** â€” turns deterministic conditions into explainable, scored signals
6. **AI** â€” consumes curated knowledge snapshots and produces narrative intelligence
7. **Presentation** â€” surfaces intelligence cards, signal timelines, alert streams, and research summaries

---

## Knowledge Graph

Athena should not think in terms of isolated stocks. It should think in terms of connected entities.

```mermaid
graph TD
  MacroEconomy --> Currency
  MacroEconomy --> Commodities
  MacroEconomy --> GovernmentPolicy
  GovernmentPolicy --> Sector
  Sector --> Industry
  Industry --> Company
  Company --> Peers
  Commodities --> Company
  Company --> CorporateEvents
  Company --> Portfolio
```

**Example: Cost pressure chain**

```
Crude Oil â†‘ â†’ Paint sector cost pressure â†’ Asian Paints â†’ Margin risk â†’ Portfolio exposure
```

**Example: Policy tailwind chain**

```
Government infra policy â†’ Railways â†’ IRFC, RVNL, IREDA â†’ Sector tailwind â†’ Portfolio exposure
```

This is significantly more powerful than news linked to a single ticker.

---

## Continuous Re-evaluation

Every new event must trigger re-evaluation, not just enrichment:

```mermaid
graph TD
  E[New Event] --> A[Identify Affected Stocks]
  A --> B[Update Stock Object]
  B --> C[Recompute Technical State]
  C --> D[Recompute Fundamental State]
  D --> F[Recompute Risk Score]
  F --> G[Regenerate Signals]
  G --> H[Compare with Previous State]
  H --> I[Notify Dashboard]
```

Signals must never exist independently of state. A signal is always a projection of current stock state.

---

## Confidence Decay

Confidence should decay over time if no confirming events arrive.

```mermaid
graph LR
  A[Signal created Â· 92%] --> B[+1 week, no confirmation]
  B --> C[Decay applied Â· 76%]
  C --> D[+2 weeks, no confirmation]
  D --> E[Decay applied Â· 58%]
  E --> F[Below threshold â†’ Archive]
```

This keeps intelligence current and prevents stale signals from surfacing as active.

---

## Typed Event Classification

Not all events have the same refresh priority or lifecycle. Each event type is classified:

| Type | Examples | Refresh priority |
| --- | --- | --- |
| Corporate Action | Dividend, split, buyback | High |
| Quarterly Result | Q1/Q2/Q3/Q4 earnings | Critical |
| Government Policy | RBI policy, budget, PLI scheme | High |
| News Event | Sector news, company news | Medium |
| Technical Event | Breakout, breakdown, support touch | High |
| Macro Event | Crude, DXY, rate decision | Medium |
| Market Breadth | Advance-decline, FII/DII | Low |
| Portfolio Event | Holdings change, transaction | Critical |

---

## Signal Lifecycle

Signals move through defined states:

```mermaid
graph LR
  Created --> Confirmed
  Confirmed --> Strengthened
  Strengthened --> Triggered
  Triggered --> Expired
  Expired --> Archived
  Confirmed --> Expired
  Created --> Expired
```

This allows Athena to answer: "How often has this breakout signal historically succeeded?"

---

## Signal Scoring

Instead of a single confidence number, each signal has a multi-dimensional score:

| Dimension | Description |
| --- | --- |
| Technical Score | RSI, MACD, moving averages, support/resistance |
| Fundamental Score | Revenue growth, margin trends, debt ratios |
| News Score | Sentiment, volume, source credibility |
| Momentum Score | Price and volume trend over 5/20/60 days |
| Risk Score | Sector risk, beta, recent drawdown |
| Macro Score | Sector alignment with macro environment |
| AI Confidence | AI-assessed narrative strength |

Final signal recommendation is derived from the weighted composite.

---

## Portfolio Should Influence Priority, Not Logic

The signal engine generates global signals independent of portfolio state.
The portfolio filter determines where each signal surfaces.

```mermaid
graph TD
  SignalEngine --> GlobalSignal
  GlobalSignal --> PortfolioFilter
  PortfolioFilter --> |Owned| PortfolioAlerts
  PortfolioFilter --> |Not owned| MarketOpportunities
```

The same breakout signal for Infosys appears under Portfolio Alerts if you own it, and under Market Opportunities if you don't. The signal is identical; only its presentation context changes.

---

## Research Snapshots

Each stock should have a periodically generated research snapshot (daily or weekly):

```
Current Trend
Recent Events
Technical State
Fundamental State
Risks
Opportunities
Sector Comparison
AI Opinion
Open Questions
```

This snapshot becomes the "current thesis" for the stock and the primary input for AI explanation.

---

## Stock Object Versioning

Instead of overwriting the stock object, append a new version:

```
Version 1 â†’ Version 2 â†’ Version 3
```

This allows Athena to answer: "How did Athena's opinion of Tata Motors evolve over the last six months?"

---

## Stock State Machine

Every stock has a lifecycle that drives background processing priority:

```mermaid
graph LR
  Unknown --> Discovered
  Discovered --> Observed
  Observed --> Tracked
  Tracked --> Portfolio
  Portfolio --> InactivePortfolio
  InactivePortfolio --> Archived
  Tracked --> Archived
```

Workers prioritize Tracked and Portfolio stocks for frequent refresh. Discovered stocks receive periodic observation. Archived stocks are queryable but not actively refreshed.

---

## Intelligence Priority

Not all events deserve equal attention. Priority levels:

| Level | Use case |
| --- | --- |
| Critical | Earnings miss, high-risk signal, portfolio event |
| High | Breakout, breakdown, government policy affecting holdings |
| Medium | News alert, technical setup forming |
| Low | Watchlist signal, sector background update |
| Informational | System health, compaction status |

The dashboard surfaces Critical and High items first. Lower items accumulate in the intelligence feed.

---

## Persistent Stock Object Model

Every NSE stock should become a persistent stock object.

Rules:

- a stock object is created once and then updated incrementally
- a stock object is never deleted when it leaves a portfolio
- inactive stocks remain queryable forever
- raw articles are disposable, but extracted knowledge is permanent
- each stock object owns identity, sector, industry, events, signals, timeline, technical state, fundamental state, AI summary, confidence, and research history

```mermaid
graph LR
  A[Raw inputs] --> B[Normalizer]
  B --> C[Stock Object]
  B --> D[Market Events]
  D --> C
  C --> E[Signals]
  E --> F[AI explanation]
  F --> G[Dashboard]
```

---

## Knowledge Repository Design

The Knowledge Repository should be append-first and compaction-aware.

Recommended contents:

- stock objects keyed by canonical NSE symbol
- market events extracted from news, results, and corporate actions
- signal records generated by rules with full scoring
- relationship edges between companies, sectors, and events
- embeddings for semantic retrieval from structured knowledge, not raw article storage
- provenance and source metadata for auditability

Recommended storage split:

- SQLite for durable structured state and indexes
- structured files for snapshots, caches, and sync artifacts
- ChromaDB for local vector retrieval
- disk cache for transient fetches and refresh protection

---

## Signal Engine

Signals must be deterministic and created before AI runs.

Examples:

- BUY WATCH
- BOOK PROFIT WATCH
- AVERAGE WATCH
- BREAKOUT
- BREAKDOWN
- RESULT ALERT
- NEWS ALERT
- SUPPORT REACHED
- RESISTANCE REACHED
- HIGH RISK

The AI layer should only explain why a signal exists.
It should not calculate RSI, MACD, moving averages, support, resistance, portfolio math, or financial projections.

---

## AI Consumption Model

AI should never start analysis from scratch.

Instead it should receive a curated snapshot that already contains:

- the stock object state
- recent market events
- deterministic signals with full scoring
- relevant relationships from the knowledge graph
- source provenance
- concise historical context and version history

That keeps AI stateless and makes its output easier to validate.

---

## Dashboard Consumption Model

The dashboard should be an intelligence command center, not a raw feed viewer.

Suggested sections:

- **Portfolio Alerts** â€” critical and high signals on owned stocks
- **New High-Confidence Signals** â€” breakouts, breakdowns, result alerts
- **Stocks Near Key Support/Resistance** â€” technical setup opportunities
- **Earnings Calendar** â€” upcoming results for tracked stocks
- **Breaking Corporate Events** â€” buybacks, splits, dividend announcements
- **Watchlist Candidates** â€” stocks entering Tracked state
- **Recently Updated Research** â€” latest research snapshots
- **AI Insights** â€” narrative intelligence from the current loop cycle
- **System Health** â€” scanner uptime, loop latency, knowledge repo growth

---

## Background Workers

Each worker is independently restartable and idempotent:

| Worker | Responsibility |
| --- | --- |
| News Collector | Fetches RSS and news feeds; deduplicates |
| News Normalizer | Extracts typed events and symbol links |
| Company Entity Resolver | Resolves company names and aliases to canonical NSE symbols |
| Knowledge Updater | Projects normalized events into stock objects and market events |
| Technical Scanner | Computes RSI, MACD, support/resistance for tracked stocks |
| Fundamentals Scanner | Refreshes balance sheet ratios and earnings data |
| Signal Generator | Runs deterministic rules; creates and scores signals |
| Research Snapshot Generator | Builds daily/weekly AI-ready research snapshots |
| Confidence Decay Worker | Applies decay to signals that have not been confirmed |
| Compaction Worker | Merges duplicate events and trims transient raw data |
| Cleanup Worker | Archives inactive signals and expired snapshots |
| Health Monitor | Reports loop latency, worker uptime, and knowledge repo metrics |

---

## Event Bus Evolution

The event bus should remain the cross-cutting coordination layer, but its role should expand to a backbone for knowledge updates.

It should support:

- versioned event schemas
- idempotent handlers
- worker-safe replay semantics
- clear separation between event emission and event persistence
- market-event publication from scanners and collectors

---

## Scheduling Evolution

Every worker must be restart-safe and idempotent.

Required jobs include:

- news collection
- news normalization and event extraction
- holdings refresh
- corporate results monitoring
- technical indicator refresh
- market breadth and sector rotation refresh
- knowledge compaction
- signal regeneration and confidence decay
- AI summary refresh

---

## Local Storage

Athena runs entirely on the Lenovo Legion Pro 7 internal SSD. No external, cloud, or network storage is used.

Storage layout:

- SQLite databases on SSD for all structured state
- Flat files on SSD for snapshots, caches, and sync artifacts
- ChromaDB on SSD for local vector index
- Disk cache on SSD for transient market-data fetches

Budget: 200 GB SSD allocation. Raw data is kept transient (7-day article retention). Structured knowledge is durable. Compaction keeps daily growth under 5 MB.

No PostgreSQL, MongoDB, S3, or any cloud database. The SSD is the only persistence layer.

---

## Signal Scanner â€” Architecture and Flow

### What it does

Athena continuously scans all ~2700 NSE-listed stocks using six deterministic technical strategies. When any strategy fires a BUY or SELL signal on the most recent daily candle, it is cross-verified against the composite intelligence score and pushed as a live SSE alert to the Alerts page.

### System architecture

```mermaid
flowchart TD
    NSE["NSE Universe\n~2700 stocks\n(equity_l.csv cache)"]
    yf["Yahoo Finance\n6-month OHLCV\n(5-min in-memory cache)"]
    strat["6 Strategy Detectors\nEMA Cross 9/21\nMACD Signal Cross\nRSI Extreme Exit\nSupertrend 10Â·3\nGolden/Death Cross\nBollinger Band Reversion"]
    comp["Composite Score\nderive_signal_from_technicals()\nRSI Â· MACD Â· SMA Â· BB Â· S/R Â· Volume"]
    verify["Cross-Verification\nDo strategy crossover\nand composite agree?"]
    db["ticker_alerts DB\nalert_type = crossover\nstrategy_id Â· event_at Â· severity"]
    sse["SSE Stream\n/tickers/alerts/stream"]
    alerts_ui["Alerts Page\nDecision-ranked cards\nPrice levels Â· lifecycle monitoring"]
    tickers_ui["Tickers Page\nSignal cards\nSector groups"]
    modal["Stock Detail Modal\nPrice chart with markers\nStrategy scorecard\nPosition Intelligence"]

    NSE -->|"symbols list"| yf
    yf -->|"OHLCV DataFrame"| strat
    yf -->|"OHLCV DataFrame"| comp
    strat -->|"freshCrossovers[]"| verify
    comp -->|"signal + confidence"| verify
    verify -->|"new signal\nnot in DB yet"| db
    db -->|"push_sse_alert()"| sse
    sse -->|"EventSource"| alerts_ui
    sse -->|"AppShell badge"| alerts_ui
    db -->|"GET /tickers/crossovers"| alerts_ui
    tickers_ui -->|"click card"| modal
```

### Six deterministic strategies

All six strategies are run on daily candles. A "fresh crossover" is any signal fired on the last 1â€“3 trading-day bars (configurable via `lookback_bars`).

| # | Strategy | BUY trigger | SELL trigger |
| --- | --- | --- | --- |
| 1 | EMA Crossover (9/21) | 9-EMA crosses above 21-EMA | 9-EMA crosses below 21-EMA |
| 2 | MACD Signal Cross | MACD line crosses above signal line | MACD line crosses below signal line |
| 3 | RSI Extremes + EMA50 | RSI exits oversold zone (< 30 â†’ â‰¥ 30) | RSI exits overbought zone (> 70 â†’ â‰¤ 70) |
| 4 | Supertrend (10, 3) | Price crosses above the Supertrend line | Price crosses below the Supertrend line |
| 5 | Golden / Death Cross | EMA50 crosses above EMA200 + RSI > 50 | EMA50 crosses below EMA200 + RSI < 50 |
| 6 | Bollinger Band Mean Reversion | Price bounces off lower band (2Ïƒ) | Price rejected at upper band (2Ïƒ) |

These are the same strategies shown on the "Strategies" tab of the stock modal and the signals plotted on the price chart.

### Cross-verification and confidence scoring

When a strategy crossover is detected, it is compared with the composite signal:

```
composite direction = BUY   if signal âˆˆ {BUY, BREAKOUT, BUY WATCH, SUPPORT REACHED}
                    = SELL  if signal âˆˆ {SELL, BREAKDOWN, BOOK PROFIT WATCH, HIGH RISK}
                    = NEUTRAL otherwise

base confidence  = 0.55
+ 0.15           if composite direction agrees
+ 0.05 Ã— (n-1)  for each additional strategy firing the same direction
max              = 0.92

severity = critical  if confirmed AND â‰¥ 2 strategies agree
         = high      if confirmed by composite
         = medium    otherwise
```

### Alert message format

```
SBIN: BUY â†’ EMA Crossover (9/21) at â‚¹1014. 9-EMA crossed above 21-EMA. âœ“ Composite also BUY (62% conf). Trend: BULLISH
```

### API endpoints

| Endpoint | Description |
| --- | --- |
| `GET /tickers/crossovers?hours=72&limit=200` | Recent crossover alerts |
| `GET /tickers/alerts/stream` | SSE stream for live alerts |
| `GET /tickers/alerts?limit=100` | All recent alerts (composite + crossover) |
| `POST /tickers/scan/run` | Trigger a manual full scan |
| `GET /tickers/scan/status` | Scanner state and progress |
| `GET /tickers/{symbol}/analysis` | On-demand deep analysis for one stock |

### Scan cycle

The scanner (`run_ticker_scan`) runs at a configurable interval:

```bash
TICKER_SCAN_INTERVAL_SECONDS=900   # default 15 min
TICKER_SCAN_WORKERS=20             # parallel yfinance threads
```

Each cycle:
1. Sync NSE universe from EQUITY_L.csv (cached 24h)
2. Parallel fetch: 20 workers Ã— 6-month OHLCV via yfinance (5-min cache)
3. For each stock: compute indicators â†’ derive composite signal â†’ detect crossovers (last 3 bars)
4. Write new alerts to DB; push to SSE queue
5. Log scan run metadata

---

## GPU Execution â€” Lenovo Legion Pro 7

Athena's AI layer runs exclusively on the Legion Pro 7's NVIDIA GPU (RTX 4070/4080 laptop, 12â€“16 GB GDDR6 VRAM). No cloud inference. No CPU fallback for LLM calls unless the GPU is completely unavailable.

### How GPU utilization is enforced

**Ollama configuration (set in environment before starting the AI service):**

```bash
export OLLAMA_NUM_GPU=99        # force all model layers onto GPU (99 = max possible)
export OLLAMA_NUM_CTX=8192      # context window â€” uses ~2 GB extra VRAM, improves coherence
export OLLAMA_NUM_BATCH=512     # batch size â€” increases GPU throughput per call
export OLLAMA_KEEP_ALIVE=30m    # keep model resident in VRAM between calls
export CUDA_VISIBLE_DEVICES=0   # pin to the Legion's discrete GPU, not iGPU
```

These are the defaults baked into `ollama_client.py`. Override only to reduce VRAM usage.

**How to verify GPU is actually being used:**

```bash
# 1. Check Ollama process status â€” size_vram should equal size (100% on GPU)
curl http://localhost:11434/api/ps | python3 -m json.tool

# 2. Watch GPU load live during an inference call
watch -n 0.5 nvidia-smi

# 3. Check via the Athena API â€” fullyOnGpu should be true
curl http://localhost:8000/ai/llm-status | python3 -m json.tool
# Look for: "fullyOnGpu": true and "hint": "Ready Â· all layers on GPU"
```

### Model recommendations by VRAM budget

| Model | VRAM needed | Quality | Use when |
| --- | --- | --- | --- |
| `llama3.1:8b` (Q4\_K\_M, default) | ~5 GB | Good | Baseline â€” runs with room for context |
| `llama3.1:8b-instruct-q8_0` | ~9 GB | Better | Recommended â€” full 8-bit weights, sharper output |
| `llama3.2:3b` | ~2 GB | Fast | Low-latency signal explanation, high throughput |
| `mistral-nemo:12b` | ~8 GB | Best | Market analysis, longer reasoning chains |

To switch model:
```bash
ollama pull qwen3:8b
export OLLAMA_MODEL=qwen3:8b
```

### Why GPU utilization appears low between calls

Ollama keeps the model resident but idles the GPU between requests â€” this is correct behaviour. GPU utilization spikes to 80â€“100% during active inference and returns to ~0% when idle. The `GpuSampler` in `hardware.py` captures the peak and average during each inference window and reports it via `/ai/gpu-stats` and `/ai/llm-status`.

If `nvidia-smi` shows 0% during an active inference call:
1. Run `curl http://localhost:11434/api/ps` and check `size_vram`. If it is 0, Ollama loaded the model on CPU.
2. Ensure `CUDA_VISIBLE_DEVICES=0` is set before starting Ollama.
3. In WSL2: confirm CUDA is forwarded â€” `nvidia-smi` must work inside WSL, not just Windows.
4. Restart Ollama after setting the env vars: `ollama stop && ollama serve &`

---

## What Should Remain Unchanged

These parts should be preserved unless a concrete migration requires a small compatibility shim:

- FastAPI application shell and Next.js client shell
- DTO-first API contracts
- Local-only AI operation
- SQLite and file-based persistence strategy
- ChromaDB and local embedding support
- Event bus concept and event schema ownership
- Read-only Zerodha integration
- Deterministic technical analysis and finance calculations
- Thin frontend proxy routes

---

## What Should Be Refactored

- Split the current monolithic route/controller surface into domain routers.
- Separate ingestion, enrichment, persistence, and AI explanation concerns.
- Extract persistent stock object management into its own domain service.
- Move knowledge creation away from raw article handling.
- Reorganize scheduler logic into restart-safe background workers.
- Isolate deterministic signal generation from AI response generation.

---

## New Modules to Introduce

- Stock object repository and lifecycle manager
- Knowledge repository for market events and derived summaries
- Deterministic signal engine with multi-dimensional scoring
- Exchange provider abstraction with NSE as the first concrete provider
- Background worker framework for collection, enrichment, and compaction
- Scheduler coordinator for periodic and catch-up jobs
- Market event normalizer for typed event creation
- Knowledge graph traversal for entity correlation
- AI knowledge snapshot builder for stateless AI consumption
- Confidence decay engine for signal lifecycle management

---

## Module-By-Module Refactoring Plan

| Module | Keep | Refactor | Add |
| --- | --- | --- | --- |
| AI Orchestrator | Capability registry and intent dispatch | Separate knowledge snapshot building from intent execution | Knowledge-aware AI skills, snapshot-first prompts |
| News | Ingestion and consolidation | Remove raw article dependence from persistence and UI | Market event normalizer, event timeline, stock-linked intelligence |
| Portfolio / Holdings | Read-only analysis flow | Move technical state and AI commentary apart | Persistent stock object updates, scanner-to-signal handoff |
| Strategy Engine | Deterministic analysis logic | Reframe as scanner and signal producer | Multi-dimensional signal engine, confidence decay |
| Event Bus | Pub/sub abstraction | Add versioned, idempotent coordination semantics | Worker-safe event pipeline, knowledge graph events |
| Storage | SQLite, files, ChromaDB | Introduce explicit repositories and retention rules | Knowledge repository, stock repository, event repository, versioned objects |
| Dashboard | Existing shell and proxy routes | Shift from raw data panels to intelligence panels | Signal timelines, research snapshots, explainable cards, command center layout |

---

## Folder Structure

```text
athena-clean/
  app/
    ai/
      src/
        api/
        controllers/
        dto/
        services/
          ai_orchestrator/
          ingestion/
          knowledge/
          signals/
          market_objects/
          scheduling/
          workers/
          storage/
        domain/
        infrastructure/
    client/
      app/
      components/
      hooks/
      lib/
  core/
    contracts/
    events/
  shared/
    contracts/
  data/
    config/
    zerodha/
    uploads/
```

---

## Success Metrics

| Metric | Target |
| --- | --- |
| Time from news publication to signal generation | < 2 minutes |
| Duplicate news removal rate | > 80% |
| Average AI response latency | < 4 seconds |
| Knowledge repository growth per day | < 5 MB |
| Signal precision (manually validated) | > 65% |
| Average refresh time per stock | < 30 seconds |
| Background scanner uptime | > 99% per session |
| Time to update a stock object after an event | < 60 seconds |

---

## Migration Strategy

The system should evolve incrementally, not through a rewrite.

1. Freeze current behavior and document the target architecture.
2. Split the monolithic route surface into clearer domain routers while preserving endpoint compatibility.
3. Extract repository boundaries for knowledge, stock objects, and signals.
4. Move raw-news handling into event extraction and knowledge compaction.
5. Make deterministic scanners publish signals before AI reasoning runs.
6. Convert AI inputs into curated knowledge snapshots.
7. Rework the dashboard to present intelligence instead of raw data.
8. Add scheduling and background worker boundaries around the new flow.
9. Introduce the knowledge graph and entity correlation layer.
10. Add confidence decay and signal lifecycle management.

---

## Technical Debt To Address First

1. The monolithic controller surface.
2. Mixed deterministic and AI responsibilities inside service methods.
3. Lack of explicit persistent stock object ownership.
4. Raw input handling that is too close to the persistence and presentation layers.
5. Missing restart-safe worker semantics.
6. Duplicate or ad hoc market-data orchestration paths.
7. No confidence decay or signal expiry logic.
8. No entity resolution layer to link aliases and name variants to canonical NSE symbols.

---

## Architecture Review Summary

Athena should become a continuously running local market intelligence platform.

The primary shift required:

- **Current mindset:** Athena stores information about stocks.
- **Target mindset:** Athena continuously maintains a living, evolving understanding of the market. Each stock object is a long-lived projection of that understanding.

That means the central concern is the Market Knowledge Loop â€” the cycle of observing, collecting, normalizing, correlating, updating, signaling, and re-evaluating that runs continuously in the background. The dashboard, the AI layer, and the portfolio view are consumers of that loop's output, not the source of truth.


Athena is evolving from a request-driven analysis app into a continuously running AI market intelligence platform.

This repository already contains working building blocks:

- AI orchestrator and capability registry
- News aggregation and consolidation
- Portfolio upload and holdings analysis
- Technical analysis and strategy engine
- Zerodha read-only integration
- Event bus and event schemas
- Dashboard UI
- Local AI support
- SQLite, structured files, and ChromaDB-based local storage
- DTO-driven API layer

The goal is not to rewrite Athena from scratch.
The goal is to preserve the useful parts, refactor the bottlenecks, and evolve the system into a knowledge-driven platform that continuously learns about the market.

## What Athena Must Become

Athena is not a trading bot, order manager, or automated execution system.

Athena is a local, always-on market intelligence platform that:

- continuously gathers information
- converts raw inputs into structured market knowledge
- maintains persistent stock objects
- generates deterministic signals before AI reasoning
- explains why a signal exists
- keeps the user as the final decision-maker

## Current Architecture Analysis

### What is already strong

- The backend is already split into controllers, services, DTOs, and infrastructure layers.
- The AI orchestrator already uses a capability registry instead of hardcoded branching.
- Technical analysis, finance math, and market-data canonicalization are already deterministic in several places.
- The frontend already consumes backend APIs through thin proxy routes.
- Local-only storage is already the default operating model.

### What is currently constraining the platform

- Route ownership is too centralized in a single controller surface.
- Some services combine ingestion, enrichment, persistence, and AI explanation in one place.
- Raw market inputs are still too close to the UI layer.
- The system is still more request-driven than knowledge-driven.
- Background processing and restart-safe workers are not yet first-class.
- Persistent stock identity is not yet modeled as a core domain object.

## Problems

1. The current flow starts from user requests and ad hoc analysis instead of an always-on market knowledge loop.
2. News and market inputs are not consistently normalized into durable knowledge objects.
3. Deterministic market logic and AI explanation logic are still too intertwined in a few services.
4. The controller layer is too large to scale cleanly.
5. Storage is local-first, but the repository model is not yet explicit enough for long-lived intelligence.
6. Scheduling, worker coordination, and idempotent refresh semantics need to become architectural primitives.

## Target Architecture

### Core principle

Deterministic services own facts, calculations, and signals.
AI owns reasoning, summarization, explanation, and relationship discovery.

### Target flow

```mermaid
graph TD
  A[Background services] --> B[Continuous data collection]
  B --> C[Knowledge Repository]
  C --> D[Deterministic Signal Engine]
  D --> E[AI Intelligence Engine]
  E --> F[Dashboard]
```

### Domain layers

1. Ingestion layer collects news, holdings, corporate actions, market breadth, results, and technical inputs.
2. Normalization layer converts raw inputs into structured events and entities.
3. Knowledge layer stores persistent stock objects, market events, relationships, and history.
4. Signal layer turns deterministic conditions into explainable signals.
5. AI layer consumes curated knowledge and produces narrative intelligence.
6. Presentation layer shows intelligence cards, timelines, and summaries rather than raw feeds.

## What Should Remain Unchanged

These parts should be preserved unless a concrete migration requires a small compatibility shim:

- FastAPI application shell and Next.js client shell
- DTO-first API contracts
- Local-only AI operation
- SQLite and file-based persistence strategy
- ChromaDB and local embedding support
- Event bus concept and event schema ownership
- Read-only Zerodha integration
- Deterministic technical analysis and finance calculations
- Thin frontend proxy routes

## What Should Be Refactored

- Split the current monolithic route/controller surface into domain routers.
- Separate ingestion, enrichment, persistence, and AI explanation concerns.
- Extract persistent stock object management into its own domain service.
- Move knowledge creation away from raw article handling.
- Reorganize scheduler logic into restart-safe background workers.
- Isolate deterministic signal generation from AI response generation.

## New Modules to Introduce

- Stock object repository and lifecycle manager
- Knowledge repository for market events and derived summaries
- Deterministic signal engine
- Exchange provider abstraction with NSE as the first concrete provider
- Background worker framework for collection, enrichment, and compaction
- Scheduler coordinator for periodic and catch-up jobs
- Market event normalizer for structured event creation
- AI knowledge snapshot builder for stateless AI consumption

## Persistent Stock Object Model

Every NSE stock should become a persistent stock object.

Rules:

- a stock object is created once and then updated incrementally
- a stock object is never deleted when it leaves a portfolio
- inactive stocks remain queryable forever
- raw articles are disposable, but extracted knowledge is permanent
- each stock object owns identity, sector, industry, events, signals, timeline, technical state, fundamental state, AI summary, confidence, and research history

```mermaid
graph LR
  A[Raw inputs] --> B[Normalizer]
  B --> C[Stock Object]
  B --> D[Market Events]
  D --> C
  C --> E[Signals]
  E --> F[AI explanation]
  F --> G[Dashboard]
```

## Knowledge Repository Design

The Knowledge Repository should be append-first and compaction-aware.

Recommended contents:

- stock objects keyed by canonical NSE symbol
- market events extracted from news, results, and corporate actions
- signal records generated by rules
- relationship edges between companies, sectors, and events
- embeddings for semantic retrieval from structured knowledge, not raw article storage
- provenance and source metadata for auditability

Recommended storage split:

- SQLite for durable structured state and indexes
- structured files for snapshots, caches, and sync artifacts
- ChromaDB for local vector retrieval
- disk cache for transient fetches and refresh protection

## Signal Engine

Signals must be deterministic and created before AI runs.

Examples:

- BUY WATCH
- BOOK PROFIT WATCH
- AVERAGE WATCH
- BREAKOUT
- BREAKDOWN
- RESULT ALERT
- NEWS ALERT
- SUPPORT REACHED
- RESISTANCE REACHED
- HIGH RISK

The AI layer should only explain why a signal exists.
It should not calculate RSI, MACD, moving averages, support, resistance, portfolio math, or financial projections.

## AI Consumption Model

AI should never start analysis from scratch.

Instead it should receive a curated snapshot that already contains:

- the stock object state
- recent market events
- deterministic signals
- relevant relationships
- source provenance
- concise historical context

That keeps AI stateless and makes its output easier to validate.

## Dashboard Consumption Model

The dashboard should consume intelligence, not raw feeds.

It should show:

- stock intelligence cards
- signal timelines
- recent market events
- explainable risk and opportunity summaries
- compact state changes over time

It should not depend on manual refreshes to become useful after the initial setup.

## Event Bus Evolution

The event bus should remain the cross-cutting coordination layer, but its role should expand from simple pub/sub to a backbone for knowledge updates.

It should support:

- versioned event schemas
- idempotent handlers
- worker-safe replay semantics
- clear separation between event emission and event persistence
- market-event publication from scanners and collectors

## Scheduling Evolution

Scheduling should move from ad hoc refresh behavior to explicit background jobs.

Required jobs include:

- news collection
- news normalization and event extraction
- holdings refresh
- corporate results monitoring
- technical indicator refresh
- market breadth and sector rotation refresh
- knowledge compaction
- signal regeneration
- AI summary refresh

Every worker must be restart-safe and idempotent.

## Local Storage

Athena runs entirely on the Legion Pro 7 internal SSD. No external, cloud, or network storage.

- SQLite, structured files, ChromaDB, and disk cache on SSD
- Raw data is transient; structured knowledge is durable
- 200 GB SSD budget â€” compaction keeps daily growth under 5 MB
- No PostgreSQL, MongoDB, or cloud database

## Module-By-Module Refactoring Plan

| Module | Keep | Refactor | Add |
| --- | --- | --- | --- |
| AI Orchestrator | Capability registry and intent dispatch | Separate knowledge snapshot building from intent execution | Knowledge-aware AI skills |
| News | Ingestion and consolidation ideas | Remove raw article dependence from persistence and UI | Market event normalizer, event timeline, stock-linked intelligence |
| Portfolio / Holdings | Read-only analysis flow | Move technical state and AI commentary apart | Persistent stock object updates, scanner-to-signal handoff |
| Strategy Engine | Deterministic analysis logic | Reframe as scanner and signal producer, not a trading system | Deterministic signal engine |
| Event Bus | Pub/sub abstraction | Add versioned, idempotent coordination semantics | Worker-safe event pipeline |
| Storage | SQLite, files, ChromaDB | Introduce explicit repositories and retention rules | Knowledge repository, stock repository, event repository |
| Dashboard | Existing shell and proxy routes | Shift from raw data panels to intelligence panels | Signal timelines, stock objects, explainable cards |

## Folder Structure

The current repository can evolve incrementally toward a clearer domain layout:

```text
athena-clean/
  app/
    ai/
      src/
        api/
        controllers/
        dto/
        services/
          ai_orchestrator/
          ingestion/
          knowledge/
          signals/
          market_objects/
          scheduling/
          workers/
          storage/
        domain/
        infrastructure/
    client/
      app/
      components/
      hooks/
      lib/
  core/
    contracts/
    events/
  shared/
    contracts/
  data/
    config/
    zerodha/
    uploads/
```

## Migration Strategy

The system should evolve incrementally, not through a rewrite.

1. Freeze current behavior and document the target architecture.
2. Split the monolithic route surface into clearer domain routers while preserving endpoint compatibility.
3. Extract repository boundaries for knowledge, stock objects, and signals.
4. Move raw-news handling into event extraction and knowledge compaction.
5. Make deterministic scanners publish signals before AI reasoning runs.
6. Convert AI inputs into curated knowledge snapshots.
7. Rework the dashboard to present intelligence instead of raw data.
8. Add scheduling and background worker boundaries around the new flow.

## Technical Debt To Address First

1. The monolithic controller surface.
2. Mixed deterministic and AI responsibilities inside service methods.
3. Lack of explicit persistent stock object ownership.
4. Raw input handling that is too close to the persistence and presentation layers.
5. Missing restart-safe worker semantics.
6. Duplicate or ad hoc market-data orchestration paths.

## Execution Plan

This README is an architecture review, not an implementation proposal.

The next implementation phase should only begin after the architecture is approved.

Recommended order:

1. Stabilize current contracts and keep existing endpoints working.
2. Introduce repository and knowledge abstractions.
3. Build the persistent stock object model.
4. Add deterministic signal generation.
5. Rewire AI to consume curated knowledge snapshots.
6. Rework the dashboard to surface intelligence.
7. Add background workers and scheduling.
8. Retire request-driven analysis paths where the new flow is fully covering them.

## Architecture Review Summary

Athena should become a continuously running local market intelligence platform with persistent stock objects, structured market knowledge, deterministic signals, and stateless AI explanation.

The important constraint is continuity: preserve what works, refactor the bottlenecks, and migrate in slices instead of restarting from zero.
