# Service Responsibilities

> **Superseded 21 Oct 2026** by `docs/ARCHITECTURE.md` section 2 "Source of truth: one owner per domain" (T-1179).
> Kept for history; do not use it for ownership decisions.

> Version: 1.0 | Date: 2026-10-02

## Responsibility Matrix

| Domain | Owning Service | Inputs | Outputs | Notes |
|--------|---------------|--------|---------|-------|
| Kite session / Zerodha auth | Server (:8000) | Kite credentials in `.env.local` | Live prices, portfolio, holdings | Orchestrator reads via HTTP adapter |
| Option-chain data | Insight data service (:8004, Kite; read through the web app) | Kite session file (read-only) | OI, option chain, bid/ask, IV, OI analytics | Orchestrator reads option evidence via `INSIGHT_OPTION_BASE_URL`; Kite-derived values are not independent confirmation of Kite |
| NIFTY 5m candles | Orchestrator (:8001) | Kite history through market-data (bar_source) | `CandleManager` ring buffer | nifty_context_source.refresh_closed() |
| Technical indicators | Orchestrator (:8001) | Closed 5m candles | `TechnicalSnapshot` | EMA/ATR/Supertrend/RSI/VWAP/Bollinger |
| Market regime / NIFTY context | Orchestrator (:8001) | Closed NIFTY 5m bars + market-data spot and chain | `regime_snapshots`, `nifty_contexts` | T-2144: nifty_context_source.py (ideas/regime.classify_regime); the old decision engine is retired |
| Market session calendar | Orchestrator (:8001) | UTC time | Session open/close/expiry | MarketSessionEngine |
| Instrument registry | Orchestrator (:8001) | `config/instruments.yaml` | symbol↔token mapping | InstrumentRegistry; single source of truth |
| Dashboard | Orchestrator (:8001) | All of the above via polling | HTML/CSS/JS page | served at / and /dashboard |
| Paper trade log | Trade Tracker (:8002) | Decision tokens | Trade lifecycle records | Not built |

## What Each Service MUST NOT Do

| Service | Must NOT |
|---------|---------|
| Orchestrator | Place orders, call Server DB directly, import Server Python packages, log credentials, serve fabricated prices as live |
| Server | Own candle analysis for Orchestrator, expose Kite session tokens to browser |
| Project Insight | Serve as authoritative independent provider (its data is Fyers-backed, not independent of Fyers) |
| Dashboard JS | Call broker APIs directly, store sensitive data in localStorage |
| Any service | Place, modify, or cancel real broker orders |

## Communication Patterns

```
Orchestrator ← HTTP GET ← Server (/zerodha/live-prices, /broker/kite/status)
Orchestrator ← HTTP GET ← Insight (/api/provider/status, /api/market/indices)
Orchestrator → HTTP GET → Zerodha Kite API (candles, direct, own adapter)
Dashboard  ← HTTP poll (30s) ← Orchestrator API
Trade Tracker ← HTTP POST ← Orchestrator (future, when ALERT tokens fire)
```
